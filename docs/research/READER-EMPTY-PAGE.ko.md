# 빈 리더 페이지의 중복 SQL 조회 제거

기준 `96409d6e37b98b730ad64dd6fb5b0897316ff59d`. `reader_core.py`의 title-only/unfiltered count+page 경로는 동일한 read transaction에서 COUNT=0임을 알아도 payload SELECT를 다시 실행한다. 특히 일치하지 않는 제목 검색은 SQLite UDF를 전 기사에 대해 두 번 호출한다. COUNT=0이면 offset=0의 정확한 빈 페이지를 즉시 반환하되 기존 contextmanager의 storage checks와 COMMIT/rollback은 그대로 수행한다. body-search materialized CTE, nonempty results, page clamp, 모든 정렬/필터 계약은 변경하지 않는다. 신규 외부 코드·의존성·라이선스 없음.

## 대안 비교
기존 body CTE를 모든 title query/deep page에 확대하는 실험은 broad single-term 100 offset에서 10.26→15.96ms로 악화되었다. deep offset과 miss는 개선되지만 얕은 페이지 회귀와 추가 정렬/메모리를 피하기 위해 적용하지 않았다. count=0인 확정적 조건만 단락한다.

## 검증
Python 3.13.5, SQLite 3.46.1 실제 in-memory DB. 원본 class의 _article_filter/articles/article_page(4343 ASCII bytes, FNV-1a 49218cad)와 transaction/_read_rows(932 ASCII bytes, FNV-1a 21f739a3) 구간을 그대로 실행하고 storage check만 counter 대역. schema/index 구조 동일, 32 feeds × 500 rows, title fixture seed 1234 (Blender Café 한글, 렌더링 Straße cafe decomposed, Alpha beta gamma, asset alpha, other, 한글 NUL A + numeric suffix), body 'body'. 504개 필터/정렬/offset 결과 exact parity. 실제 Python unittest targeted 1/3→3/3, RED: 400 rows에서 match 800회, 빈 feed payload SELECT 실행. GREEN: 400회, SELECT 미실행. nonempty 157 rows, offset 100, 57 returned, transaction 종료 및 storage check count 유지.

31 paired runs after 2 warmups, perf_counter_ns. 16,000 rows, global title-only, offset 0. p50/p95 ms:

| query | old | new |
| --- | --- | --- |
| missing title | 23.340 / 25.613 | 10.180 / 11.294 |
| missing | 18.837 / 23.134 | 8.186 / 9.225 |
| alpha | 8.718 / 9.622 | 8.671 / 9.881 |
| alpha beta | 10.620 / 12.689 | 10.717 / 13.478 |
| 한글 | 8.365 / 9.257 | 8.389 / 9.128 |
| unfiltered | 0.312 / 0.466 | 0.339 / 0.405 |

missing title UDF calls at capacity 32,000→16,000. Existing normal query changes within small timing noise. Local test harness executes verified source slices, not full ReaderStore constructor or actual repository unittest suite. New full store regression cases are added to existing test_reader_pages.py; reproduce `python -m unittest apps.native.tests.test_reader_pages`. Full checkout DNS unavailable; CI/Qt pending. Not a complete app latency claim.
