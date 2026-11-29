# DECISIONS.md

## 1. The visit

I would visit **S06**. First, compare the logger's displayed time with a live valid GPS RMC UTC fix; then inspect its UTC/time-zone setting and battery/reboot behavior. The data show repeated timestamps after the 24 March battery replacement, and GPS fixes from 11:00 onward are about six hours ahead of logger time. Set the logger to UTC, verify the 10-minute interval, watch two successive GPS fixes and several new records, and confirm timestamps are unique and advance by ten minutes. Save the before/after settings and raw export.

S02 is second-best: its pressure board was replaced on 21 March without calibration, and its elevation-adjusted pressure residual shifts about +7.6 hPa. But this affects one channel. S06's clock fault affects the timing of every channel and end-of-file coverage, and GPS provides a direct reference for checking the repair. I would prioritize S06.

## 2. My least certain call

The least certain call is the **S04 rain burst on 2 April, 16:10–16:30 UTC**. It records 33.4 mm in 30 minutes; all seven other stations record 0.0 mm, while S04 irradiance remains above 640 W/m². The maintenance log says the gauge funnel was cleared around 10:00 that day, making an instrument artefact plausible.

Against exclusion: a localized storm is possible, and cleaning was about six hours earlier—not at the burst. I would keep this as a provisional exclusion, not claim its cause is proven. The most useful extra observation is an independent nearby rain-gauge or radar accumulation for that exact 30-minute window.

## 3. Where the AI was wrong

An AI-generated report version said there were **15 review flags**. I checked `flags.csv` and reran `checker.py` on the supplied pack: both produce **26 flags**. Comparing the report metric with the generated output exposed the mismatch, and I corrected the report to 26. Generated summaries must be checked against source files.

## 4. Scaling to 500 stations

I would add strict schema/unit checks, station baselines, GPS/time validation, peer comparisons, severity levels and an audit trail recording the rule version and evidence. Automate exact-duplicate and missing-interval detection and clearly impossible values. Do not automatically delete plausible extremes, infer calibration from neighboring stations, or correct clocks without repeated independent GPS confirmation. Route ambiguous cases to a human queue ranked by network impact and confidence. Test rules on known-good and deliberately fault-injected data; keep raw data immutable and every transformation reversible.

## 5. By hand: S04 solar noon on 20 March 2025

S04 longitude in `stations.csv` is **−105.146°**.

- Longitude conversion: −105.146° ÷ 15°/hour = −7.0097 hours, about −7 h 00 min 35 s. Mean solar noon is therefore 12:00 + 7:00:35 = **19:00:35 UTC**.
- NOAA's approximate equation-of-time formula gives **EOT ≈ −8.16 minutes** for day 79 (20 March 2025). EOT = apparent solar time − mean solar time, so apparent time is about 8.16 minutes behind mean time. Add 8 min 10 s to the mean-noon UTC estimate: 19:00:35 + 00:08:10 = **19:08:45 UTC**, approximately **19:09 UTC**.

Solar noon helps interpret the daily sunlight/temperature cycle and check whether irradiance peaks occur at a plausible time. This is UTC, not local daylight time.
