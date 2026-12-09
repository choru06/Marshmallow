# Directory scan: remove repeated parent path validation

Base 4068742b6841770d66a9997b00be68399993202e. FilesHost navigation and refresh use scan_directory(), which previously ran the same unsafe-control/bidi regex across the entire absolute path for each openable/compatibility candidate. Validate the resolved parent once per scan and check only the individual scandir name (single component; the joining slash is not in the unsafe set). Keep the exact full path length bound for compatibility, the suffix semantics, UTF-8 filtering, file mode and all descriptor, inode, mutation, selection and property identity checks. Preview hints remain independent of the open/compat approval policy. Actual open and compatibility operations retain full independent validation.

## Local evidence

CPython 3.13.5/Linux: exact production scan/_scan_hints/_name_key source extraction FNV-1a daffed5d -> 2c90432e, shared dependency helpers reconstructed from main with unchanged bodies/extension sets. Actual os.scandir(fd), lstat and real file fixtures; no Qt, no storage or device simulation. 20,000 generated hint cases (excluding impossible dot/dotdot scandir entries), including control/bidi, Unicode, suffix and path length cases matched; mixed real-directory snapshots including invalid UTF-8 names, links, FIFO, executable and limit behavior matched. 101 alternating warm-cache pairs, 3 warmups. Per-scan p50/p95/p99 in ms:
| 5,000-entry fixture | Baseline | Candidate |
|---|---|---|
| Short | 52.436 / 93.880 / 117.082 | 51.697 / 91.450 / 100.309 |
| Deep Unicode | 87.528 / 131.437 / 134.806 | 64.327 / 107.971 / 123.822 |
| Unsafe parent | 94.952 / 145.944 / 153.105 | 89.630 / 136.859 / 157.298 |

Short and unsafe p50 are small effects; unsafe p99 worsened ~2.7%, noisy fixture timings. No claim of faster storage, Qt rendering, cold cache, or full navigation latency. Separate attempts per fixture after combined command timed out. A separate identity-tuple optimization was discarded after inconsistent preliminary results. New real-file regression and reproducible benchmark script included. Run each mode separately against a baseline file from this base revision with unchanged helpers. Full repository CI/Qt pending.
