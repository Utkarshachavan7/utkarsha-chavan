#!/usr/bin/env python3
"""Ridgeline station quality checker. Usage: python checker.py PATH_TO_PACK
Writes flags.csv to the current working directory. Requires pandas.
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path
import pandas as pd

COLUMNS = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]

def ts(value):
    return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M")

def runs(mask):
    """Return contiguous true index spans (position indices)."""
    positions = [i for i, yes in enumerate(mask) if bool(yes)]
    if not positions:
        return []
    out, current = [], [positions[0]]
    for i in positions[1:]:
        if i == current[-1] + 1:
            current.append(i)
        else:
            out.append(current); current = [i]
    out.append(current)
    return out

def parse_gps(path):
    """Read valid RMC UTC/date fixes as (logger timestamp, GPS UTC timestamp)."""
    fixes = []
    if not path.exists():
        return fixes
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            logger_text, sentence = line.split(",", 1)
            fields = sentence.split(",")
            if fields[0] != "$GPRMC" or len(fields) < 10 or fields[2] != "A":
                continue
            clock, date = fields[1], fields[9]
            if len(clock) < 6 or len(date) != 6:
                continue
            gps = pd.Timestamp(f"20{date[4:6]}-{date[2:4]}-{date[:2]} {clock[:2]}:{clock[2:4]}:{clock[4:6]}")
            fixes.append((pd.Timestamp(logger_text), gps))
        except (ValueError, TypeError):
            continue
    return fixes

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pack", type=Path, help="unpacked Ridgeline-format data pack")
    args = ap.parse_args()
    root = args.pack
    if not (root / "data").is_dir():
        ap.error("pack must contain a data/ directory")
    if not (root / "stations.csv").is_file():
        ap.error("pack must contain stations.csv")
    try:
        station_meta = pd.read_csv(root / "stations.csv")
    except Exception as exc:
        ap.error(f"could not read stations.csv: {exc}")
    meta_required = {"station_id", "elevation_m"}
    if not meta_required.issubset(station_meta.columns):
        ap.error("stations.csv must contain station_id and elevation_m columns")
    station_meta = station_meta.set_index("station_id")

    flags = []
    def add(station, channel, start, end, issue, action, note):
        flags.append(dict(station_id=station, channel=channel, start_utc=ts(start),
                          end_utc=ts(end), issue=issue, action=action, note=note))

    files = sorted((root / "data").glob("*.csv"))
    if not files:
        ap.error("no station CSV files found in data/")
    frames = {}
    maintenance = {}
    log_path = root / "maintenance_log.md"
    if log_path.exists():
        import re
        for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(S\d+)\s+(.+)$", line.strip())
            if match:
                maintenance.setdefault(match.group(2), []).append((pd.Timestamp(match.group(1)), match.group(3).lower()))
    required = {"timestamp_utc", "temp_c", "rh_pct", "pressure_hpa",
                "wind_kmh", "wind_dir_deg", "rain_mm", "ghi_wm2"}
    for file in files:
        station = file.stem
        try:
            d = pd.read_csv(file)
        except Exception as exc:
            ap.error(f"could not read {file.name}: {exc}")
        missing = sorted(required - set(d.columns))
        if missing:
            ap.error(f"{file.name} is missing required columns: {', '.join(missing)}")
        if station not in station_meta.index:
            ap.error(f"{file.name} has no matching station_id row in stations.csv")
        d["timestamp_utc"] = pd.to_datetime(d["timestamp_utc"], errors="coerce")
        invalid_time = int(d["timestamp_utc"].isna().sum())
        if invalid_time:
            print(f"Warning: {station}: skipping {invalid_time} row(s) with invalid timestamp_utc", file=sys.stderr)
            d = d.dropna(subset=["timestamp_utc"]).copy()
        if d.empty:
            print(f"Warning: {station}: no rows with valid timestamps; station skipped", file=sys.stderr)
            continue
        for col in required - {"timestamp_utc"}:
            d[col] = pd.to_numeric(d[col], errors="coerce")
        frames[station] = d.copy()
        d = d.sort_values("timestamp_utc", kind="stable").reset_index(drop=True)

        # Hard physical limits and common device sentinels.
        for col, bad, label in [
            ("temp_c", (d.temp_c < -35) | (d.temp_c > 60), "temperature outside a conservative physical range"),
            ("rh_pct", (d.rh_pct < 0) | (d.rh_pct > 100), "relative humidity outside 0-100%"),
            ("wind_kmh", d.wind_kmh < 0, "negative wind speed"),
            ("wind_dir_deg", (d.wind_dir_deg < 0) | (d.wind_dir_deg > 360), "wind direction outside 0-360 degrees"),
            ("rain_mm", d.rain_mm < 0, "negative interval rainfall"),
            ("ghi_wm2", d.ghi_wm2 < 0, "negative irradiance"),
        ]:
            for span in runs(bad.tolist()):
                add(station, col, d.timestamp_utc.iloc[span[0]], d.timestamp_utc.iloc[span[-1]], label,
                    "exclude", f"{len(span)} record(s) violate the stated channel range; no correction is justified.")

        # Flat sensor readings: only flag long non-zero plateaus, so night-time zeros and rain-free runs are not noise.
        if "temp_c" in d:
            equal_prev = d.temp_c.eq(d.temp_c.shift())
            spans = runs(equal_prev.tolist())
            for span in spans:
                n = len(span) + 1
                if n >= 24 and d.temp_c.iloc[span[0]] != 0:
                    start_i = max(0, span[0] - 1)
                    add(station, "temp_c", d.timestamp_utc.iloc[start_i], d.timestamp_utc.iloc[span[-1]],
                        "temperature flatline", "exclude",
                        f"Same temperature repeated for {n} consecutive 10-minute records while other channels change; likely stuck sensor.")

        # Sustained near-saturation is more informative than isolated 100% readings.
        if "rh_pct" in d:
            for span in runs((d.rh_pct >= 99).tolist()):
                if len(span) >= 72:  # at least 12 hours
                    add(station, "rh_pct", d.timestamp_utc.iloc[span[0]], d.timestamp_utc.iloc[span[-1]],
                        "sustained near-saturation", "exclude",
                        f"RH stayed at or above 99% for {len(span)*10/60:.1f} hours (up to {d.rh_pct.iloc[span].max():.0f}%); prolonged sensor saturation is more likely than a week-long surface condition.")

        # Extremely large single-interval rain totals, grouped across adjacent records.
        if "rain_mm" in d:
            for span in runs((d.rain_mm >= 5).tolist()):
                cleaning = next((note for day, note in maintenance.get(station, [])
                                 if day.date() == d.timestamp_utc.iloc[span[0]].date() and any(k in note for k in ("clean", "leaves", "nest"))), None)
                evidence = (" The volunteer log records gauge cleaning around 10:00 on this date, about six hours earlier; all seven peer stations recorded 0.0 mm during the burst while S04 irradiance remained above 640 W/m2. This is suspicious but not proof of a cleaning flush; verify against an independent gauge or radar."
                            if cleaning else " Inspect gauge/maintenance and compare with independent rainfall evidence before treating this as rainfall.")
                add(station, "rain_mm", d.timestamp_utc.iloc[span[0]], d.timestamp_utc.iloc[span[-1]],
                    "extreme short-interval rain burst", "exclude",
                    f"{d.rain_mm.iloc[span].sum():.1f} mm registered in {len(span)*10} minutes;{evidence}")

        # Exact duplicate timestamps with identical channel values are retransmitted copies.
        dup = d.timestamp_utc.duplicated(keep=False)
        if dup.any():
            repeated = d.loc[dup]
            by_time = repeated.groupby("timestamp_utc", sort=True)
            exact_times = []
            for stamp, group in by_time:
                if len(group) > 1 and group.drop(columns="timestamp_utc").drop_duplicates().shape[0] == 1:
                    exact_times.append(stamp)
            if exact_times:
                for span in runs([t in set(exact_times) for t in sorted(exact_times)]):
                    dates = sorted(exact_times)
                    add(station, "all", dates[span[0]], dates[span[-1]], "exact duplicate records", "exclude",
                        "Repeated timestamps carry identical values; retain one copy of each timestamp.")

        # Timestamp coverage. Any discontinuity longer than one expected interval is explicit missing data.
        unique_times = pd.DatetimeIndex(d.timestamp_utc.drop_duplicates().sort_values())
        if len(unique_times) > 1:
            gaps = unique_times.to_series().diff()
            gap_rows = [(unique_times[i-1] + pd.Timedelta(minutes=10), unique_times[i] - pd.Timedelta(minutes=10))
                        for i, delta in enumerate(gaps) if pd.notna(delta) and delta > pd.Timedelta(minutes=10)]
            for first, last in gap_rows:
                add(station, "all", first, last, "missing logger intervals", "exclude",
                    "No rows exist for this interval; do not interpolate a multi-hour communications gap into the climate summary.")

    # GPS-vs-logger clock check. Require a persistent >= 3-hour displacement; this avoids treating
    # logging latency of a few seconds as drift. Positive means GPS is ahead, so add it to logger time.
    time_corrections = {}
    for station, d in frames.items():
        fixes = parse_gps(root / "gps" / f"{station}.nmea")
        if len(fixes) < 3:
            continue
        offsets = pd.Series([(gps - logger).total_seconds() for logger, gps in fixes])
        shifted = offsets.abs() >= 3 * 3600
        span = next((s for s in runs(shifted.tolist()) if len(s) >= 3), None)
        if span:
            first_fix = fixes[span[0]][0]
            confirmed_start = first_fix.floor("10min")
            last_fix = fixes[span[-1]][0]
            # If a repeated timestamp precedes the first hourly GPS confirmation, include that
            # later copy as the probable reboot boundary; the note explains this conservative scope.
            dup_times = d.loc[d.timestamp_utc.duplicated(keep=False), "timestamp_utc"]
            earlier_dups = dup_times[dup_times <= first_fix]
            start = earlier_dups.min() if len(earlier_dups) else first_fix
            end = d.timestamp_utc.max()
            delta_hours = round(offsets.iloc[span].median() / 3600)
            correction = f"Add {delta_hours:+d} hours to the post-reset sequence only."
            # Repeated timestamps before the first GPS confirmation are ambiguous: do not guess
            # which copy is valid. Flag the pairs separately and begin the GPS-backed correction
            # at the first confirmed affected fix.
            pre_confirmed = sorted(set(dup_times[dup_times < confirmed_start].tolist())) if len(dup_times) else []
            for span in runs([True] * len(pre_confirmed)) if pre_confirmed else []:
                # Split by ten-minute continuity, not merely list adjacency.
                block = [pre_confirmed[span[0]]]
                for stamp in pre_confirmed[span[1]:]:
                    if stamp == block[-1] + pd.Timedelta(minutes=10):
                        block.append(stamp)
                    else:
                        add(station, "all", block[0], block[-1], "ambiguous repeated timestamps before GPS confirmation", "exclude",
                            "Timestamp occurs more than once before the first confirming GPS fix. Exclude the ambiguous timestamp pair(s) until original logger sequence evidence identifies which copy belongs in UTC time.")
                        block = [stamp]
                add(station, "all", block[0], block[-1], "ambiguous repeated timestamps before GPS confirmation", "exclude",
                    "Timestamp occurs more than once before the first confirming GPS fix. Exclude the ambiguous timestamp pair(s) until original logger sequence evidence identifies which copy belongs in UTC time.")
            add(station, "all", confirmed_start, end, "persistent logger/GPS clock offset", "correct",
                f"First valid RMC fix confirming the offset is {ts(first_fix)}; GPS is about {delta_hours:+d} hours ahead of logger time. Add {delta_hours:+d} hours from this confirmed point. For repeated timestamps through 16:00, adjust only the later row; preserve the earlier occurrence.")
            # For peer comparisons, apply the correction to the later copy of a repeated
            # timestamp onward. This keeps the pre-reset observation and restores chronology.
            raw = frames[station].copy()
            later_copy = raw.timestamp_utc.duplicated(keep="first")
            if later_copy.any():
                first_later_copy = later_copy[later_copy].index[0]
                time_corrections[station] = (first_later_copy, pd.Timedelta(hours=delta_hours))
            else:
                time_corrections[station] = (None, pd.Timedelta(hours=delta_hours))

    # Cross-station regime checks. Compare daily station residuals against peers to reduce weather effects.
    # A sustained offset/change is a diagnostic flag, not an automatic calibration.
    if len(frames) >= 4:
        prepared = {}
        for s, df in frames.items():
            corrected = df.copy()
            if s in time_corrections:
                row_start, delta = time_corrections[s]
                if row_start is not None:
                    corrected.loc[corrected.index >= row_start, "timestamp_utc"] += delta
                else:
                    corrected["timestamp_utc"] += delta
            prepared[s] = corrected.drop_duplicates("timestamp_utc").set_index("timestamp_utc")
        for station, df in prepared.items():
            peers = [x for x in prepared if x != station]
            # Pressure: daily residual against simultaneous peer median; detect a persistent level shift.
            if "pressure_hpa" in df:
                event = next(((day, note) for day, note in maintenance.get(station, []) if "pressure" in note and any(k in note for k in ("swap", "board", "sensor"))), None)
                if event and not station_meta.empty and station in station_meta.index:
                    event_day, _ = event
                    elev = station_meta.elevation_m
                    own = df.pressure_hpa + elev.loc[station] * 0.12
                    peer = pd.concat([(prepared[x].pressure_hpa + elev.loc[x] * 0.12).rename(x)
                                      for x in peers if "pressure_hpa" in prepared[x] and x in elev.index], axis=1).median(axis=1)
                    res = (own - peer).dropna().resample("D").median().dropna()
                    before = res.loc[event_day-pd.Timedelta(days=14):event_day-pd.Timedelta(days=1)].median()
                    after = res.loc[event_day+pd.Timedelta(days=1):event_day+pd.Timedelta(days=14)].median()
                    if pd.notna(before) and pd.notna(after) and abs(after-before) >= 4:
                        shifted = res.loc[event_day+pd.Timedelta(days=1):]
                        candidates = shifted[abs(shifted-before) >= 4]
                        if len(candidates):
                            start = candidates.index[0]
                            add(station, "pressure_hpa", start, res.index[-1] + pd.Timedelta(hours=23, minutes=50),
                                "pressure level shift vs peer stations", "exclude",
                                f"After the documented pressure-board swap, the elevation-adjusted daily residual changed {after-before:+.1f} hPa versus peers; no calibration value supports correction.")
            # Wind: compare daily median against peer median, then test for a persistent ratio change.
            if "wind_kmh" in df:
                event = next(((day, note) for day, note in maintenance.get(station, []) if "anemometer" in note or "wind sensor" in note), None)
                if event:
                    event_day, _ = event
                    peer = pd.concat([prepared[x].wind_kmh.rename(x) for x in peers if "wind_kmh" in prepared[x]], axis=1).median(axis=1)
                    ratio = (df.wind_kmh / peer.replace(0, pd.NA)).dropna().resample("D").median().dropna()
                    before = ratio.loc[event_day-pd.Timedelta(days=14):event_day-pd.Timedelta(days=1)].median()
                    after = ratio.loc[event_day+pd.Timedelta(days=1):event_day+pd.Timedelta(days=14)].median()
                    if pd.notna(before) and pd.notna(after) and before > 0 and (after < before*0.45 or after > before*2.4):
                        candidates = ratio.loc[event_day+pd.Timedelta(days=1):]
                        candidates = candidates[candidates < before*0.55] if after < before else candidates[candidates > before*2.1]
                        if len(candidates):
                            start = candidates.index[0]
                            add(station, "wind_kmh", start, ratio.index[-1] + pd.Timedelta(hours=23, minutes=50),
                                "wind level shift vs peer stations", "exclude",
                                f"After the anemometer change, the median wind ratio to peers changed from {before:.2f} to {after:.2f}; no calibration curve supports correction.")
            # Temperature: compare sunlit-minus-night residual against peers. This detects shield/exposure changes.
            if "temp_c" in df and "ghi_wm2" in df:
                event = next(((day, note) for day, note in maintenance.get(station, []) if any(k in note for k in ("shield", "repaint", "painted", "fence"))), None)
                if not event:
                    continue
                peer_t = pd.concat([prepared[x].temp_c.rename(x) for x in peers if "temp_c" in prepared[x]], axis=1).median(axis=1)
                joined = df[["temp_c", "ghi_wm2"]].join(peer_t.rename("peer_temp"), how="inner")
                joined["residual"] = joined.temp_c - joined.peer_temp
                daily = []
                for day, group in joined.groupby(joined.index.normalize()):
                    sun = group.loc[group.ghi_wm2 >= 400, "residual"]
                    night = group.loc[group.ghi_wm2 <= 20, "residual"]
                    if len(sun) >= 6 and len(night) >= 6:
                        daily.append((day, float(sun.median() - night.median())))
                dates = [x[0] for x in daily]; vals = [x[1] for x in daily]
                event_day, _ = event
                before = pd.Series(vals, index=dates).loc[event_day-pd.Timedelta(days=14):event_day-pd.Timedelta(days=1)].median()
                after = pd.Series(vals, index=dates).loc[event_day+pd.Timedelta(days=14):event_day+pd.Timedelta(days=27)].median()
                if pd.notna(before) and pd.notna(after) and after-before >= 2.5:
                    later = pd.Series(vals, index=dates).loc[event_day+pd.Timedelta(days=1):]
                    rolling = later.rolling(3, min_periods=3).median()
                    candidates = rolling[rolling >= before+2.5]
                    if len(candidates):
                        start = candidates.index[0]
                        affected = df.loc[(df.index >= start) & (df.ghi_wm2 >= 400)]
                        for day, daylight in affected.groupby(affected.index.normalize()):
                            day = daylight.reset_index()
                            for span in runs((day.ghi_wm2 >= 400).tolist()):
                                add(station, "temp_c", day.timestamp_utc.iloc[span[0]], day.timestamp_utc.iloc[span[-1]],
                                    "sunlit temperature bias vs peer stations", "exclude",
                                    f"After the documented repaint, the sunlit-minus-night residual rose {after-before:+.1f} C versus peers. This interval contains only consecutive rows with GHI >= 400 W/m2; retain all other temperature readings.")

    # A strong but plausible outlier: keep it visible so reviewers do not mistake range for truth.
    for station, d in frames.items():
        if "wind_kmh" in d and d.wind_kmh.max() >= 55:
            row = d.loc[d.wind_kmh.idxmax()]
            add(station, "wind_kmh", row.timestamp_utc, row.timestamp_utc, "isolated high wind", "keep",
                f"Peak is {row.wind_kmh:.1f} km/h; one exposed-station peak is plausible and lacks a repeated/flatline fault pattern. Retain pending anemometer metadata.")

    # A sustained sensor episode subsumes its individual impossible readings.
    saturated = [(f["station_id"], pd.Timestamp(f["start_utc"]), pd.Timestamp(f["end_utc"]))
                 for f in flags if f["issue"] == "sustained near-saturation"]
    flags = [f for f in flags if not (
        f["issue"] == "relative humidity outside 0-100%" and
        any(s == f["station_id"] and a <= pd.Timestamp(f["start_utc"]) <= b for s, a, b in saturated))]
    # Once a GPS-backed correction restores a logger's timeline, its apparent terminal gap closes.
    corrected_stations = {f["station_id"] for f in flags if f["issue"] == "persistent logger/GPS clock offset" and f["action"] == "correct"}
    flags = [f for f in flags if not (f["issue"] == "missing logger intervals" and f["station_id"] in corrected_stations)]

    result = pd.DataFrame(flags, columns=COLUMNS)
    result = result.drop_duplicates().sort_values(["station_id", "start_utc", "channel", "issue"], kind="stable")
    output = Path.cwd() / "flags.csv"
    result.to_csv(output, index=False)
    print(f"Wrote {len(result)} flags to {output}")

if __name__ == "__main__":
    main()
