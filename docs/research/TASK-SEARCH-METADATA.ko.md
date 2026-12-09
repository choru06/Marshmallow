# Task search: skip body normalization when metadata satisfies all terms

Base a71d92b0f9588771014f91f1316386182dcb86b1. A task search matches whitespace-separated normalized terms independently over title/project/details/checklist. Existing concatenation uses a literal ASCII space (NFC starter and casefold-stable), so a term cannot cross this boundary; matching in the normalized metadata or body is equivalent. First normalize title + project; only normalize details + checklist for missing terms. Still materialize the same SQLite projection and validate returned checklist, preserve counts, ordering, limits, all result fields and errors on non-string corrupt rows. No cache or persistent private text, no DB write or schema change.

## Actual CPython SQLite comparison
Local CPython 3.13.5, exact repository view() extracted (FNV-1a 28800798 → 37eeb931). In-memory SQLite 2,000 rows, large mixed NFC/NFD descriptions and 8 checklist entries, 6 modes × 3 project selectors × 12 queries = 216 complete response equality; exhaustive scalar normalization at ASCII-space boundaries 2 × 1,114,112 comparisons passed. 11 alternating measured samples after warmup, median ms (SQL + Python view, excludes Qt):
| query | baseline | candidate |
|---|---:|---:|
| blender | 58.803 | 47.124 |
| 모델링 | 57.871 | 48.588 |
| render 작업 | 62.226 | 39.677 |
| blender 배경 | 64.763 | 62.907 |
| 재질 café | 65.751 | 66.176 |
| no match | 55.249 | 56.412 |
| empty | 26.977 | 27.350 |

Selective metadata matches benefit; body-only and no-match can be marginally slower. No claim of SQLite I/O elimination. Actual full repository test module and CI not yet run; two new regressions (metadata normalization work and Unicode/corruption behavior) plus benchmark added. Reproduce: git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/task_store.py > /tmp/task-baseline.py; python -m apps.native.tests.benchmark_task_view /tmp/task-baseline.py.
