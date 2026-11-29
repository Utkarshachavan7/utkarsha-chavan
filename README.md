Full name: Utkarsha Bapusaheb Chavan
Email: utkarshachavan176@gmail.com
Video link:https://drive.google.com/file/d/15Zy8KxxSqpfrd2vTAoZLu5nhkk-WchAb/view?usp=sharing
Run: python checker.py <path-to-unpacked-data-pack>

# Ridgeline data quality checker

This folder contains the checker, its generated `flags.csv`, and a one-page printable network health report. The data pack is not included.

## Run

From this folder, install the dependency with `python -m pip install -r requirements.txt`, then run the command above with the path to an unpacked pack that contains `data/`, `gps/`, `stations.csv`, and optionally `maintenance_log.md`:

```sh
python checker.py ../path/to/ridgeline_data_pack
```

The script writes `flags.csv` in the current working directory. It does not alter input files.

## What the checks do

- Enforce broad physical channel bounds and flag non-zero temperature flatlines.
- Flag long near-saturated relative-humidity episodes and extreme short-interval rain bursts.
- Compare valid GPS RMC UTC fixes with logger timestamps and propose a bounded clock correction when a persistent offset is confirmed. Repeated timestamps help identify a post-reset sequence.
- Compare pressure, wind and sunlit-versus-night temperature behavior with simultaneous peer stations when matching maintenance notes identify a possible sensor or exposure change.
- Identify exact duplicate rows and gaps in the expected 10-minute sequence.
- Keep one isolated high wind reading visible when it is plausible and lacks a fault pattern.

`exclude` means leave that channel/time out of the summary. `correct` states a proposed reproducible adjustment in the note. `keep` records an unusual but plausible value that should remain. Flags are evidence for review, not automatic proof; especially review the maintenance-linked and peer-comparison calls.

## Scope and limits

The checks are intentionally conservative and require the same folder layout. The checker does not interpolate gaps, estimate missing climate values, calibrate sensors from neighboring stations, or silently modify source data. The S06 clock adjustment is applied only to the later post-reset sequence. The S04 temperature flag applies to readings with GHI at least 400 W/m²; keep nighttime readings. Validation performed: the checker ran on the supplied Ridgeline pack and reproduced the 26-row flags file. A second-format smoke test was also run on a copy of the pack with one deliberately injected out-of-range temperature; the checker completed and emitted the additional flag as expected. This is a portability smoke test, not an independent field-data validation. If available, test once more on a separate pack from another source.
