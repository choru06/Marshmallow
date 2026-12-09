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

## Wave 4B 통합 검증 (2026-12-09)

#1320/#1325의 OPML 문자 보존 및 공통 파일 게시, #1329의 Atom XML 기준 URL,
#1346의 공개 DNS 대체 연결과 함께 통합했다. HEAD의 v2 스키마/인덱스,
배치 읽음 처리, Atom XHTML과 기존 fallback 기사 식별자를 유지한다.
네트워크는 CLOCK_BOOTTIME 전체 기한, 수신 단계별 제한, HTTP/1.0 chunked
거절, 연결 종료 후 파싱 및 파싱 종료 후 기한 검사를 유지한다.
TCP 대체 후보들은 최대 8초 예산을 공유하며 TLS 인증 실패는 재시도하지 않는다.

WSL Marshmallow에서 실제 파일 기반 benchmark worker를 현재 HEAD의 merge
함수와 통합 함수에 각각 실행했다. 같은 실행 환경/스키마에서 네 시나리오의
전체 DB snapshot digest가 모두 일치했다. SQL total_changes는 동일 201→0,
50% 변경 201→100, 전체 변경 201→200, 신규 및 retention 401→400이었다.
이는 논리 행 변경 비교이며 실행 시간 개선율을 주장하는 측정은 아니다.

Qt 6.12.1 Essentials, offscreen/software 환경에서 OPML 선택기/팝업의
literal label 표시를 검사한다. PR의 UI 회귀 테스트는 소유 범위를 지키기 위해
test_qml.py 대신 test_reader_opml.py에 둔다. PySide6가 없으면 이 UI 검사만
명시적으로 건너뛰므로 CI의 Qt 환경에서도 test_reader*.py discovery를 실행해야 한다.

최종 실행 결과: Qt 환경 Reader discovery 63/63 통과(실패/건너뜀 0),
기존 test_qml.py의 reader 필터 8/8 통과(QML 경고 0),
공유 게시 함수 관련 test_notes*.py 151/151 통과.
수정·추가 Python 파일 9개의 Python 3.9 문법 검사와 소유 파일 diff 공백 검사 통과.
실기기/실제 Wayland 세션은 이 검증에 포함하지 않았다. Rust 파일 변경 없음.
