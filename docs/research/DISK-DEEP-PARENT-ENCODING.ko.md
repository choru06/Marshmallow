# Disk scan: reuse exact byte length for deep non-ASCII parents

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. Existing recursive fd-relative scanner encodes the entire display path for every entry. In UTF-8/ASCII with surrogateescape only, length(prefix + name) equals length(prefix)+length(name); ASCII basename length is its encoded byte length. Apply only to long (>=128 code points), non-ASCII prefixes, retaining the original whole-path check otherwise (including other encodings/errors). Same 4096 byte threshold and check order before type/mount checks; no changed traversal, cancellation, progress, heap tie-break, filesystem metadata, inode checks, symlink behavior or publication. No persistent state.

Local Linux CPython 3.13.5 exact full source blobs 041243431ed982fcd69a78407cde7ee7706dfa71 -> 17bc98bfc87cd900a122900236830571b7bf394d. 30,000 generated UTF-8/surrogateescape length comparisons, actual fd-relative 4096/4097-byte leaves and invalid-byte names, 2/2 new regressions on exact test blob 98cd9393f8425cc1d105a6f682564b250a551e95. Actual temporary directories with 5000 regular empty files, hardlink, symlink, FIFO, invalid UTF-8 name, nested child; complete snapshot equality every sample. Mock alternate encoding/error metadata exercises fallback, not an actual alternate locale. 101 AB/BA warm pairs, 3 warmups. Final pinned CPU run:
| path | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| 16-level Korean | 19.0223/21.9062/23.2847 | 15.9823/19.2688/21.6597 |
| shallow | 19.6045/23.2784/25.5694 | 19.9201/23.0620/26.2575 |
| 16-level ASCII | 17.4425/21.0758/24.7098 | 17.7963/20.3319/51.0197 |

Deep target p50 16.0% reduction (1.19x), all three quantiles lower in pinned repeat; earlier unpinned final deep p50/p95/p99 20.8384/24.3971/28.1807 -> 16.9126/22.3364/37.6410, showing tail variability. Non-target p50 ~1.6–2.0% slower, ASCII p99 outlier despite unchanged encoding path; no general tail improvement claim. Broader first candidate rejected to reduce non-target risk. No OS cache flush, Qt/UI, or full system startup claim. Full checkout CI pending.
