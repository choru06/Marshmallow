# PNG Sub scanline reuse

Base: `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`; original production blob `7d9189a488356871ce3f212ac62fdb0e9f7b727a`. Original project algorithm, no third-party code/dependencies.

Sub reconstruction is a pure function of the residual bytes and fixed bytes-per-pixel. Repeated nonzero residuals previously ran the same big-integer parallel prefix sum for every row. Remember only the last residual and its decoded bytes, comparing exact byte strings. A Paeth row with an all-zero predecessor is already routed through the same Sub function; all other filters and validation/cancellation remain unchanged. The two retained byte strings have at most 64 KiB combined payload (8192 pixels x 4 bytes x 2), local to a single decode.

CPython 3.13, synthetic RGBA/RGB fixtures, complete nearest preview (decompression, reconstruction, sampling, encoding), alternating order, 2 warmup pairs and 5 measured pairs; full returned tuple byte-identical for every run.

| Fixture | Baseline median ms | Candidate median ms | Speedup |
|---|---:|---:|---:|
| 8192x256 RGBA repeated residual | 151.812 | 16.145 | 9.40x |
| 8192x256 RGBA 8-row bands | 150.498 | 32.154 | 4.68x |
| 8192x128 RGBA unique | 80.628 | 75.949 | 1.06x |
| 257x256 RGB unique | 9.291 | 8.557 | 1.09x |

These results apply only to these synthetic workloads, not general PNGs, GUI frame time or real-device latency. One repeated candidate measurement was 106.837ms; median is reported, not best case. Unique-row differences may be noise.

Four unittest methods passed against exact production candidate and baseline BoxSampler, with isolated preview constants (no full checkout). Independent scalar filter encoding, all four channel layouts, mixed filters, IDAT fragmentation, Paeth nonzero predecessor, near miss, nearest/box, per-call isolation and cancellation. Full CI not yet verified.

Reproduction:
```sh
git show ea85ec5a15775cec6fbdb750ffbe4d824bf0d967:apps/native/files_png_preview.py > /tmp/png_sub_base.py
python -m unittest discover -s apps/native/tests -p test_png_sub_cache.py -v
python tests/benchmark_png_sub_cache.py /tmp/png_sub_base.py
```
