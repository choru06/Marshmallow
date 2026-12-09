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

## Wave 5B 통합 검증 (2026-12-09)
HEAD의 SQLite 투영·행 크기·읽기 트랜잭션 보호를 보존하면서 예정일 검증을 함께 통합했다. WSL Python 3.12의 test_task_store.py 22개 통과, 변경 Python 3.9 문법 검사 통과. 동일 2,000행 benchmark의 baseline→candidate p50 ms는 blender 62.697→50.528, 모델링 50.976→38.131, render 작업 52.432→31.565였다. 모든 조회 결과 동등성을 확인했다. 빈 쿼리는 32.943→38.911로 측정됐고 코드상 빈 쿼리 경로는 동일하므로 전체 쿼리 성능 향상을 주장하지 않는다. 다른 Qt 검사와 병행한 WSL 합성 관측이며 실기 지연이 아니다.
