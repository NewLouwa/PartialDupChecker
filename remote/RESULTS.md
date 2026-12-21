# DupChecker 0.21.0 synthetic benchmark

[Raw timings](results.csv) · [Français](../fr/RESULTS.md)

On an RTX 3060 12 GB, routing HEVC alone saved 42.1% of timeline generation time (12.4317 to 7.1995 s). Offloading every file saved 27.1% (12.9644 to 9.4524 s). Each comparison sums per-file medians of three alternating paired trials against its own four-thread CPU baseline. H.264 took longer remotely at both resolutions.

Two containers shared read-only local files on one host over an internal Docker network with mutual TLS. NVDEC decoded the video. The worker used CPU for hashing. All 102 timestamps and hashes per pass matched. Timings cover the timeline call including client overhead, excluding library enumeration, pair matching and inter-host storage latency. Only 8-bit 4:2:0 at 30 fps was tested.

## Repeat in isolation

Run `python3 remote/fixtures.py /tmp/new-fixtures` with FFmpeg and both encoders. Mount the new directory read-only at /media in both containers. Configure the worker and test client with dedicated certificates as in [Help](../HELP.md). In the separate CPU client with Python, NumPy, FFmpeg and ffprobe, run from the source root with assertions enabled.

```sh
PYTHONPATH=. PDC_BENCH_THREADS=4 PDC_BENCH_MODE=remote python3 remote/benchmark.py
PYTHONPATH=. PDC_BENCH_THREADS=4 PDC_BENCH_MODE=remote-hevc python3 remote/benchmark.py
```
