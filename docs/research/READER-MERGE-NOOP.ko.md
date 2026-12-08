# Reader 동일 기사 갱신의 SQL 무변경 경로

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 merge는 feed title과 모든 article을 매번 UPDATE하며 각 row마다 Connection.execute를 호출한다. 기존 transaction, input order, id hash, insert seen, unread/starred, retention 및 rollback 유지. lazy executemany를 사용하고 4개 기사 content field와 feed title의 SQLite IS NOT 조건으로 실질적으로 달라진 데이터만 UPDATE. NULL 비교까지 안전하며 현재 schema는 해당 값 NOT NULL. DB schema/의존성/네트워크 변경 없음.

## 실행된 격리 검증
Linux CPython / SQLite in-memory (실제 production schema, 원문 merge 함수와 transaction; URL validator는 harness용 assert). GitHub와 로컬 method FNV-1a 동일: 기준 1507 chars f2b8233a, 후보 1963 chars b81186dc. 60개 random seed × 3번 merge(중복/신규/기존/retention/flags), 양쪽 120 malformed generator rollback 확인. 모든 SQL 행/플래그/순서 관련 필드 동일.

500개 기존 article, 200개 갱신, 한글 혼합 ~4KB 문자열, 40회 교차(4 warmup). ms:
| 시나리오 | 기준 p50/p95 | 후보 p50/p95 | SQL total_changes delta |
|---|---:|---:|---:|
| 동일 | 0.9751 / 1.2646 | 0.8330 / 0.9543 | 201→0 |
| 50% 변경 | 1.1889 / 1.4996 | 1.0076 / 1.3030 | 201→100 |
| 전체 변경 | 1.2728 / 1.4576 | 1.1064 / 1.2409 | 201→200 |
| 신규 및 retention | 2.0996 / 2.2986 | 1.9400 / 2.2471 | 401→400 |

total_changes는 논리 row mutation 수이지 물리 disk writes가 아니다. 실제 DB 저장소/Qt/네트워크 전체 시간 아님. 기존 `test_reader*.py` CI에 새 회귀 3개 추가. 실제 file-backed checkout 재현: `python -B apps/native/tests/benchmark_reader_merge.py --baseline /path/to/base --candidate /path/to/candidate --scenario same`. 작성 시점 이 전체 모듈 스크립트 및 CI는 미실행(전체 Git clone DNS 제한). #1271 인덱스 및 retention 경로와 독립(통합 시 양쪽 변경 유지), #1237 mark-read 별개.
