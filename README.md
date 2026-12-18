# QC Gate

Read-only quality checks on finished videos: ffprobe stream info, EBU R128
integrated loudness + true peak (ffmpeg ebur128), and a full decode pass
(`-xerror`). Writes one Notes-Rule QC note into the folder; never modifies
videos. Numbers only — you judge against your target loudness.

## Use

```
py -m qc_gate scan --folder C:\...\renders [--out NOTE.md] [--json]
```

Default note: `NOTES - QC Gate - <date>.md` in the scanned folder.

## Tests

```
py -m pytest tests/ -q
```

Fake-runner tests plus a real-ffmpeg test on a synthetic tone (skipped if
ffmpeg is absent). No paid APIs, no real media.
