# Directory scan: share the parent path policy

Baseline: `4068742b6841770d66a9997b00be68399993202e`. Follow-up to #1454 and #684, not a replacement for their shared suffix and regex policies.

The native file browser's bounded `scan_directory` is used for opening, refreshing and switching folders. Its scan loop formerly ran the complete-path safety regex for each potential open/compatibility candidate and found the final component again for suffix classification. With a resolved absolute directory and a single component from fd-based `scandir`, validate the directory once and then validate each component with the exact same shared `UNSAFE_PATH` pattern. The separator is not unsafe. Keep the full string length cap for compatibility, retain original Unicode suffix semantics, and leave standalone helper calls and execution approval checks unchanged. No caching across directories or scans, no extra I/O, no change to scan limit, metadata, identity tokens, ordering, retry or publication.

## Measurement (local CPython 3.13.5)

101 alternating pairs after three warmup pairs, each scanning a real temporary directory of 5,000 entries (regular files, dirs, broken links and FIFOs). Entire extracted scan/sort code matched remote FNV-1a baseline `daffed5d`, candidate `2c90432e`; actual OS calls, reconstructed dependency functions and fixture-relevant suffix membership. All full snapshots matched their baseline, not just row counts. Warm filesystem/cache only; no claim about cold storage, Qt or whole-app startup. Percentiles in ms, nearest rank.

| Fixture | p50 old/new | p95 old/new | p99 old/new |
| --- | ---: | ---: | ---: |
| Deep Unicode project path | 137.982 / 100.559 | 157.545 / 119.599 | 191.010 / 163.038 |
| Short parent | 51.811 / 51.127 | 91.560 / 95.231 | 94.292 / 106.460 |
| Unsafe parent | 49.453 / 48.071 | 86.093 / 86.866 | 102.988 / 96.919 |

Deep fixture: nine nested components of about 129 characters; the measured reduction is 27.1% at p50. Short-parent tails are mixed and show no reliable speedup; do not generalize the deep-path result.

21,450 additional component-policy comparisons across root, long, Unicode, control/Bidi, dot and near-4096-character paths and five mode types, all equal to the old extracted helper. Added regression tests compare the actual independently imported open/compat/preview policies and verify a single parent check for real directories, including unsafe parent and name. Full repository Python and Qt tests pending CI; direct repository clone and Qt unavailable locally.
