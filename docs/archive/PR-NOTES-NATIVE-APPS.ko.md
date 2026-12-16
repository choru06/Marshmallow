# 네이티브 앱 · MallowKit PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **60건**

`apps/native/` 기본 앱(파일·메모·음악·동영상·사진·PDF·압축·리더·글꼴·디스크·계산기·캘린더·할 일·레퍼런스·클립보드) 및 `MallowKit` 관련 PR 설계·검증 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `ARCHIVE-CREATE-NAMES.ko.md` | ZIP 생성 사전 경로 검증 재사용 |
| `ARCHIVE-FINAL-BOUNDARY.ko.md` | ZIP 압축 해제 최종 승인 경계 |
| `BOARD-PREVIEW-PUBLICATION.ko.md` | 참조 보드 미리보기 및 가져오기 소유권 |
| `BOARD-STORAGE-GENERATION.ko.md` | Reference board storage generation |
| `CALCULATOR-HISTORY-FIND.ko.md` | 계산기 기록 찾기 · 2026-12-08 |
| `CALENDAR-MONTH-CELL-INDEX.ko.md` | Month recurrence cell index |
| `CLIPBOARD-ARM-TRANSACTION.ko.md` | 이전 창 붙여넣기 준비 트랜잭션 |
| `DISK-DEEP-PARENT-ENCODING.ko.md` | Disk scan: reuse exact byte length for deep non-ASCII parents |
| `DISK-LAZY-RANK-ROWS.ko.md` | Disk scanner: 순위 진입 여부를 먼저 판단 |
| `FILE-SCAN-PARENT-VALIDATION.ko.md` | Directory scan: remove repeated parent path validation |
| `FILE-VIEW-NARROWING.ko.md` | 파일 탐색의 검색 후보 범위 재사용 |
| `FILES-COPY-PARENT-APPROVAL.ko.md` | 파일 복사의 원본 부모 승인 경계 |
| `FILES-COPY-REUSABLE-BUFFER.ko.md` | 사용자 공간 파일 복사의 재사용 버퍼 |
| `FILES-DEFER-COMPAT-SETUP.ko.md` | Delay compatibility setup guidance until explicit inspection |
| `FILES-FOLDER-FINAL-BOUNDARY.ko.md` | 폴더 복사 최종 취소 경계 |
| `FILES-LAZY-SPLIT-PANE.ko.md` | Files: instantiate the unused split pane only on request |
| `FILES-MIXED-INITIALS-LAZY.ko.md` | Mixed Korean initial search: bounded lazy projection |
| `FILES-NATURAL-KEY-REGEX.ko.md` | File natural sort regex reuse |
| `FILES-PROPERTIES-ELAPSED.ko.md` | 파일 속성 조회의 elapsed publication 경계 |
| `FILES-REGISTRY-IMPORT-BOUNDARY.ko.md` | File scanning: remove unrelated application-registry imports |
| `FILES-SCAN-PARENT-POLICY.ko.md` | Directory scan: share the parent path policy |
| `FILES-SHARED-SCAN-HINTS.ko.md` | 파일 스캔의 공유 metadata hint 판정 |
| `FILES-TRASH-SELECTION-CAP.ko.md` | 휴지통 일괄 선택 상한에서 조기 종료 |
| `FILES-WORD-SEARCH.ko.md` | Files: 단어 조합 검색 |
| `FONT-CATALOG-PRINTABILITY.ko.md` | Font catalogue Unicode validation without Python per-character iteration |
| `FONT-FAVORITE-COMMIT-IDENTITY.ko.md` | 글꼴 즐겨찾기 COMMIT 직후 저장소 세대 검증 |
| `FONT-FAVORITES-STORAGE-BOUNDARY.ko.md` | Font favorites storage observation and row allocation |
| `MUSIC-FD-OWNERSHIP.ko.md` | Music inspection descriptor ownership |
| `MUSIC-IMPORT-START.ko.md` | 음악 가져오기 작업 제출 경계 |
| `MUSIC-INSPECTION-CACHE.ko.md` | 음악 반복 가져오기: 검증된 메타데이터 관측 재사용 |
| `MUSIC-PLAYBACK-PATH-BOUNDARY.ko.md` | 음악 재생 경로 검증 일원화 |
| `MUSIC-SORT-NEEDED-KEYS.ko.md` | Music library: normalize only meaningful tie-breakers |
| `MUSIC-STORAGE-GENERATION.ko.md` | Music library storage generation |
| `NATIVE-BUNDLE-GUARD-ISOLATION.ko.md` | Native startup: isolate the installation guard |
| `NATIVE-INITIAL-SNAPSHOT-REUSE.ko.md` | Native initial snapshot reuse |
| `NATIVE-LOADING-CONTRAST-BOUNDS.ko.md` | Native loading: bounded contrast work |
| `NATIVE-RECORD-CONSENT-DEADLINE.ko.md` | Native recording: suspend-aware consent deadline |
| `NATIVE-RECORD-EVENT-RETIREMENT.ko.md` | Native recording event retirement |
| `NATIVE-SESSION-DIAGNOSTIC-IDENTITY.ko.md` | Native session diagnostic identity |
| `NATIVE-STARTUP-CONFIGURED-PROFILE.ko.md` | Saved-profile native startup comparison |
| `NATIVE-STARTUP-PROFILE-EVIDENCE.ko.md` | Native startup paired readiness: fresh and primed private profiles |
| `NATIVE-STARTUP-STAGE-DIAGNOSIS.ko.md` | Native startup stage diagnosis |
| `NATIVE-STARTUP-THEME-PRIME.ko.md` | Native startup: reuse the already-built complete theme |
| `PDF-LAYOUT-SEARCH.ko.md` | PDF 검색: 레이아웃 독립 문구 및 물리 페이지 중복 제거 |
| `PDF-SEARCH-TEXT-CACHE.ko.md` | PDF 반복 검색의 PDFium 텍스트 추출 재사용 |
| `PHOTO-ASSOCIATION-LAUNCH.ko.md` | Photo association launch: selected payload only |
| `PHOTOS-WORK-OWNERSHIP.ko.md` | 사진 앱 작업 제출과 완료 소유권 — 2026-12-10 |
| `PNG-BINARY-ALPHA-LANES.ko.md` | PNG binary alpha — exact packed-lane reduction |
| `PNG-BOX-SINGLE-ROW-LANES.ko.md` | PNG 반복 행 축소의 정수 레인 재사용 (2026-12-10) |
| `READER-CHUNK-FRAMING.ko.md` | RSS/Atom HTTP chunk framing |
| `READER-EMPTY-PAGE.ko.md` | 빈 리더 페이지의 중복 SQL 조회 제거 |
| `READER-MERGE-NOOP.ko.md` | Reader 동일 기사 갱신의 SQL 무변경 경로 |
| `READER-STORAGE-GENERATION.ko.md` | Reader storage generation consistency |
| `TASK-SEARCH-METADATA.ko.md` | Task search: skip body normalization when metadata satisfies all terms |
| `TASK-SEARCH-REFINEMENT.ko.md` | Task search — same-class refinement |
| `VIDEO-WEBVTT.ko.md` | 영상 외부 WebVTT 평문 자막 |
| `ZIP-CENTRAL-BUFFER.ko.md` | ZIP central directory bounded-buffer validation |
| `ZIP-LOCAL-HEADER-CONSISTENCY.ko.md` | ZIP local header consistency |
| `ZIP-VALIDATED-PARENT.ko.md` | ZIP plan: reuse already verified exact ancestor paths |
| `png-sub-scanline-reuse.md` | PNG Sub scanline reuse |

---

## `ARCHIVE-CREATE-NAMES` — ZIP 생성 사전 경로 검증 재사용

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 create_zip은 모든 멤버의 모든 구성 요소를 반복 검증하고 NFC/casefold했다. 기존 extraction의 bounded component cache를 creation preflight에 재사용하고 root key를 캐시에 포함. 원본 path length/depth/component/portable conflict 검사 및 plan order 유지. 캐시 수명은 한 create preflight, 5000 entry manifest 제한 내에서만 보관. 추가 compression/IO 최적화나 보안 계약 변경 아님.

Linux CPython 3.13.5, 실제 _component/_parts와 원래 preflight loop 및 신규 helper 추출본. 500개 seeded randomized path sets 동등(정상/거절 사유), 4/4 tests. 103-entry nested fixture의 component+normalize 호출 각각 406→103. 5000-entry 41쌍 교대 AB/BA, ms p50/p95 flat 24.710/34.942→16.194/26.972, nested 52.120/69.722→18.498/28.257. 합성 이름 preflight 단계만 측정, 전체 archive latency/메모리 개선율 아님. cache는 고유 구성 요소만큼 메모리 추가 사용. 기존 archive CI discovery. 전체 checkout/Qt/CI 미검증.

재현:
python3 -B -m unittest apps.native.tests.test_archive_create_names
python3 -B -m apps.native.tests.benchmark_archive_create_names

## `ARCHIVE-FINAL-BOUNDARY` — ZIP 압축 해제 최종 승인 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. build 내부 _source 종료 후 staged manifest scan 동안 ZIP 원본이 교체될 수 있고, 마지막 check_cancel이 대상 경로 검증 뒤에 있었다. 최종 check_cancel 후 원본 regular inode/metadata 재검증, 이어 destination/stage/staged root 검증 뒤 RENAME_NOREPLACE 수행. 기존 post-publication receipt, cancellation 및 mtime 복원 유지. 원본에 대한 원자적 CAS나 비협조적 동시 mutation 방지는 아니다.

Linux CPython 3.13.5, 원본/후보 _publish 전체 함수 FNV-1a d1dba037/57698ed4. 실제 _source, archive_fs._plan/renameat2와 ZIP reader fixture build를 이용한 4개 비교 테스트(8회 실제 실행) 통과: source 교체 기존 True+게시→후보 ValueError+미게시, destination 교체 기존 False+retired 게시→후보 ValueError+미게시. 정상/취소/FD 수 및 staging cleanup 유지. 실제 전체 extract_zip 신규 회귀 4 tests를 기존 CI에 추가했으나 로컬은 _publish/_source 추출본 및 ZIP fixture build를 사용했다. 전체 checkout/Qt/CI 미검증.

재현: python3 -B -m unittest apps.native.tests.test_archive_final_boundary

## `BOARD-PREVIEW-PUBLICATION` — 참조 보드 미리보기 및 가져오기 소유권

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. _reload는 새 preview paths를 게시한 뒤 boardChanged를 동기 발행한다. 관찰자가 그 안에서 다른 보드를 선택하면 새로운 paths를 게시하고 기존 previews를 청소한다. 바깥 호출은 오래된 로컬 paths로 돌아와 새 미리보기를 삭제한다. 실제 임시 JPEG 이름과 파일 쓰기로 재현. 정리 기준을 현재 게시된 _preview_paths로 교체. 이미지 ID/digest URL 및 파일 경계 유지.

동일 import worker submission failure pattern은 실패한 pool을 취소·교체하여 다음 제출이 거부된 decode를 실행하지 않도록 한다. busy notification 전에 queued delivery 등록. _finish는 commit/reload/preview 정리까지 busy를 유지하고 중첩 completion을 차단하며 최종 알림 전에 해제한다. close가 중간에 발생하면 더 이상의 완료 알림 없음. 기존 보드 데이터/배치/라이선스 변경 없음. DB commit 성공 뒤 독립 reload 실패 처리 개선은 별도 범위.

검증: Python 3.13.5 실제 ThreadPoolExecutor, 임시 filesystem, _reload/_write_preview와 importBoardImages/_finish 원본 구간 UTF-16 FNV-1a f2347016/3ac9a0af, 후보 3084fcdb/33db3922. 실제 메서드 수행, store/Qt signal/QUrl 대역. 기존 0/4 (3 failures, 1 error), 수정 4/4. 실제 BoardStore/Pillow/Qt host 테스트 4개를 기존 test_board_qml.py에 추가. Qt runtime/full checkout 미확보, 실제 Qt CI 필요.

## `BOARD-STORAGE-GENERATION` — Reference board storage generation

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. BoardStore의 초기 private_path 이후 연결 retirement 검증 누락을 공통 PrivateStorageIdentity로 해결한다. transaction 전/commit 전후, direct boards/cards 전후 검증으로 이미지 preview cache snapshot 및 모든 mutation을 보호한다. add/arrange/restore_layout은 기존 transaction 경계에 의존한다. 기존 schema, preview size, data_version invalidation, edit revisions 유지. #1674의 SQLite 길이 제한과 별개의 변경. 관찰된 retirement만 영구 폐기하며 같은 UID sandbox/모든 race 방어를 의미하지 않는다. commit 이후 감지 시 이미 완료된 commit은 rollback할 수 없다. 기존 표시 UI cache 자체는 범위 밖.
실제 CPython 3.13.5/SQLite 3.46.1, 원본 production BoardStore ctor~card_snapshot FNV-1a f33aefb4→5857b710, edit/remove/rename e6728289, remove_board 78946951 로컬 일치. 실제 schema, PrivateStorageIdentity, geometry/identity/label 및 파일시스템 fixture. RED 7 failures → GREEN 5/5. 네 read (cached/uncached snapshot 포함), 다섯 mutation, 파일/부모 교체, 권한 복원, commit 전 rollback, 동시 연결/정상 preview cache invalidation. add/arrange 및 실제 이미지 decoding/Qt 전체 테스트는 미실행. 
```sh
python -m unittest discover -s apps/native/tests -p test_board_storage_generation.py -v
```

## `CALCULATOR-HISTORY-FIND` — 계산기 기록 찾기 · 2026-12-08

#### 범위와 사용자 비용

초기 조사 기준: main `883e71e6f5758ac09d5a8631bea5a609cc133e40`. 작업 중 갱신된 main `5af0f2319dc10ac23ed0653f2e486ddfbf2341d4`까지의 변경 경로를 비교하여 이번 수정 파일과 겹치지 않음을 확인하고 최신 main으로 다시 분기했다. 기본 계산기(계산 노트 #617 및 통합 #764와 다른 기능). Apple [Calculator 기록](https://support.apple.com/guide/calculator/see-previous-calculations-calceebf81c8/mac)은 식/결과 복사, KDE [KCalc](https://docs.kde.org/stable_kf6/en/kcalc/kcalc/usage.html)는 결과 스택의 키보드 탐색을 제공한다. 마시멜로는 이 기능을 참고하되 기록의 원래 식과 정밀한 Decimal 결과를 함께 검색하여 일치 기록의 식 사용·결과 사용·복사를 직접 실행하도록 한다.

- 기존: 기록 열기 → 최대 20개 행을 훑고 스크롤 → 원하는 식/결과 사용 또는 복사.
- 변경: 기록 → 검색(필요한 경우만) → 식 또는 원문/천 단위 표시 결과 입력 → 일치 행의 행동. 키보드로 식 입력 중 Ctrl+H 한 번에 기록 검색으로 이동, Enter/Down으로 첫 일치 행의 식 사용 버튼으로 이동(자동 실행 없음). 검색어 지우기 즉시 복구. Ctrl+Shift+C는 현재 결과 원문을 직접 복사하며 Ctrl+C의 편집기 선택 복사는 변경하지 않는다.
- 숫자 변환 없이 검색하고 안정 ID 및 원래 정밀도를 유지한다. 검색은 현재 창의 메모리 전용 기록만 대상으로 하며 AI/외부 저장·자동 계산·삭제 없음. 모두 지우기는 기존 확인을 거쳐 모든 기록에 적용된다.
- MallowKit의 48px hit target, 테마, 눌림 모션 유지. 키패드 연산자 서체 강조 및 읽기 이름 추가. 검색이 접혀 있을 때 기본 카드 목록의 공간을 유지하도록 구성했다. Qt 실제 화면과 사용자 과제 시간 실측 전이며 우월성이나 전체 성능 향상을 주장하지 않는다.

#### 격리 측정

CPython 3.13.5, main의 실제 getter 본문 `return deepcopy(self._calculations)`와 새 본문 `return [entry.copy() for entry in self._calculations]`을 같은 합성 기록 리스트에서 비교했다. 10,000회씩 11회, 실행 순서 교대, 중앙값(마이크로초/회).

| 기록 수 | 기존 | 변경 | 배율 |
|---:|---:|---:|---:|
| 0 | 0.5252 | 0.0617 | 8.52 |
| 1 | 1.8806 | 0.1093 | 17.20 |
| 20 | 28.3413 | 0.9740 | 29.10 |

각 행은 int ID와 str 식/결과로 제한되므로 dict 복사로 격리를 유지한다. 측정은 본문 사본/합성 레코드이며 Qt 변환·프레임·메모리·CPU/GPU·I/O 및 앱 시작 시간은 포함하지 않는다. 20개에서 약 27μs 차이이므로 앱 전체의 체감 향상을 단정하지 않는다.

Node v22.16.0 격리된 기존 CalculatorFormat.js(블롭 ffbd506cfaa073dde208e9cd753d42523b29cdda)에서 새 검색 테스트 3개 실패(함수 없음), 동일 변경본(0234bb25611456c51e6462e7488e184f03cc7557)에서 3/3 통과. 로컬 테스트는 동일 VM 로딩 방식의 축소 어댑터를 사용했다. 후속으로 저장소의 원본 JS 로더와 기존 표시 테스트 2개를 포함한 전체 5개를 로컬 Node 실제 러너로 실행하여 5/5 통과(모듈 및 로더·테스트 사본). CI에서 전체 저장소 재검증이 필요하다. Python 스냅샷 격리 및 실제 Qt 클릭·키 입력 회귀 추가.

#### 남은 합격 게이트

- Native apps / MallowKit CI 전체 확인 및 #764 통합 시 Calculator.qml/공통 테스트/CI 경로의 병합 검토. 기존 PR에 이미 계산 노트 단축키가 있으므로 새 단축키는 계산식 편집기 포커스 범위에 한정한다.
- 같은 Qt/Wayland 환경, 320px·390px·720px, 글자 130%, 밝은/어두운/고대비/간소화에서 변경 전후 화면과 접근성 트리 검증. 20개 기록의 특정 값 찾기·복사·재사용 소요 시간 및 키/터치 횟수, IME 조합과 키 반복, 실제 입력 지연/프레임/시작/PSS/CPU/GPU/I/O 기록.
- 로컬 git clone은 DNS 오류, PySide6 미설치로 전체 체크아웃·Qt 실측·캡처·실기기 검증은 수행하지 못했다. CI 및 실화면 증거 확보 전 Draft를 유지한다.

## `CALENDAR-MONTH-CELL-INDEX` — Month recurrence cell index

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 월 반복 일정이 42일 grid를 매번 전수 탐색하는 비용을 제거한다. 월 반복 일정이 실제로 있을 때에만 day-of-month별 셀 위치를 구축하며, 42일 grid에서 동일 숫자는 최대 2개다. lo/hi inclusive, 29/30/31일이 없는 달 건너뛰기, 범위 밖 셀 count 0, 일정 정렬/agenda limit, 주간 경로 및 SQL은 유지. 외부 의존성 없음.
#### 실제 SQLite 검증
CPython 3.13.5/SQLite 3.46.1, GitHub production view 함수 원본/후보 FNV-1a 259c1b16/a87cc24 일치 확인. 실제 constructor/transaction/civil/view_days/occurs_on 및 PrivateStorageIdentity 포함 최소 모듈. 신규 RED 1 failure(84,000 number reads) → GREEN 3/3(42 reads). 4×2 mixed/dense/sparse/monthly view 및 71×2 seeded/경계 월·주간 view exact equality against per-day oracle (151 views including access-count test). 1900/2000/2100 leap, 월말, 범위 시작/종료, agenda limit 유지. 전체 checkout/Qt/CI 미실행.
#### 전체 CalendarStore.view 2,000 rows, 동일 DB
6 paired warmups 후 51 AB/BA pairs per mode, perf_counter_ns; baseline/candidate result exact. P50 ms:
|mode|baseline|candidate|
|---|---:|---:|
|dense daily|8.495|8.475|
|sparse none|7.963|8.006|
|monthly|12.064|8.739|
|mixed|10.288|9.485|

monthly 1.38×, mixed 1.08×; dense/sparse essentially unchanged. 독립 첫 실행에서도 monthly 11.650→8.322 (1.40×), mixed 9.562→8.570. 실제 UI 응답 시간이나 FPS 아님.
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:apps/native/calendar_core.py >/tmp/calendar-old.py
python -m unittest discover -s apps/native/tests -p test_calendar_month_index.py -v
python -m apps.native.tests.benchmark_calendar_month_index /tmp/calendar-old.py
```

## `CLIPBOARD-ARM-TRANSACTION` — 이전 창 붙여넣기 준비 트랜잭션

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [selection protocol](https://wayland.freedesktop.org/docs/book/Protocol.html)은 keyboard focus와 selection 관측을 연결한다. [Qt signal handlers](https://doc.qt.io/qt-6/qtqml-syntax-signals.html)에서 속성 변경은 핸들러를 호출하므로 준비 과정의 공개 필드는 재진입 경계다. 기존 ClipboardPasteGate의 handoff는 pending 해제 시에만 재진입을 차단한다. arm()은 target/expected/armedAt 등 공개 속성 쓰기 전에 예약하지 않으므로 관측된 privacy/history/focus/clipboard 변경을 놓치거나 다른 arm이 교차한다.

준비 의도를 임시 객체로 예약하고 관측된 변경 시 monotonic retire. 정리 중에도 예약 유지. 실패는 false 반환 및 민감 텍스트·대상·시간·타이머 제거, 성공은 기존 2초·대상 검증/Wayland unobservable empty clipboard/handoff 정책 유지. helper/키 주입 권한이나 프로토콜 변경 없음.

실제 QML 함수 본문과 기존/신규 JS 테스트를 동일 V8 assertion 대역에서 실행: main 116/220 불일치 → 후보 3 tests 220 assertions 통과. 6 공개 속성×5 관측/재진입 경계, 정상 1회 dispatch 및 이전 handoff 테스트 유지. 실제 Qt fixture 추가, Qt/Wayland/전체 Node suite 미실행. 실기기 latency 수치 주장 없음.

#### 취소 경계 추가 검토

일반 cancel()에서도 pending=false가 먼저 노출되면 새 arm()을 수락한 뒤 이전 취소가 새 상태를 덮어쓸 수 있다. 취소 예약을 정리 완료까지 유지하며, 여섯 공개 속성 각각에서 재진입을 거절하고 취소 이후 새 요청은 정상 전송하는 회귀 테스트를 추가했다. 이전 후보에서 신규 테스트 실패(pending: true !== false), 개선 후보에서 실제 함수 본문 V8 대역 4 tests / 280 assertions 통과. Qt 런타임 및 전체 CI 미실행.

## `DISK-DEEP-PARENT-ENCODING` — Disk scan: reuse exact byte length for deep non-ASCII parents

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. Existing recursive fd-relative scanner encodes the entire display path for every entry. In UTF-8/ASCII with surrogateescape only, length(prefix + name) equals length(prefix)+length(name); ASCII basename length is its encoded byte length. Apply only to long (>=128 code points), non-ASCII prefixes, retaining the original whole-path check otherwise (including other encodings/errors). Same 4096 byte threshold and check order before type/mount checks; no changed traversal, cancellation, progress, heap tie-break, filesystem metadata, inode checks, symlink behavior or publication. No persistent state.

Local Linux CPython 3.13.5 exact full source blobs 041243431ed982fcd69a78407cde7ee7706dfa71 -> 17bc98bfc87cd900a122900236830571b7bf394d. 30,000 generated UTF-8/surrogateescape length comparisons, actual fd-relative 4096/4097-byte leaves and invalid-byte names, 2/2 new regressions on exact test blob 98cd9393f8425cc1d105a6f682564b250a551e95. Actual temporary directories with 5000 regular empty files, hardlink, symlink, FIFO, invalid UTF-8 name, nested child; complete snapshot equality every sample. Mock alternate encoding/error metadata exercises fallback, not an actual alternate locale. 101 AB/BA warm pairs, 3 warmups. Final pinned CPU run:
| path | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| 16-level Korean | 19.0223/21.9062/23.2847 | 15.9823/19.2688/21.6597 |
| shallow | 19.6045/23.2784/25.5694 | 19.9201/23.0620/26.2575 |
| 16-level ASCII | 17.4425/21.0758/24.7098 | 17.7963/20.3319/51.0197 |

Deep target p50 16.0% reduction (1.19x), all three quantiles lower in pinned repeat; earlier unpinned final deep p50/p95/p99 20.8384/24.3971/28.1807 -> 16.9126/22.3364/37.6410, showing tail variability. Non-target p50 ~1.6–2.0% slower, ASCII p99 outlier despite unchanged encoding path; no general tail improvement claim. Broader first candidate rejected to reduce non-target risk. No OS cache flush, Qt/UI, or full system startup claim. Full checkout CI pending.

## `DISK-LAZY-RANK-ROWS` — Disk scanner: 순위 진입 여부를 먼저 판단

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 모든 regular file에 표시용 dict를 만들고 allocated/logical heap 각각에 함수 호출 및 metric dict lookup을 수행했다. 두 독립적인 top-K 진입 조건을 스칼라로 먼저 판단하여 양쪽 탈락 시 dict 생성하지 않음. 각 heap에서 최신 방문 우선 동점 순서 유지(공유 sequence는 개별 heap 내 엄격 증가), 실제 파일 stat, 디렉터리 traversal, 취소, hardlink dedup, 카테고리 및 결과 구조 동일. 동일 점수에서는 기존과 같이 교체 필요.

Linux 컨테이너에서 저장소의 독립 모듈 disk_scan.py 전체를 옮겨 실행했다. real filesystem 90개 sparse/allocated 파일 full sort 비교, 203개 정렬된 실제 DirEntry fixture: 기준 row 생성 406회(회귀 1 실패), 후보 6회(2/2 통과).
8,000 files + 8 dirs, warm filesystem, 21쌍 AB/BA, 전체 결과 equality:
- mixed p50 25.786→24.386ms, p95 27.070→25.454ms.
- ties p50 27.718→27.599ms, p95 30.375→28.710ms.
실제 파일시스템이지만 합성 파일 구성, GUI나 실제 디스크 cold cache 결과 아님. 실기/전체 CI 미검증.
```sh
python3 -B -m unittest apps.native.tests.test_disk_rank apps.native.tests.test_disk_lazy_rank
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/disk_scan.py >/tmp/mm-disk-base.py
python3 -B apps/native/tests/benchmark_disk_rank.py --baseline /tmp/mm-disk-base.py --candidate apps/native/disk_scan.py
```

## `FILE-SCAN-PARENT-VALIDATION` — Directory scan: remove repeated parent path validation

Base 4068742b6841770d66a9997b00be68399993202e. FilesHost navigation and refresh use scan_directory(), which previously ran the same unsafe-control/bidi regex across the entire absolute path for each openable/compatibility candidate. Validate the resolved parent once per scan and check only the individual scandir name (single component; the joining slash is not in the unsafe set). Keep the exact full path length bound for compatibility, the suffix semantics, UTF-8 filtering, file mode and all descriptor, inode, mutation, selection and property identity checks. Preview hints remain independent of the open/compat approval policy. Actual open and compatibility operations retain full independent validation.

#### Local evidence

CPython 3.13.5/Linux: exact production scan/_scan_hints/_name_key source extraction FNV-1a daffed5d -> 2c90432e, shared dependency helpers reconstructed from main with unchanged bodies/extension sets. Actual os.scandir(fd), lstat and real file fixtures; no Qt, no storage or device simulation. 20,000 generated hint cases (excluding impossible dot/dotdot scandir entries), including control/bidi, Unicode, suffix and path length cases matched; mixed real-directory snapshots including invalid UTF-8 names, links, FIFO, executable and limit behavior matched. 101 alternating warm-cache pairs, 3 warmups. Per-scan p50/p95/p99 in ms:
| 5,000-entry fixture | Baseline | Candidate |
|---|---|---|
| Short | 52.436 / 93.880 / 117.082 | 51.697 / 91.450 / 100.309 |
| Deep Unicode | 87.528 / 131.437 / 134.806 | 64.327 / 107.971 / 123.822 |
| Unsafe parent | 94.952 / 145.944 / 153.105 | 89.630 / 136.859 / 157.298 |

Short and unsafe p50 are small effects; unsafe p99 worsened ~2.7%, noisy fixture timings. No claim of faster storage, Qt rendering, cold cache, or full navigation latency. Separate attempts per fixture after combined command timed out. A separate identity-tuple optimization was discarded after inconsistent preliminary results. New real-file regression and reproducible benchmark script included. Run each mode separately against a baseline file from this base revision with unchanged helpers. Full repository CI/Qt pending.

## `FILE-VIEW-NARROWING` — 파일 탐색의 검색 후보 범위 재사용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 탭별 정렬 및 이름 정규화 캐시는 이미 있으나 매 검색마다 전체 최대 5000개 행을 다시 검사한다. 동일 행 목록·정렬·숨김·분류 상태에서 새 NFC/casefold 문자열이 이전 문자열을 포함할 때만 이전 후보의 부분집합을 검사한다. Unicode 조합 및 backspace에서 조건 불충족 시 전체 검사. 한 탭에 최대 하나의 비어 있지 않은 검색 결과 tuple만 유지하고 호출자에는 독립된 list를 반환한다. 읽기 전용 row만 재사용; 변경된 파일 승인 매핑은 snapshot으로 교체하며 변경 행/탭 탐색에서 캐시를 폐기한다.

#### 작성 시점 검증 (Linux CPython, repo 전체 checkout 아님)
GitHub 소스의 순수 filter_rows/BrowserTab 관련 구간을 로컬에 복원하여 FNV-1a 일치 확인(기준 d2a0b77c/c8cd832e, 후보 85f364a9/20f37fbe). 새 회귀 조건은 기준에서 5000개 전수 검사 7회로 실패, 후보에서 5000,92,92,92,92,92,92로 통과. 정렬 3×숨김 2×분류 4×검색 15개 + 동일 결과 list 변이/스냅샷 변경과 승인 매핑 교체를 실제 함수로 확인.

5000개 혼합 파일 합성 데이터, 동일 Python 프로세스 안에서 양쪽 함수 교차 40회(1회 워밍업), 한글 혼합 검색 9단계(이름 인덱스 초기화 포함), 결과 일치:
- 기준 p50 5.308 ms / p95 5.908 ms / max 6.600 ms
- 후보 p50 1.444 ms / p95 1.609 ms / max 1.706 ms
- p50 약 72.8% 감소. Qt 프레임, 실제 파일시스템 I/O 또는 전체 앱 성능 수치 아님.

전체 모듈 재현: `python -B -m unittest apps.native.tests.test_files_search_narrowing`, `python -B apps/native/tests/benchmark_file_view_narrowing.py --baseline /path/to/base --candidate /path/to/candidate`. Native apps CI의 test_files*.py에 새 회귀 포함. 전체 저장소 Git clone/DNS 제한 때문에 정식 모듈 전체 테스트와 Qt 실기 검증은 미실행.

## `FILES-COPY-PARENT-APPROVAL` — 파일 복사의 원본 부모 승인 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 일반 paste 단일 및 batch copy는 CopyPlan.parent_id를 전달하지 않았으나 move/split copy는 전달했다. 이미 만들어진 두 디렉터리의 동일 inode hardlink를 사용해 부모 경로를 교체해도 file_identity가 그대로 유지되는 경우를 재현. 기존 copy_file의 source_directory 검증을 일반 단일 및 모든 batch item에 전달. batch optional keyword는 기존 비 GUI 호출을 유지하고, 제공 시 동일 부모 경로와 3-field tuple을 검증한다. 기존 collision/cancellation/partial receipt 및 no-replace 계약 유지. folder copy 및 같은 UID 비협조적 rename의 원자적 CAS 보장은 범위 밖.

로컬 CPython 3.13.5 실제 임시 디렉터리 및 hardlink/fsync/link publication: 기존 무바인딩 경로가 교체 후 complete를 반환하는 재현, 후보의 사전/복사 중/파일 사이 부모 교체 거절 및 정상/잘못된 identity 총 5 tests 통과. copy_file 전체 함수 FNV e2f2bd1e, 후보 copy_batch 전체 520c6a1e 일치. 소형 dense copy fixture 사용(전체 checkout 및 Qt host 실행 아님). 기존 test_files*.py discovery. 신규 단일 engine regression 포함. 실제 host dispatch는 diff 확인, CI 대기.

## `FILES-COPY-REUSABLE-BUFFER` — 사용자 공간 파일 복사의 재사용 버퍼

기준 main 8c1df618aee53ad01af8330087ff28e29db6db86. 대용량 파일의 kernel copy가 불가능하거나 희소 extent가 사용자 공간 경로를 사용하는 경우, 기존 _copy_range는 매 1MiB마다 bytes를 할당하고 다음 읽기 중 이전 bytes도 보존한다. 멀티 chunk에만 1MiB bytearray/memoryview를 한 번 할당하고 Linux readv로 재사용한다. 단일 chunk/빈 영역, partial read/write, cancellation, progress, offset, EOF 및 publication 계약은 유지. 커널 fast path, fsync, staging은 변경하지 않음. #1348은 희소 extent의 kernel fast path이며 fallback은 별도.

Linux 실제 임시 파일, 정확한 _copy_range 추출본(FNV-1a f0e6526c/86d32865), 신규 회귀 5개: baseline 1 실패(재사용 buffer 없음), candidate 5/5 통과. 부분 read 17777B, write 12345B, nonzero offset, cancellation, EOF, zero-write, small/empty 경로 확인.
32MiB 실제 파일 payload transfer, 12쌍 교대+warmup, 동일 SHA-256:
- p50 9.870→9.767ms, tracemalloc Python peak 2.002→1.002MiB (약 50% 감소).
- 파일 열기/닫기, fsync, checksum, publication 및 physical device I/O 지연 제외. throughput 유의미 향상 주장 없음. RSS 아님. 새 benchmark는 각 worktree를 별도 프로세스로 실행하므로 환경에 따른 수치 차이 가능.
전체 repo/Qt CI 및 물리 파일시스템 간 전송 미검증. Linux 대상 readv 사용.

```sh
python3 -B -m unittest apps.native.tests.test_files_copy_buffer
python3 -B apps/native/tests/benchmark_files_copy_buffer.py --baseline /path/to/base --candidate /path/to/candidate
```

## `FILES-DEFER-COMPAT-SETUP` — Delay compatibility setup guidance until explicit inspection

Base 691d0c89f7e279f2bb720123eda46a503e0ee50a. Files directory scanning uses suffix metadata only, yet files_compat imports the setup module unconditionally. That module imports inventory, prefixes and engines, although setup_report and route_preparation are only called on explicit inspection. Move the import into inspect_compat after initial identity/path validation but before routes and the final identity check. Core registry, strict object validation, route planning, dispatch and approval remain untouched. No deferred data, changed classification, process execution or UI quality. First explicit inspection pays the import cost, which is measured separately rather than hidden.

Local CPython 3.13.5: exact inspect_compat function slices FNV-1a bd10128f → 597ff051. 3/3 isolated regression cases with actual temporary file/lstat/path identities and controlled dependency stand-ins: deferred import, stale identity rejects before import, file modified during first import rejects after routes. These are not full production imports or a runtime speed claim. New production subprocess tests verify actual scan module graph, real route and setup result and the import-time identity race. Existing compatibility tests retained.

Targeted CI compares base vs proposed merge: 101 alternating fresh interpreter pairs for import, import+real 100-file scan, first explicit inspection and combined duration; exact actual snapshots and inspection results compared every sample. 100 alternating verified Files user-ready Qt launches per fresh/primed cohort via existing harness. No OS cache flush, physical display or startup claim until artifact results arrive. The new workflow triggers only its benchmark/workflow paths, not general product changes. Draft pending actual CI.

## `FILES-FOLDER-FINAL-BOUNDARY` — 폴더 복사 최종 취소 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 최종 staged manifest 및 path 검증 뒤 마지막 check_cancel이 실행되어 그 사이 source/destination path가 교체되면 이전 검증에 의존하여 rename할 수 있었다. 마지막 협력적 취소 확인을 최종 path identity 검사 앞으로 이동. 추가 filesystem syscall 없이 source, destination, staging parent, staging root를 재확인 후 기존 RENAME_NOREPLACE. post-publication manifest/receipt 및 cancellation semantics 유지. 전체 tree에 대한 원자적 CAS나 동시 비협조적 rename 방지는 보장하지 않는다.

CPython 3.13.5 Linux: 실제 mkdir/renameat2/link/fsync, 전체 copy_folder 함수 FNV 원본 86307042/후보 390965c6. 최종 cancellation callback에 source 교체를 주입하면 원본 success+게시, 후보 ValueError+미게시; destination 교체 원본 ValueError이지만 retired 대상에 게시, 후보 양쪽 미게시. 정상 및 취소 포함 4/4 비교 테스트 통과. copy_file 전체 함수와 소형 dense copy fixture 사용. Qt 및 전체 CI 미검증. 기존 test_files*.py discovery.

## `FILES-LAZY-SPLIT-PANE` — Files: instantiate the unused split pane only on request

Base 691d0c89f7e279f2bb720123eda46a503e0ee50a. Initial Files root currently eagerly constructs the hidden FilesSplitPane with its field, buttons, sort/search and list, even when splitOpen=false. A synchronous Loader starts inactive; first split request latches its lifetime, and subsequent close/resize reuses the same pane and retains split query, navigation, selection/IME state and transfer connections. Guard composition before first pane exists, preserve layout and accessibility visibility, and restore left focus on close if the right pane held focus before visibility changed. No product data or security changes. First split now pays construction, so measure it rather than counting shifted cost as removed.

Local structural source audit: exact FNV-1a 85340465 → abeded98; ten composition references switched to guarded property, original pane definition remains in synchronous Component and latch never resets. No local Qt runtime, no local Qt pass or performance claim. Targeted actual Qt regression tests verify startup absence, one-time instantiation, same-object close/reopen and resize; existing keyboard/IME/transfer state tests explicitly run. Opt-in CI measures 100 alternating user-ready startup pairs and 100 actual split click→data/visible frame/reopen pairs for fresh and primed profiles. No OS cache drop or physical display. Draft pending all measurements and regressions; reject if initial savings do not justify first-use cost or any visual/functional regressions occur.

## `FILES-MIXED-INITIALS-LAZY` — Mixed Korean initial search: bounded lazy projection

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. Existing initial index projects every file name even when an ordinary term excludes almost all rows. Evaluate literal AND terms first, then project only required names into a tab-local lazy dict. First pure-initial search retains the original eager index; widening from mixed to pure fills only missing entries and converts to an ordinary dict. Snapshot replacement invalidates the same caches; equal rows may reuse projections but retain new approval identities. No persistent cache or changed matching, order, limits, hidden/filter or file-operation validation.

#### Evidence
CPython 3.13.5, exact remote slices copied into isolated modules: common FNV-1a d0ea28e9, search 54d97ec8 -> a3c12ce1, BrowserTab e707e659 -> c7f04a0a. No Qt or filesystem scanning in timings. Initial candidate: 59,616 differential sequential search/filter/order cases matched baseline/direct results; after adding promotion, final candidate 9,696 additional comparisons and 3/3 new regressions passed. 5,000 rows (50 rare matches): first projection 5,000 -> 50; subsequent narrowing adds 0. Fresh tab per sequence, 5 warmups, 101 AB/BA warm samples, perf_counter_ns. Final timings (ms per sequence):
| workload | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| selective mixed | 17.2434/23.5582/25.9333 | 2.5676/3.9278/6.3219 |
| missing mixed | 17.1248/20.1053/21.1201 | 2.5188/3.1691/3.9199 |
| pure | 17.1495/20.5767/24.6892 | 17.0322/19.9226/20.8052 |
| broad mixed | 17.6011/23.1259/25.7497 | 9.0699/12.6377/21.6876 |
| mixed then pure then mixed | 21.0366/28.9475/47.1055 | 21.5621/25.3094/29.6967 |
| literal then mixed | 18.0394/25.4508/35.3880 | 3.3803/4.3000/6.7517 |

Mixed then pure p50 ~2.5% slower; unpromoted candidate was ~8% slower and rejected. Selective mixed p50 6.72x. Exact output checks included each sample; no end-to-end app/OS cold-cache latency claim. Full checkout unavailable locally, full CI pending. Reproduction script uses two complete checkout subprocesses to avoid dependency drift; the local measurement used same-process isolated source slices, so timings are not interchangeable.

## `FILES-NATURAL-KEY-REGEX` — File natural sort regex reuse

Base cd6e95371edb592c25500a3e45a91b89a428ec21. The scan sorts up to 5,000 rows, and _name_key also serves unordered snapshot sorting. Bind the fixed ASCII digit regex at module initialization instead of repeatedly dispatching re.split and its pattern cache. Exact tuple shape, leading-zero tie-break, Unicode NFC/casefold, arbitrarily long numeric runs, original name and directory ordering unchanged. No persistent name cache.

#### Local evidence
CPython 3.13.5 Linux; actual production _key through _scan_once extracted, FNV-1a 2c90432e -> fc31f6af; unchanged helper bodies/constants in isolated fixture. 30,006 exact key comparisons, real directory snapshots equal, corrected scan consistency test 5/5. 101 alternating warm pairs with 4 warmups, actual perf_counter_ns, 5,000 names or entries (ms):
| fixture | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| plain | 8.1465/10.6464/54.2585 | 6.7048/9.3779/11.1455 |
| numeric | 13.4263/55.7884/62.1105 | 11.6739/53.4242/58.0554 |
| mixed | 10.5567/11.4122/11.4870 | 9.0490/10.1608/58.8511 |
| actual mixed directory | 42.7055/66.9241/96.9662 | 41.5473/51.0310/59.7967 |

Mixed sort p99 worsened; GC/environment tails are substantial. Separate 201-sample three-way cyclic experiment on mixed names: baseline 10.272/11.977/15.247 ms, compile-only 8.627/9.599/10.726 ms, compile+no-digit branch 8.484/12.293/59.466 ms. Gen2 collections 0/0/8 respectively. Rejected no-digit branch to avoid repeatable GC tail issue. Compile-only full directory median decrease ~2.7%, not a large or guaranteed UI improvement. No cold cache, physical rendering or user-ready timing. Added reproducible benchmark and independent reference regression; full repository CI pending.

## `FILES-PROPERTIES-ELAPSED` — 파일 속성 조회의 elapsed publication 경계

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 폴더 속성 집계는 CLOCK_MONOTONIC을 사용해 suspend를 제외하고, 마지막 directory identity re-pin/fstat 이후에는 시간 제한을 재확인하지 않았다. BOOTTIME 기반으로 변경하고 final identity 검증 이후 deadline을 재확인한다. 만료되어도 교체된 root는 반드시 거절하며 일반 파일 속성, 취소, partial 정책, no-follow 및 FD lifetime 유지. 실제 kernel I/O 중단이나 atomic snapshot 보장은 아니다.

Linux CPython 3.13.5: 원본/후보 전체 독립 모듈 FNV-1a UTF-16 4f0584b1/6d12631a. 실제 임시 폴더·파일과 모의 clock으로 신규 4 tests: 기준 2 실패(절전 모의, final re-pin), 후보 4/4 통과. root replacement rejection 및 정상 결과/FD 수 유지. 실제 절전/Qt/전체 CI 미검증. 기존 monotonic fixture를 새 clock seam으로 이동(기존 테스트 삭제 없음). CI existing test_files*.py discovery.
```sh
python3 -B -m unittest apps.native.tests.test_files_properties apps.native.tests.test_files_properties_elapsed
```

추가 로컬 회귀: 기존 test_files_properties.py의 clock 관련 5 및 exact nested limit, unreadable, cancellation, FD cleanup 4 tests를 추출하여 새 clock seam으로 실행. 9/9 통과. 신규 4와 합계 13 tests; 전체 원본 suite/CI는 미실행.

## `FILES-REGISTRY-IMPORT-BOUNDARY` — File scanning: remove unrelated application-registry imports

Baseline: `4068742b6841770d66a9997b00be68399993202e`.

#### Dependency boundary

`apps.native.files` imports `files_compat` for metadata-only compatibility hints. That module imported `apps.compat.catalog` solely for the duplicate-JSON-key hook used by explicit file execution approval. Catalog initializes registered application handling, Wine recipes, application history and launch profiles, none of which are required for file metadata classification or file execution approval. The validator itself depends only on `CompatError`, which already lives in the core module.

Move the exact existing validator body into `apps.compat.core`; retain `catalog.strict_object` as a direct alias and import from core in `files_compat`. No deferred catalog import, no new installed file, no duplicate implementation, no change to error text, exception type or approval semantics.

Static inspection of the baseline import chain identifies four unnecessary modules on the normal directory-scanning import path: catalog, recipes, experience, launch_profile (approximately 1,160 source lines altogether). The shared core/setup/prefix/inventory dependencies remain unchanged. A fresh interpreter regression tests that all four are absent on normal scanner import and verifies the alias, nested duplicate detection, Unicode keys and escaped-key collisions. Local CPython validation exercised the unchanged validator body with these five payload patterns. Full graph regression and import timing require the complete repository; direct clone is blocked in the current local environment.

#### Reproduction

`python apps/native/tests/benchmark_files_import_graph.py /path/to/baseline /path/to/candidate`

101 alternating fresh interpreter pairs after three warmup pairs, actual import latency and module graphs; raw timings and nearest-rank p50/p95/p99. This is process-local import work with OS caches available, not Qt readiness or cold storage. No measured speedup claimed until the complete-tree benchmark has run.

## `FILES-SCAN-PARENT-POLICY` — Directory scan: share the parent path policy

Baseline: `4068742b6841770d66a9997b00be68399993202e`. Follow-up to #1454 and #684, not a replacement for their shared suffix and regex policies.

The native file browser's bounded `scan_directory` is used for opening, refreshing and switching folders. Its scan loop formerly ran the complete-path safety regex for each potential open/compatibility candidate and found the final component again for suffix classification. With a resolved absolute directory and a single component from fd-based `scandir`, validate the directory once and then validate each component with the exact same shared `UNSAFE_PATH` pattern. The separator is not unsafe. Keep the full string length cap for compatibility, retain original Unicode suffix semantics, and leave standalone helper calls and execution approval checks unchanged. No caching across directories or scans, no extra I/O, no change to scan limit, metadata, identity tokens, ordering, retry or publication.

#### Measurement (local CPython 3.13.5)

101 alternating pairs after three warmup pairs, each scanning a real temporary directory of 5,000 entries (regular files, dirs, broken links and FIFOs). Entire extracted scan/sort code matched remote FNV-1a baseline `daffed5d`, candidate `2c90432e`; actual OS calls, reconstructed dependency functions and fixture-relevant suffix membership. All full snapshots matched their baseline, not just row counts. Warm filesystem/cache only; no claim about cold storage, Qt or whole-app startup. Percentiles in ms, nearest rank.

| Fixture | p50 old/new | p95 old/new | p99 old/new |
| --- | ---: | ---: | ---: |
| Deep Unicode project path | 137.982 / 100.559 | 157.545 / 119.599 | 191.010 / 163.038 |
| Short parent | 51.811 / 51.127 | 91.560 / 95.231 | 94.292 / 106.460 |
| Unsafe parent | 49.453 / 48.071 | 86.093 / 86.866 | 102.988 / 96.919 |

Deep fixture: nine nested components of about 129 characters; the measured reduction is 27.1% at p50. Short-parent tails are mixed and show no reliable speedup; do not generalize the deep-path result.

21,450 additional component-policy comparisons across root, long, Unicode, control/Bidi, dot and near-4096-character paths and five mode types, all equal to the old extracted helper. Added regression tests compare the actual independently imported open/compat/preview policies and verify a single parent check for real directories, including unsafe parent and name. Full repository Python and Qt tests pending CI; direct repository clone and Qt unavailable locally.

## `FILES-SHARED-SCAN-HINTS` — 파일 스캔의 공유 metadata hint 판정

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 일반 파일에서 preview/open/compat 각각 suffix를 계산하고 open/compat는 같은 경로 안전 검사 반복. 한 번 suffix, non-file 빠른 종료, 열기/호환 후보가 있는 경우에만 공통 안전 경로 검사 1회. preview의 기존 정책(unsafe name이라도 preview metadata 가능) 및 4096 compat path 제한 보존. 공개 검증 API는 별도 호출과 자체 suffix/path/mode 검사 유지; hint를 실행 승인으로 사용하지 않는다. 각 suffix 정책 helper 공유, 새 배포 모듈 없음. scan consistency fixture의 injection seam은 새 _scan_hints로 이동(기존 케이스 삭제 없음).

Linux CPython 3.13.5에서 실제 함수 추출본 + 실제 suffix 집합, 1170개 name/mode/path 조합 동일, RED 1 failure(3 suffix calls), GREEN 2/2(1 suffix call). 원본/후보 함수 FNV-1a UTF-16: preview cc57d5c0/5b67c54a, open 6e6582d0/c1ca1672, compat e43fdd8b/50918093, scan helper e6221491.
5000행 60쌍 교대 A/B, p50/p95 ms: asset 9.100/10.578→4.197/4.379, mixed 9.389/12.388→4.514/5.652. 함수 분류 단계의 합성 데이터 측정이며 stat/전체 scan/Qt 지연의 개선율은 아님. 재현 benchmark는 새 공개 validators를 baseline으로 사용해 독립 판정을 비교(원본 추출 benchmark의 baseline과 소량 wrapper 차이 가능). 전체 CI 미검증. 기존 test_files*.py discovery.
```sh
python3 -B -m unittest apps.native.tests.test_files_scan_hints apps.native.tests.test_files_scan_consistency
python3 -B -m apps.native.tests.benchmark_files_scan_hints
```

추가 실제 디렉터리 관측: _scan_once 전체 함수 원본/후보 FNV f68b636b/f9ad94b6, 실제 scan_directory, open_directory, identity/name key 함수 추출본. 5000항목(regular, dir, symlink, FIFO), 전체 snapshot 결과 동등. 최초 21쌍 p50/p95 ms: assets 53.358/74.183→51.747/88.451, mixed 47.484/54.104→42.872/80.769. GC를 매 측정 전 실행하고 결과 해제를 타이밍 밖에서 수행한 별도 41쌍: assets 43.697/67.107→39.187/78.335, mixed 41.432/44.164→36.719/38.687. p95 개선을 일반화하지 않는다(assets tail 악화, mixed 결과 변동). warm synthetic filesystem이며 실기/Qt 측정 아님. 기존 scan consistency 5 tests 모두 로컬 통과, 실제 디렉터리 판정 및 identity 신규 fixture 추가. 전체 CI 대기. 재현 benchmark의 --baseline old files.py는 현재 공개 validator를 참조하므로 추출 기준과 wrapper 차이가 있을 수 있다.
```sh
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/files.py >/tmp/mm-files-base.py
python3 -B -m apps.native.tests.benchmark_files_scan_hints --baseline /tmp/mm-files-base.py
```

#### Wave 5B 통합 검증 (2026-12-09)
단어·문구 검색과 BrowserTab의 안전한 증분 필터링을 함께 통합했다. Qt 6.12.1 환경의 test_files*.py 486개가 건너뜀 없이 통과했다. 실제 독립 후보 판정·파일 identity·스캔 중 교체 회귀 검사를 포함한다. 현재 공개 판정 함수를 baseline으로 한 5,000행 분류 benchmark p50/p95 ms는 assets 14.266/19.909→5.094/8.087, mixed 15.786/20.228→6.215/9.529였다. 분류 단계만의 관측이며 전체 파일시스템·Qt 프레임 성능으로 일반화하지 않는다.

Qt 의존 Files 검사 프로세스가 정상 종료한 뒤 `gc: 57 uncollectable objects at shutdown` ResourceWarning 1건도 관측했다. 486개 테스트의 실패/건너뜀은 없었으며, QML 경고와 구분한다.

## `FILES-TRASH-SELECTION-CAP` — 휴지통 일괄 선택 상한에서 조기 종료

기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 FilesHost는 selectAllTrashFiles에서 모든 visible row의 정책을 검사하고 dict를 만든 뒤 100개 제한을 적용했다. shared candidate iterator, 현재 selection.allowed의 file domain, 101번째 고유 후보에서 실패 확정 및 기존 선택 유지. 정확히 100 이하 및 비지원 파일, 중복 row, 승인 시 재검증은 기존 계약 보존. 전체 선택의 일부만 선택하지 않는다.

로컬 CPython 3.13.5 추출 함수/CopySelection.select_all_files 동등 구현 4/4 테스트, 250 deterministic randomized mixed cases. 5000개 all eligible에서 policy 5000→101회. Path.is_relative_to 기반 호스트 정책 모사, 31쌍 AB/BA p50/p95 ms: all 293.814/358.576→6.398/7.858, sparse(49 eligible) 4.617/8.157→4.988/8.439. sparse는 전체 순회 및 file-domain set 비용이 남는다. 실제 Qt/UI 지연이 아닌 합성 분류 경로. CI test_files*.py discovery, 실제 전체 repo/Qt 미검증.

재현: python3 -B -m unittest apps.native.tests.test_files_trash_selection_cost; python3 -B -m apps.native.tests.benchmark_files_trash_selection

## `FILES-WORD-SEARCH` — Files: 단어 조합 검색

기준 main: `a71d92b0f9588771014f91f1316386182dcb86b1`. 폴더의 현재 스냅샷에서 이름을 찾는 작업에 한정한다. 전체 OS 검색 또는 본문 인덱싱의 대체가 아니다.

#### 비교와 선택

| 환경 | 확인한 실제 기능(공식 문서) | 적용/한계 |
|---|---|---|
| [Windows](https://support.microsoft.com/en-us/windows/experience/performance-optimization/search-indexing-in-windows) | 파일 이름·속성·본문 인덱스, Classic/Enhanced | 즉각적인 이름 필터를 우선. 전역 인덱싱은 별도 작업 |
| [macOS](https://support.apple.com/en-lb/guide/mac-help/-mh15155/mac) | Finder 조건 조합·키워드 | 조건 조합을 별도 대화상자 없이 입력 |
| [iPadOS](https://support.apple.com/en-ie/guide/ipad/ipadb3b759ed/ipados) | 이름·유형·위치/태그 범위 | 현재 폴더라는 범위 유지, 기존 터치 입력 재사용 |
| [Android](https://support.google.com/files/answer/9765316?hl=en) | 이름·유형·날짜 및 지원 기기의 Smart Search | 별도 AI/본문 스캔 없이 이름 단서 결합 |
| [One UI](https://community.samsung.com/my/conversations/tips-howto/how-to-find-and-manage-files-on-your-samsung-galaxy-device/r1_38158980) | My Files 이름 검색 및 유형 분류 | 기존 3D/이미지/문서 필터와 함께 동작 |
| [GNOME](https://help.gnome.org/gnome-help/files-search.html) | 여러 이름 단어와 필터 | 단어 순서와 구분자에 독립적인 일치 |
| [KDE](https://docs.kde.org/stable_kf6/en/dolphin/dolphin/quick-tips.html) | 현재 보기 필터·이름/본문 검색 | 가벼운 현재 보기 필터를 유지 |
| [COSMIC](https://system76.com/cosmic/apps) | type-to-search, 경로 자동완성 | 입력마다 동기 갱신하되 스냅샷 인덱스 재사용 |

문서상 비교이며 동일 하드웨어에서 경쟁 제품을 구동하거나 속도를 비교한 것이 아니다. 다른 영역의 열려 있는 PR과 겹치지 않게 파일 이름 필터를 선정했다.

#### 계약

- 공백으로 분리된 모든 단어가 NFC/casefold 파일 이름에 포함되어야 한다. 순서·중복 무관. 한 글자 검색 및 기존 정렬, 숨김, 유형은 그대로 유지. 공백만 입력하면 이름 필터를 해제한다.
- 전체 검색어를 큰따옴표로 묶으면 내부 문구를 연속 문자열로 찾는다. 예: `"scene café"`. 닫히지 않은 따옴표는 문자 자체로 처리한다. 복합 구문/부분 인용/이스케이프 언어는 제공하지 않는다. 실제 따옴표가 포함된 이름은 외부 따옴표로 다시 묶어 검색할 수 있다.
- 예: `한글 CAFÉ` → `Café_한글_scene.blend`, `scene Café 한글.fbx`. 기존 검색은 두 단어가 연속되고 순서가 맞아야 했다.
- 양쪽 패널이 동일 BrowserTab을 사용하며 접근성 설명을 제공한다. UI의 기존 IME, 탭, 정렬, 선택·작업 승인 갱신을 유지한다.
- 캐시 재사용은 모든 이전 단어가 새 단어 하나에 포함됨이 증명될 때만 허용. 문구→단어 전환, 삭제, 조합 변화, 필터/정렬/스냅샷 변경은 필요한 경우 전체 후보에서 재평가한다. 디스크 추가 읽기, 영구 인덱스, 새로운 권한 없음.

#### 검증

실제 원격 소스의 검색 관련 부분을 로컬 Python 모듈로 재구성하고 FNV-1a 비교(기준 files d590660b, BrowserTab 8f3f30a0; 후보 00481951, 40a4c57a). 전체 clone은 DNS 실패. CPython 3.13.5에서 신규 5개 테스트 RED 5/5 실패 → GREEN 5/5 통과. 기존 literal 검색 계약 테스트는 명시적 따옴표 검색을 검증하도록 갱신했다. 캐시 사용/미사용 결과 1800회 비교(3 정렬×2 숨김×3 유형×100 전환) 일치.

5000개 합성 파일명(50개당 한 개 혼합 Unicode 프로젝트 파일), 각 101 표본, 5 warmup, 캐시 준비 후 쿼리 시퀀스 총 시간 ms p50/p95:

| 시퀀스 | 기존 | 후보 | 후보 강제 전체 재평가 |
|---|---:|---:|---:|
| 단일 단어 점진 입력(6회) | 0.055/0.072 | 0.066/0.104 | 2.178/2.516 |
| 단어 조합(4회) | 0.356/0.394 | 0.090/0.110 | 1.501/1.616 |

두 번째 시나리오의 기존 결과는 검색 의미가 달라 성능만 직접 비교할 수 없다. 단일 단어의 소폭 지연 증가도 공개한다. 실제 Qt 프레임/입력 지연, 대량 파일의 디스크 I/O, 메모리 및 실기기 경쟁 OS 비교 결과가 아니다.

전체 CI: `python3 -B -m unittest discover -s apps/native/tests -p 'test_files*.py' -v`. 실제 Qt에서 좌/우 패널, IME 조합, 정렬 변경, 탭 전환, 빈 결과/리셋 및 복사·이동 승인 재검증 필요. Draft 상태로 제출한다.

#### 후속 격차

본문/메타데이터 색인, 하위 폴더 검색 범위, 검색 결과별 일치 근거, 저장된 검색 및 중단/오류 복구는 별도 수명·권한 설계 및 실제 사용자 실험이 필요하다. 이 변경으로 전체 경쟁 OS 우위를 달성했다고 주장하지 않는다.

#### Wave 5B 통합 검증 (2026-12-09)
공유 suffix/path 스캔 hint 최적화와 결합했으며, WSL의 실제 Qt 6.12.1 환경에서 test_files*.py 486개가 모두 통과했다. 신규 단어/문구 검색 5개와 기존 hidden/category/order, Unicode 정규화, 스냅샷·승인 무효화 검사를 보존했다. Python 3.9 문법을 확인했다. 실제 Wayland·물리 기기 검증은 수행하지 않았다.

## `FONT-CATALOG-PRINTABILITY` — Font catalogue Unicode validation without Python per-character iteration

Base e60c94c1b8360dc230b7b76b3038a2bd58fc63e9. The existing valid_name accepts only exact str, length 1..256, every character printable. Python str.isprintable on nonempty text is exactly the same predicate; retain the strict type/length guards, use the C-level whole-string operation, no per-character generator. No change to accepted families, NFC/casefold ordering, exact names, deduplication, 4096 family cap, private-family checks, favorites, styles, glyph coverage or rendering. This affects the synchronous catalogue preparation before FontsHost emits its first list. No persistent cache.

Local CPython 3.13.5; exact source slice from MAX_FAMILIES through FontSearchIndex, FNV-1a 0867abf5 -> 0811012d. 1,134,121 exact predicate comparisons (all 1,114,112 code points, 20,000 seeded mixed strings, 9 boundary/type cases). Actual installed Fontconfig family names plus synthetic capacity/long/invalid cases; 5 warmup pairs and 101 AB/BA samples with perf_counter_ns, every catalog output matched baseline. ms per catalog (not font enumeration or GUI):
| names | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| 1818 actual Fontconfig names | 2.3041/2.8512/3.3427 | 1.0345/1.2986/1.6757 |
| 4096 capacity names | 6.1441/7.3338/8.0262 | 2.9121/3.5516/4.0224 |
| 4096 long Korean names | 36.6537/42.1358/42.9944 | 12.3221/14.7499/15.4689 |
| 4601 mixed invalid/duplicates | 7.4185/8.5505/10.1373 | 3.3503/4.0966/4.7294 |

Actual metadata fixture p50 2.23x, capacity 2.11x. Does not measure QFontDatabase enumeration, SQLite, Qt startup, rendering or OS cold cache. New independent oracle regressions and reproduction script included; full CI pending. Separate from QML sample visibility PR #1932.

## `FONT-FAVORITE-COMMIT-IDENTITY` — 글꼴 즐겨찾기 COMMIT 직후 저장소 세대 검증

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. 기존 `Favorites`는 COMMIT 직전에만 storage identity를 검사한다. COMMIT 직후 같은 경로가 다른 파일로 교체되면 성공한 set/constructor가 더 이상 사용자가 승인한 저장소와 일치하지 않는다. 실제 SQLite COMMIT 호출 뒤 파일 rename 및 새로운 정상 SQLite 파일을 생성하는 deterministic fixture로 재현했다. 기존 파일에서 이미 완료된 쓰기를 롤백했다고 주장하지 않는다. 교체 파일에는 쓰지 않고 기존 연결을 영구 퇴역시킨다.

세 가지 COMMIT 경계(기존 schema read, 초기화 read/write, set) 모두 기존 `_check_storage`를 COMMIT 직후 호출. 신규 외부 코드·의존성·스키마 없음. 기존 MIT/GPL 경계 유지. 완전한 same-UID 공격 방지나 syscall atomicity를 주장하지 않으며 관찰 가능한 경합만 검출한다.

#### 검증
Python 3.13.5, SQLite 3.46.1, Linux 실제 파일/DB. 기준 source/test Git blob을 로컬에서 일치 확인(`67c241419e6854e21d253017f6b8ae4fd2bee5dd`, `6bb2cbe88f201c7adb8aeb108f7a4ce2c58f98ac`), 의존 private_path/NotesError만 실제 소스에서 추출. 전체 test_font_catalog.py에 3개 테스트 추가. `python -B -W error::ResourceWarning -m unittest apps.native.tests.test_font_catalog`: 기준 17/19 test methods (3 subcase failures), 후보 19/19, 0 failures (0.286s). 기존 동시 초기화, writer lock, UTF-8 한도, DB/상위 폴더 교체 및 권한 검사 모두 유지. 실제 후보 blob `f8dbf6ff3fbe8ff8b2f5ac6f31c412bbdb656735`, 테스트 blob `40028c843fa4340283a4aa4262a71a61a5b3a2fd`. Qt/전체 저장소 테스트는 미실행. Draft.

## `FONT-FAVORITES-STORAGE-BOUNDARY` — Font favorites storage observation and row allocation

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Favorites는 row count만 제한해 비정상적으로 큰 SQLite TEXT를 Python으로 물질화한 뒤 거절했고, 열린 SQLite 연결의 경로가 교체되어도 이전 DB 읽기를 계속할 수 있었다. SQLite SQLITE_LIMIT_LENGTH 2048 bytes(256 Unicode codepoints×4 + header margin), DataError를 invalid-favorites로 변환. DB 및 부모 inode/type/uid/private mode/link count를 연결/읽기/쓰기 전후 및 commit 직전 검증. 교체가 관측된 연결은 영구 invalid. 기존 schema/migration 없이 동시 읽기/초기화 및 writer rollback 유지. 같은 UID의 비협조적 pathname race에 대한 원자적 보장은 아니다.

Linux CPython 3.13.5 실제 SQLite와 private_path 추출본: Favorites 전체 클래스 FNV 91c49c47/eb086b77. 16MiB invalid TEXT SELECT의 Python tracemalloc peak 16,779,585→1,983 bytes (SQLite native allocation/RSS 측정 아님). 기존 retired DB가 old 값을 계속 반환함 재현, 후보는 경로/부모/권한 교체 및 복귀 후 거절. 로컬 6/6 tests(기준 재현 포함), 최대 4-byte UTF8 이름 256개, 동시 초기화 및 reserved writer read 성공. 기존 test_font_catalog.py에 신규 회귀 5개 포함. 전체 checkout/Qt/CI 미검증.

재현: python3 -B -m unittest apps.native.tests.test_font_catalog

## `MUSIC-FD-OWNERSHIP` — Music inspection descriptor ownership

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. os.open 후 fdopen wrapper 생성이 실패하면 wrapper가 FD 소유권을 갖기 전에 예외가 발생한다. pinned FD만 finally에서 닫던 기존 inspect_track는 별도 read FD를 누출하고, inspect_batch는 오류를 건너뛰므로 반복 실패가 누적된다. os.fdopen(closefd=False) + explicit finally os.close(fd)로 소유권을 한 곳에 유지. 정상 metadata/identity/cache/artwork 및 skip 계약 유지. 외부 코드/의존성 추가 없음.
실제 CPython 3.13.5, Mutagen 1.47.0, Linux /proc/self/fd 및 실제 WAV. GitHub inspect_track 원본/후보 FNV-1a 756c820e/a95f2a3d (trailing whitespace를 제외한 로컬 원본 각 행 hash 일치). 실제 inspect_track 및 inspect_batch 조각, fingerprint/safe_text 재현; 빈 cover의 thumbnail helper만 대역. wrapper construction 실패 직접/32회 batch 누적 RED 2 failures → GREEN 3/3, parser exception/정상 WAV도 FD 폐기 및 metadata 확인. 로컬 최소 모듈, 전체 CI/Qt/cover rendering 미실행.
```sh
python -m unittest discover -s apps/native/tests -p test_music_fd_ownership.py -v
```

## `MUSIC-IMPORT-START` — 음악 가져오기 작업 제출 경계

- 기준: main `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. #1880은 저장된 재생 경로 검증이며 여기서는 worker submission만 변경한다.
- 원인: ThreadPoolExecutor.submit은 thread 시작 이전에 work item을 큐에 넣는다. 실패한 요청의 파일/폴더 검사가 이후 요청에서 수행될 수 있으며 import limit와 완료 등록 순서도 서로 분리되어 있다.
- 두 슬롯의 검증은 그대로 유지하고 공통 _start_import를 사용한다. OSError/RuntimeError 제출 실패에서 미실행 큐 취소, executor 교체 및 재시도 메시지. 성공한 제출에서만 limit/future를 공개하고 queued completion을 먼저 등록한다.
- 성공한 가져오기, committed/readback 분리, 캐시 정책 및 기존 수량 제한 유지. 신규 의존성/외부 코드 없음.
- Python 3.13 실제 executor + Thread.start 실패 주입, QUrl/저장소/검사 함수/신호 대역. 원본 methods FNV-1a a449eb48 (2379 chars), 변경 efaa6727 (2817 chars) GitHub source와 대조. RED 2 errors/1 failure/1 pass; GREEN 4/4 pass.
- 기존 test_music_host_refresh.py에 실제 host methods/QUrl 및 executor로 회귀 4개 추가. 기존 native-apps.yml test_music*.py에 포함. PySide6 미설치로 해당 통합 테스트와 전체 CI는 로컬 미실행. Draft 유지.

## `MUSIC-INSPECTION-CACHE` — 음악 반복 가져오기: 검증된 메타데이터 관측 재사용

기준 8c1df618aee53ad01af8330087ff28e29db6db86. 동일 파일의 Mutagen 태그 및 Pillow 내장 이미지 추출을 반복하지 않도록 창별 단일 worker가 보관하는 LRU (256 entries / 20MiB accounting budget). key = file fingerprint(dev, inode, size, mtime, ctime) + filename (fallback title); stable original path와 임시 procfd path는 캐시 결과에 저장하지 않는다. 동일 fingerprint/name은 기존 파일 변경 감지 계약과 동일한 가정이며 content hash는 아님. cache hit도 lstat, pinned O_PATH, readable fd open, fstat/path 재검증 수행; DB commit 전후 전체 observation 재검증 그대로. 실패한 parsing/thumbnail 미보관, 반환 map 별개, 성공 제거/실패한 import/close에서 cache clear. 추가 메모리 상한은 accounting estimate이며 RSS 아님. 실제 장기 I/O 오류가 동일 fingerprint에서 일어나는 경우 내용 재해석 없이 readable FD 검사까지만 한다는 tradeoff.

실제 Linux CPython 3.13.5 / Mutagen 1.47 / Pillow 12.3.0, 64개 tagged WAV + 768×768 noise PNG art each, 5 alternating samples after warmup. Exact source block FNV baseline 394c06cc / candidate b31ab5ed. Final version:
- cold median 1005.127 → 1006.173 ms; warm 933.871 → 1.548 ms.
- cold raw before [1014.053458,966.333609,1005.885084,999.956122,1005.126562], after [1066.762346,1000.751591,1006.173283,1004.616863,1022.540336].
- warm raw before [958.724512,933.870698,913.080652,908.255734,1068.778466], after [1.514993,1.548262,1.530586,1.575173,1.832801].
- all row/metadata/JPEG bytes equal, parser denied on hit, procfd alias path, changed tags, bounded eviction checked. Local isolated source block only; new actual test module and benchmark provided; Qt/DB entire import and full CI pending. Not a 600x overall app claim. Previous SQL-only experiments rejected due mixed/changed regression; no SQL behavior altered.

#### Wave 4B 통합 검증 (2026-12-09)

HEAD의 ctime 포함 fingerprint, O_PATH/readable fd 검증, 폴더 이름 필터, commit 전후 observation 재검증 및 FutureDelivery를 유지했다. #1326의 라이브러리·재생 목록 SAVEPOINT 읽기와 #1349의 SQLite 내부 64KiB artwork 제한/독립 I/O 실패 처리를 결합했다. ValueError를 포함한 가져오기 실패·제거·종료에서 캐시를 비운다. WSL CPython 3.12.3/Pillow 12.3.0/Qt 6.12.1에서 음악 회귀 29개 통과. 제공 benchmark의 캐시 미사용/사용 비교: cold median 556.180/576.751ms, warm 591.153/1.291ms. 실제 row/JPEG 값 동일. warm 수치는 캐시가 없는 실행과의 함수 비교이며 전체 앱이나 기존 HEAD 대비 성능 배수가 아니다.

## `MUSIC-PLAYBACK-PATH-BOUNDARY` — 음악 재생 경로 검증 일원화

#### 근본 원인

`inspect_track` 및 `MusicLibrary.add`는 절대 경로와 허용 확장자를 확인하지만 `MusicLibrary.source`는 저장된 경로의 fingerprint만 검사합니다. 손상된 DB 레코드의 상대 경로 및 지원하지 않는 확장자가 현재 파일과 일치하면 재생 승인이 반환됩니다. 저장 DB를 신뢰 경계로 간주하지 않고 실제 재생 직전에 가져오기와 동일한 경로 계약을 검사합니다.

#### 변경

- 세 호출 지점에 공통 `_track_path`를 적용합니다. 기존 정규 파일/크기/fingerprint/저장소 생명주기 검사는 그대로 유지합니다.
- DB 스키마, 유효한 음악 파일, 대소문자 확장자, 과거 4필드 fingerprint 및 선택적 artwork의 동작은 유지합니다. 새 의존성 또는 외부 코드 없음.

#### 검증

기준 main cd6e95371edb592c25500a3e45a91b89a428ec21, music_core.py blob c730cb557527aca2ad8920207683671084938ec4. 전체 clone/raw DNS 실패로 원본의 `source`, `_validate_observation`/`fingerprint`, SQL projection을 그대로 추출해 FNV-1a (UTF-16) `3629e900`, `ff26ecec`, `eceea61d` 확인. 실제 Python 3.13.5 SQLite 및 임시 정규 파일/심볼릭 링크를 사용하는 격리 테스트 8개(저장소 check만 mock): 기준 6 PASS/2 FAIL(상대경로, 미지원 확장자), 수정 8 PASS/0 FAIL. 기존 정규 절대 경로, legacy fingerprint, 변경 파일, symlink, 없는 ID, oversized artwork 및 import 검증을 포함합니다. 기존 `test_music_metadata_bounds.py`에 실제 MusicLibrary 통합 회귀를 추가했습니다. 해당 전체 파일, Qt, 실제 재생, 전체 CI는 이 환경에서 미실행입니다. Draft.

## `MUSIC-SORT-NEEDED-KEYS` — Music library: normalize only meaningful tie-breakers

Base 691d0c89f7e279f2bb720123eda46a503e0ee50a. MusicLibrary.rows validates every bounded SQLite row before sorting. Existing sort normalizes artist/album/title/path for every row. Direct tuple and in-place sort remove temporary generator/list; sample 32 rows only for libraries >=128. For long Unicode paths, stable sort by three metadata keys first and normalize path only within equal-key groups. Reuse exact artist/album keys within this one bounded read; ordinary repeated Unicode metadata may use the same ephemeral cache. No data, order, validation, schema, artwork or filesystem identity change; no private metadata retained beyond call. Stable tie order matches original even for canonically equivalent paths.

Local CPython 3.13.5 actual temporary SQLite files, shipped SCHEMA/_TRACK_METADATA/rows and unchanged search_key/storage-check bodies (constructor isolated); FNV-1a 814b4d26 → 323178d9. 180 seeded dataset comparisons at boundary sizes and canonical ties, external metadata update, corrupt row rejection (182 checks); instrumentation on 1,000 unique titles in long paths: 4,000→1,070 normalization calls, path 1,000→0. Final adaptive candidate 101 AB/BA pairs, 4 warmups, actual SQLite rows() including query/materialization/storage checks; ms:
| Fixture | baseline p50/p95/p99 | candidate |
|---|---|---|
| 1000 repeated ASCII | 7.378/10.601/12.566 | 6.775/9.881/15.904 |
| 1000 unique ASCII | 9.963/19.012/20.046 | 9.421/16.024/19.628 |
| 1000 unique Unicode | 20.766/37.411/44.094 | 20.421/35.997/44.960 |
| 1000 long paths | 28.015/33.706/39.843 | 13.286/16.946/20.845 |
| 1000 tied metadata | 8.046/10.775/12.707 | 6.260/8.959/9.707 |
| 1000 repeated Unicode | 20.616/28.329/33.010 | 10.714/15.258/18.727 |
| 32 ASCII | .138/.302/.544 | .125/.382/.612 |
| 32 long paths | .561/2.004/2.627 | .596/2.108/3.103 |

Long paths median 2.11x, repeated Unicode 1.92x. Small long-path fixture and some tails regress; actual absolute effects are sub-ms on small data, but cannot claim universal win. Ungated cache/group alternatives were slower on unique metadata; rejected. No OS cold cache, UI or startup claim. Reproducible complete MusicLibrary benchmark, 3 production regression methods added, full Qt/multimedia CI pending.

## `MUSIC-STORAGE-GENERATION` — Music library storage generation

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 MusicLibrary는 최초 private_path 이후 저장소 경로/권한 변경을 확인하지 않는다. Calendar/Tasks의 공통 PrivateStorageIdentity를 재사용해 transaction/commit 경계 및 rows, playlists, combined snapshot, source(artwork 포함) 앞뒤를 검증한다. 기존 read-only savepoint는 caller transaction 내부에서도 동일하게 동작. 관찰된 retirement는 영구 실패하며, commit 전에 확인하면 rollback한다. 원본 오디오의 fingerprint, SQLite schema/playlist conflict/metadata bounds 유지. 이미 재생 중인 곡의 취소나 same-UID sandbox, 관찰 사이의 모든 race 방어를 주장하지 않는다.
실제 CPython 3.13.5/SQLite 3.46.1, production MusicLibrary 전체 클래스 조각 FNV-1a abd41e43→70fea9a7 일치 확인. 실제 PrivateStorageIdentity, SQL metadata helpers, fingerprint 및 파일시스템 fixture 사용. 원본 RED 7 failures → GREEN 5/5. 네 read path/다섯 write path, 파일·부모 교체, 권한 복구, rollback, nested savepoint 및 정상 다중 연결. 실제 audio decode는 이번 테스트의 범위 밖. 전체 repo/Qt/CI 미실행. #1737의 inspect_track FD 수정과 다른 함수 및 변경 범위.
```sh
python -m unittest discover -s apps/native/tests -p test_music_storage_generation.py -v
```

## `NATIVE-BUNDLE-GUARD-ISOLATION` — Native startup: isolate the installation guard

Baseline `196d1358a44c77271948b70388e69c19c6fa5cb4`. Every native application imported the entire package inventory and desktop-registration module just to acquire the installed-bundle guard. File compatibility supervisor did the same. Move the two guard functions unchanged to a small runtime module, import it from the two actual entrypoints, re-export from native_package for existing installer callers, and require the new module in the installation inventory. Lock flags, descriptor lifetime, directory identity validation, errors and race checks are identical. The packaging registry and desktop entry serializer remain on the installer path.

#### Evidence

Exact remote app_catalog.py, native_package.py and task_launcher.py and native __init__ reconstructed locally and verified by FNV-1a `1a9b3c2d / a5ee6e7d / 7ef3914a / 23b70cdd`. Candidate package/guard `68c66dbb / 8ecd1126`. Seven real CPython 3.13.5 tests on each side passed: shared/exclusive lock, source no-side-effect, replaced inode, missing bundle, symlink rejection, runtime inventory, managed desktop entry. Candidate also checks alias identity and absence of required guard file. Added integration regression for a real fresh __main__ import.

Local source-level import/guard workload (not whole app): 21 alternating fresh interpreter pairs completed, but repeated tool timeouts prevented 101; 18 recorded after three warmups. p50 10.547→7.462 ms (do not use these few samples for p95/p99). Both paths import static catalog; old additionally imports package and desktop registration, new only guard. A separate 101-pair isolated fork-child experiment (launcher stdlib already imported, project modules initially absent, existing OS caches) gave p50/p95/p99 10.218/12.355/12.866 → 5.986/9.626/20.526 ms. Tail worsened in that experiment; do not claim a reliable end-to-end tail gain. The fork runner warned of a multithreaded host, so use the fresh-process benchmark for CI, not fork in production.

Run `python apps/native/tests/benchmark_bundle_guard_import.py BASELINE_ROOT CANDIDATE_ROOT` for complete-entrypoint fresh-interpreter comparison. Full Qt readiness, storage cold start and repository CI remain unverified locally.

## `NATIVE-INITIAL-SNAPSHOT-REUSE` — Native initial snapshot reuse

Base 91080aca64e8e56641834fd1c80b22386376eee2. The actual CLI path calls shell_preferences, constructs AppHost (resolves palette/motion/material/font), then follow_shell -> reload_shell, which previously rebuilt the same theme before engine.load. #1534 introduced the reload projection key only after the first reload. Seed it from the constructor only on CLI launch and only when a complete resolution has stable design/palette resource stamps and system font before/after. Initial battery value is the one actually passed to the resolver; reload still observes live battery, system mode and strict settings, installs file/directory watchers and timers. Defaults are canonicalized on both sides. Failed reads, fallback/partial resolution, changes during build, CLI overrides, explicit local theme changes and later preference changes preserve the existing rebuild/retry semantics. No deferred work or shared cross-process cache.

#### Local evidence

Exact helper module FNV-1a 99d79725, CPython 3.13.5. Three pure helper regressions passed using real temporary files, including changed design/font during resolution, missing resource and incomplete fallback. Real Qt integration regression added (initial build reuse, battery and settings invalidation, explicit local theme change); not executed here. A CPU-only fixture executes the actual baseline accessible_palette + three material_opacity operations per build (extracted production functions, source FNV-1a validated), plus actual snapshot key metadata checks. It models two builds versus one, sets synthetic completion flags, uses synthetic colors and temporary resource files; does not execute Qt, JS, settings I/O or application startup. 101 alternating warm-cache pairs after four warmups, p50/p95/p99 ms:
- ordinary 0.32153 / 0.90402 / 2.00305 -> 0.21178 / 0.35736 / 0.54470
- custom high contrast 3.03632 / 4.16771 / 5.08133 -> 1.55941 / 2.28701 / 4.09193

These measurements show isolated CPU work reduction, not actual startup latency; p95/p99 are noisy. One full initial resolution is removed when the key matches, but no GUI/cold/warm end-to-end speedup is claimed. Draft pending CI and revision-matched Qt benchmark.

## `NATIVE-LOADING-CONTRAST-BOUNDS` — Native loading: bounded contrast work

Base: `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. The production AppHost._snapshot path resolves the accessible palette and material opacity for window, card and controlSurface before QML engine.load. Previous #373/#649 already reuse sRGB conversions; #1529 concerns shell palette search. #1534 touches host.py, not this core.py change.

* For background repair only, the fixed extreme ink and monotone RGB interpolation imply nondecreasing contrast. Binary search finds exactly the original first acceptable integer step (at most 8 checks after the initial color). Text and pressed tone scans remain sequential because arbitrary contrast predicates are not generally monotone.
* For canonical RGB and bounded ordinary ink lists, compute ink luminance once and evaluate the rounded endpoint channels directly; keep the existing sum order and division, no approximations or changed alpha steps. Noncanonical/iterable inputs retain the old path. No persistent cache, dependency or visual/motion change.

#### Evidence

CPython 3.13.5, exact extracted production code verified against remote FNV-1a (palette helpers efeacf78→941613c1, opacity 2396ded5→3e32df6d). 4,000 randomized palette cases (including invalid minimum) and 12,768 opacity cases matched baseline, including grayscale boundaries. New regression in existing test_core.py covers first acceptable step, scalar reference and iterator fallback. Full repository/Qt execution unavailable.

Paired alternating warm CPU samples (101 each; four warmup pairs), one palette + three material calculations per sample, milliseconds:

| Fixture | baseline p50 / p95 / p99 | candidate p50 / p95 / p99 |
|---|---|---|
| Synthetic custom high contrast | 1.49527 / 2.01382 / 2.52409 | 1.12854 / 1.51492 / 1.99570 |
| Synthetic ordinary light | 0.13812 / 0.16397 / 0.27188 | 0.08140 / 0.10367 / 0.11853 |

These are isolated CPU operations, not native app startup or physical presentation. Fresh-process experiment timed out and is not reported. No cold/warm end-to-end claim or 100x claim. Run native core tests and revision-matched tests/benchmark_native_startup.py --baseline ... --candidate ... --runs 100 on a Qt-equipped machine before marking ready. Actual Wayland/GPU/input remains a separate gate.

## `NATIVE-RECORD-CONSENT-DEADLINE` — Native recording: suspend-aware consent deadline

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. native_record.proxy의 105s monotonic deadline은 suspend 시간을 제외하며 while 진입에서만 확인. socket read/select 혹은 이미 수신한 여러 event 처리 동안 만료되어도 이후 상태와 saved를 게시할 수 있었다. CLOCK_BOOTTIME 기반 deadline과 단일 guard를 요청 전, wait/recv 후, 각 buffered event 및 emit 직전에 적용. shell stdin lease/abort도 같은 경계에서 확인한다. 기존 R/S protocol, saved path 검증 및 compositor consent 정책 유지. 실제 suspend를 일으키는 테스트는 아니며 clock mock으로 deadline 경계 재현. 이미 compositor에서 게시된 파일을 삭제하거나 Rust recorder의 시간 정책을 바꾸지 않는다. #1600 Rust publication/#1624 result inode 검사와 독립.

실제 Linux Python socketpair/pipe suite: baseline 3 failures, candidate 8/8 pass (0.008s). 원본 Git blobs 6e93d2e9db9d30297ae9e7f1478a11ad30cb1b20 / 2bd166a72356fd0611fb205a6ff6714f4625156d 일치; candidate ddebbe1c58bd57e08fd0c097c6ea848a080a688f / 81a7ce00e23adc83a04b28783396b37ad0346af1 일치. 실제 Wayland compositor/절전/녹화 end-to-end 미실행. Draft.

후속 검증: 송수신 socket timeout도 min(2s, remaining budget)로 제한. 실제 socketpair 시험 추가, 최종 baseline 4 failures → candidate 9/9 pass (0.014s). 최종 blob c1243ed42c8d8d2561aa4eb0fc92a6b1abceb91a / 9f948b968b64a5a92ce87ae1d51437e3d54460a7. 동시 PR #1622와 범위 중복; 하나만 병합하고 event dispatch 직전 guard 및 socket I/O timeout regression을 함께 보존할 것.

#### wave8-merge 통합 검증

위의 단독 PR 검증 및 병합 권고는 원본 기록이다. 통합본은 이미 HEAD에 있는 #1622의 `request_clock()`/`current()`를 유지하고, #1638의 일반 상태 및 `cancelled` 게시 직전 최종 검사만 보완한다. `CLOCK_BOOTTIME` 105초 기한, 요청/정지/수신 I/O의 `min(2s, remaining)` 제한, select/recv 후 검사, 버퍼의 각 이벤트 검사와 `saved` 직전 검사를 모두 유지한다. 두 PR의 테스트 메서드를 전부 보존하고, 이벤트 길이 검증 도중 만료/중단이 발생하는 회귀 테스트를 추가했다. 이 회귀 테스트는 수정 전 네 하위 조건에서 실패하고 수정 후 통과했다.

#1624는 `companion-shell/recording_result.py`와 `tests/test_recording_result.py`의 별도 결과 파일 읽기 경로에 적용되어 있다. 두 파일은 HEAD와 동일하게 보존했으며, 읽기 전 regular inode 검사 및 교체 거부 테스트도 실행했다.

WSL `Marshmallow`의 실제 Linux socketpair/pipe 검증:

- `python3 -B tests/test_native_record.py`: 14개 통과, 0.015초.
- `python3 -B tests/test_recording_result.py`: 11개 통과, 0.442초.
- AST 비교: HEAD/#1622/#1638의 테스트 메서드 누락 및 본문 변경 없음.

시간 경계는 모의 시계로 검증했다. 실제 절전, Wayland 녹화 end-to-end는 실행하지 않았다.

## `NATIVE-RECORD-EVENT-RETIREMENT` — Native recording event retirement

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. CLOCK_MONOTONIC 기반 105초 한도는 suspend 중 진행되지 않으며, select가 반환된 직후 및 이미 수신한 여러 event 사이에서 deadline/parent abort가 재검증되지 않는다. CLOCK_BOOTTIME 및 동일 deadline을 send/receive/각 event 전에 확인하고 남은 시간으로 I/O timeout을 제한한다. 기존 프로토콜·녹화 요청·stop/cancel·경로 검증 그대로. 이미 compositor가 게시한 파일 자체를 취소하는 변경은 아니다. 실제 녹화 compositor의 clock은 별도 정책이다.

검증: 실제 Linux socketpair/pipe와 mock BOOTTIME을 사용하는 CPython unittest. 기존 production blob 6e93d2e9db9d30297ae9e7f1478a11ad30cb1b20과 기존 테스트 blob 2bd166a72356fd0611fb205a6ff6714f4625156d 로컬 hash 일치. 기존 5개 + 신규 4개 테스트, main에서 4 failure (2 subtest 포함), 개선 9/9 PASS. 후보 blob 332e0fbac0624498b7a714f4bdecef9d71c50150, CI가 직접 실행하는 기존 테스트 파일에 통합한 최종 테스트 blob 5eea48a17ecbeeb5069ef6a3ff9e4df7e3b438cd. 통합 후 동일 9/9 PASS. 실제 suspend/Wayland 녹화는 미실행.

```sh
python -B tests/test_native_record.py -v
```

## `NATIVE-SESSION-DIAGNOSTIC-IDENTITY` — Native session diagnostic identity

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. session_profile.py native login은 MARSHMALLOW_COMPOSITOR=marshmallow를 export한다. session_diagnostics.collect와 StandaloneLogic.diagnosticRows의 기존 allowlist에는 이 값이 누락되어 실제 native session을 unknown으로 표시하고, producer만 수정하면 UI decoder가 report를 거부한다. 양쪽 vocabulary에 명시적으로 marshmallow만 추가한다. ext-toplevel adapter 이름과 compositor identity를 합치지 않는다. unknown fallback, schema, privacy allowlist, 공유 report의 입력기 ID 제외 정책 유지. Python collect 회귀와 JS report regression 추가. 실제 production JS decoder V8 실행으로 기존 native 거부→수정 native 수락, 기존 adapter/unknown handling 및 private-engine 제외 확인. Python/전체 Qt test 미실행. Draft.

## `NATIVE-STARTUP-CONFIGURED-PROFILE` — Saved-profile native startup comparison

A default absent settings file never exercises the normal saved-settings projection, so the previous evidence workflow cannot establish the effect of #1778. Add an isolated synthetic saved custom theme (no user data), check that the real theme and motion resolver succeeded at root creation, keep the real input and post-readiness frame requirements, and reject a missing or mixed fixture. Existing default absent profile remains unchanged. Fresh and primed cohorts are measured separately; no OS cache flush or physical-display claim.

A PR changing tests/native_startup_comparison.json can request an explicit historical pair by full commit SHA. The resolver compares the PR merge checkout against its first parent; unchanged historical manifests do not override subsequent PR comparisons. Manual workflow_dispatch retains its existing defaults and may select a fixture. The only new trigger is the manifest/helper/test paths, not every product change. Read-only workflow, no persisted credentials, unchanged 100-pair matrix and timeout. The manifest pins #1778's merge first parent fc1e289798784de1ff458c098e5d2c5982f6cb7c and merge 1f2aa7bcbb18ba40d9f44a0302ae754793d8e788; GitHub compare confirmed changes limited to host/entrypoint/theme reload and associated tests/docs. No performance result until all four actual Qt reports are obtained.

Local target resolver tests: 4/4 passed in real temporary Git repositories, exact file blobs checked after upload. New harness fixture tests and full Qt run pending. No product change.

## `NATIVE-STARTUP-PROFILE-EVIDENCE` — Native startup paired readiness: fresh and primed private profiles

Base 89803b18d0a8aba6cf74be668e802a0a3b59988d. The existing #1405 harness uses the real Calculator and Files UI and checks root, first frame, data, ready frame, actual input and confirmed input frame. It measured only fresh process/fresh profile and its existing CI runs one sample. Preserve that default. Add a separate primed cohort: an independently created private profile per measured sample, one fully verified prime launch, then a new process in that same profile; retain prime records separately. A failed prime cannot produce a valid measured sample. Both modes use OS page caches as-is; neither claims cold boot, physical GPU/Wayland presentation or warm in-process reopen. Do not compare different matrix machines across modes; A/B within each cell shares a runner, runtime and fixture.

```sh
python3 -B tests/benchmark_native_startup.py --baseline /path/base --candidate /path/new --runs 100 --profile-mode fresh
python3 -B tests/benchmark_native_startup.py --baseline /path/base --candidate /path/new --runs 100 --profile-mode primed
```

The harness keeps raw observations and per-phase p50/p95/p99, and explicit same-phase speedup; p99 stays null below 100 observations. Existing endpoint verification and clean tracked revisions remain required. Record environment and mode. The opt-in paired workflow runs only on harness-related PRs and manual dispatch, with separate Calculator/Files and fresh/primed cells and raw artifacts. No thresholds inferred from noisy hosted CI. It does not cover photo association, native compositor, shell pages, GPU or physical input; those require additional real endpoints and dedicated hardware.

Verification: three new helper regression tests passed locally against extracted candidate functions with actual temporary file creation and isolated-environment dependency fixture; no Qt runtime was available locally. Workflow and full product measurements pending; this PR is instrumentation, not a measured speedup.

## `NATIVE-STARTUP-STAGE-DIAGNOSIS` — Native startup stage diagnosis

Actual [configured-profile benchmark](https://github.com/choru06/Marshmallow/actions/runs/48484464433) located about 95–98% of ready-frame median latency before the root observation; it did not locate the bottleneck *within* that interval. This separate diagnostic harness collects 20 alternating profiled/unprofiled pairs per cell for calculator/files × fresh/primed. Both modes use the existing production entrypoint, isolated absent-settings profile, real frame/data/input verification and bounded process cleanup. This is a diagnosis, not a product speedup benchmark. The saved-settings paired comparison is separate (#1871).

The profile callback records only the fixed named function entry/exit timestamps, on the GUI thread; no settings, args, file contents, Python frames or private user data. It stops at the root observer entry. Ten exclusive outer stage intervals partition the launch-to-root interval: process/harness boot, child setup/imports, native setup, host factory, after host, shell following, pre-engine, engine factory, engine return to root (includes observer wiring and QML load), root observer entry to original timestamp. Nested inclusive timings/counts for AppHost/selected host init, shared JS source, theme snapshot/palette/material policy are not additive. The same-revision uninstrumented control quantifies profiler perturbation. 20 samples per cohort means p99 null; use the existing 100-pair uninstrumented readiness benchmark for performance claims. Separate CI machines cannot be used to infer pure cache effect.

Local CPython 3.13.5 pure tests 4/4 passed on exact script/test blobs 92156d2319daff1766e8c7f7ad4ae6d10df74ad4 and 2df476e196d1334067127f66efe156f8d945fc76. Real Qt diagnostic not run locally (PySide6 unavailable). New read-only workflow triggers only the new diagnostic paths or manual dispatch; no product changes or direct main modification. Actual Qt results pending.

## `NATIVE-STARTUP-THEME-PRIME` — Native startup: reuse the already-built complete theme

Base 91080aca64e8e56641834fd1c80b22386376eee2. The native launcher reads shell preferences, creates AppHost (which resolves fonts, shared JS palette, accessibility/material policies, controls and page motion), then follow_shell registers watchers and immediately reloads. With stable settings the same snapshot is built twice before engine.load. #753/#649/#1736 optimize the cost per build; this change removes the redundant complete build. The shared-JS repair now present in main is retained.

The constructor primes the existing reload key only on the normal launcher path with a successful projected settings read. It canonicalizes absent defaults to exactly the constructor/reload values. The actual battery observation is passed into the first build; source identity and system font are observed before/after. Fallback palette, unavailable/incomplete controls/page motion or unstable/missing resources disable priming. The initial follow_shell still installs watchers, performs a fresh strict settings read, recomputes current battery/font/source identity and applies overrides. Changed inputs rebuild normally; local selectTheme always retires the prime. No persistent cache, no delayed work, no reduced visual quality.

#### Evidence

CPython 3.13.5, exact remote/local theme_reload.py FNV-1a fa56b3cd→0fb3aaa1, four guard tests passed using real temporary resource files (defaults, battery and appearance changes, mutation during build, fallback/missing). Existing shared JS/QML code was not executed locally. Added real Qt regression checking zero second _snapshot calls, changed battery and dark mode rebuild, local selection invalidation.

101 alternating samples after five warmup pairs, isolated CPU replay using actual extracted accessible_palette and material_opacity (main base code) on shipped Strawberry light colors and synthetic custom high-contrast inputs. The callback builds only these pure CPU stages; Qt/JS/font/watcher/settings read are not measured. Key generation uses actual local resource stat. Baseline executes the color callback twice, candidate once.

| Fixture | baseline p50/p95/p99 ms | candidate p50/p95/p99 ms |
|---|---|---|
| Shipped light | 0.880880 / 1.234575 / 1.725123 | 0.493330 / 0.765131 / 0.874339 |
| Custom high contrast | 2.775159 / 3.951193 / 4.507762 | 1.455919 / 2.136504 / 2.719346 |

No end-to-end speedup claim. Actual native readiness, Qt regression and CI pending. #1744 changes a separate CLI parsing hunk in __main__.py; #1736 changes core.py. Review concurrent host/theme changes before integration.

## `PDF-LAYOUT-SEARCH` — PDF 검색: 레이아웃 독립 문구 및 물리 페이지 중복 제거

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [Preview](https://support.apple.com/guide/preview/find-text-in-pdfs-prvw2014/mac), [Acrobat](https://helpx.adobe.com/acrobat/using/searching-pdfs.html), [GNOME Evince](https://teams.pages.gitlab.gnome.org/websites/help.gnome.org/evince/finding.html)는 단어·문구 검색을 제공한다. 이 PR은 문서상 기능을 비교했고 경쟁 제품의 런타임은 측정하지 않았다.

PDFium의 실제 줄 경계는 CRLF다. 기존 NFC/casefold만으로는 화면에서 줄이 바뀐 Blender asset 검색이 누락된다. 검색어와 원문 추출 텍스트의 Unicode 공백을 하나의 공백으로 접어 순서와 단어 경계를 보존한다. 이전 128자 한도는 축약 전 검사, OCR/하이픈 제거/다중 열 읽기 순서 재구성은 지원하지 않는다. 한 페이지 안에서 문단 경계도 공백으로 취급하므로 문단을 가로지르는 일치는 가능하다.

캐시 admission 실패 또는 캐시 없음에서도 같은 물리 페이지를 한 번만 추출하도록 소스→페이지→표시 인덱스로 묶는다. 추가 텍스트 캐시/핸들 보존 없이 결과 순서를 정렬한다. warm 경로, 문서 수명 및 예외 시 캐시 폐기는 유지한다.

#### 검증

원격 main blob b0075e3a3d478d5279e4f443d52a6070065840e9과 로컬 파일 일치. CPython 3.13.5 실제 PDFium, 자체 생성한 3페이지 PDF, 신규 3/3 RED→GREEN. 200개 표시 페이지가 물리 페이지 3개를 반복하고 캐시 예산 0인 극단적 시나리오: 5 warmup+101 A/B 교차 표본, p50/p95 기존 5.603/6.295 ms → 후보 0.859/1.073 ms. 전체 결과 동일. 이것은 일반 문서나 Qt 전체 응답 시간의 속도 향상 보장이 아니다.

전체 clone DNS 실패 및 PySide6 부재. 전체 CI와 GUI는 미검증, Draft로 제출. 재현: python3 -B -m unittest apps.native.tests.test_pdf_layout_search -v.

## `PDF-SEARCH-TEXT-CACHE` — PDF 반복 검색의 PDFium 텍스트 추출 재사용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 이전에는 검색마다 모든 페이지의 PDFium 문서/페이지/텍스트 핸들 생성 및 정규화, 전역 renderer lock 경합. 변경은 PDF 창별 immutable documents tuple identity + source/number 키로 정규화된 순수 문자열만 최대 200개/8MiB accounting budget 보관. cache hit는 PDFium 및 lock을 사용하지 않음. layout 순서·회전·중복 페이지에서 현재 view index 기준 결과, 새로운 문서/검색 지움/종료/실패 시 clear. 대형 문서 budget 초과 페이지는 재추출, 무제한 메모리 금지. 기존 200,000자/page limit 및 query limit 유지. 신규 의존성 없음. 같은 문서 tuple은 원본 bytes가 이미 window/history에 의해 유지되며 live handle은 저장하지 않는다. 8MiB는 추정 캐시 항목 계정 상한이며 전체 프로세스 RSS 상한 아님.

#### 실제 검증 (isolated exact function blocks, local PDFium 5.8.0)
FNV-1a baseline 1050 chars d704d4fa / candidate 3073 chars a03f0635. 200페이지 (120+80), ReportLab 생성 PDF, 페이지당 42줄, 7회 교차 측정 + warmup:
- 최초 검색 median 154.565 → 153.217 ms (거의 동일)
- 재검색 median 147.856 → 0.150 ms (약 986배: 이 합성 fixture의 warm 검색 함수만, UI/전체 앱 아님)
- 30 differential queries including reordered/rotated/duplicate pages; same results, actual PdfDocument calls denied on warm hit, replacement/cap/failure passed.
- raw baseline cold [140.950,143.717,154.565,166.614,161.589,147.585,176.514]; new [153.217,147.920,146.254,165.336,164.138,144.343,178.369] ms.
- raw baseline warm [147.856,155.692,148.652,151.344,143.096,146.219,142.428]; new [0.135,0.303,0.143,0.146,0.150,0.153,0.152] ms.
Qt/PySide6 unavailable, no complete checkout due DNS. Added real PDFium regression tests + separate dependency-free PDF fixture benchmark (`python -m apps.native.tests.benchmark_pdf_search`), not the exact same ReportLab workload. Native-pdf CI integration and UI runtime needed. #1295 render cache and #1332 search navigation touch host; integrate both changes rather than overwrite.

#### Wave 4B 통합 검증 (2026-12-09)

HEAD #1252는 이미 bounded LRU와 warm search의 PDFium lock 회피를 제공한다. 기존 PdfTextCache의 LRU/API 및 회귀를 유지하고, 창의 SearchCache에는 키·문자열·항목 overhead를 포함한 8MiB admission 계정과 scan 중 무축출 정책을 적용했다. 두 정책은 같은 search_pages 경로를 사용하며, 중복 source/page 재사용과 실패/빈 검색 초기화도 공유한다. #1295 PageRenderCache와 #1234 FutureDelivery를 보존했다. searchChanged 재진입으로 새 worker가 시작되면 그 캐시를 수정하지 않도록 회귀를 추가했다. #1332의 현재 페이지 기준 검색 탐색과 #1365의 범위 초안 검증/개수 표시를 함께 검증했다.

WSL CPython 3.12.3/Qt 6.12.1: test_pdf*.py 17개 통과, QML 경고 없음. 실제 PDFium 중복 페이지 회귀는 HEAD search_pages에서 4회 추출로 실패하고 통합본에서 2회로 통과했으며, warm 검색은 PDFium lock에 들어가지 않는 것도 검증했다. 제공 benchmark의 cache=None 대비 SearchCache warm 중앙값 31.500/0.067ms, cold 30.396/31.252ms. 이는 미캐시 대비 재사용 효과이며 이미 캐시가 있는 HEAD 대비 가속 수치가 아니다.


#### Warm duplicate-page membership reuse (2026-12-10)

기준 `4b3b9bbfd13fa006c166804aba5b97acb65d2b2f`, pdf_core.py blob `55383317353d9f830c6a16223d1281d63eb0588e`. #1341의 cold duplicate extraction reuse를 보존하면서 cache-hit 경로의 substring membership만 물리적 페이지(source, number)당 1회로 줄인다. 쿼리 내부 boolean dictionary는 매 검색마다 폐기되며 기존 MAX_PAGES(200) 레이아웃 상한 내에 있다. 원본 cache.get 호출 순서를 그대로 유지하여 PdfTextCache LRU도 변경하지 않는다. miss, partial admission, lock, Unicode normalization, layout index order, document identity와 검색 초기화는 기존 경로를 사용한다.

MIT [Lodash memoize](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/lodash.js) 및 [LICENSE](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/LICENSE)를 비교했다. 일반-purpose 함수 cache 대신 수명·키·값이 제한된 Python dict로 자체 구현하여 stale query와 무제한 cache를 피한다. 외부 코드 복제나 신규 dependency 없음.

##### 검증

Python 3.13.5, 설치된 실제 pypdfium2. 원격 pdf_core.py의 시작부터 _CheckedPdfTarget 직전까지 7213 ASCII bytes(FNV-1a 62f0d333) 일치한 실제 모듈을 추출하여 실행했다. 실제 PDFium PDF fixture의 두 cache 클래스와 4 query: 200회 membership → 3회, 8/8 exact 결과. None/0-byte/partial/full/LRU cache의 무작위 duplicate/rotated layout·query 조합 전후 400회 실제 PDFium 비교 성공. 저장소 회귀 추가. 전체 repository/Qt CI는 제출 시점 미확인.

31회 paired warm synthetic benchmark, 200 layout slots (ms):

| 물리적 페이지 수 × chars | 기준 p50/p95 | 후보 p50/p95 |
|---|---|---|
| 1 × 199900 | 115.223660 / 120.112962 | 0.608797 / 0.698322 |
| 200 × 500 | 0.076435 / 0.098839 | 0.089715 / 0.114382 |
| 200 × 30000 | 17.230907 / 17.765212 | 17.098348 / 17.988098 |

첫 fixture의 약 189배는 긴 반복 문자열과 없는 phrase의 의도적 worst-case membership 검색이며 전체 앱 성능이 아니다. 짧은 고유 페이지는 median 약 0.013ms overhead, 긴 고유 페이지는 거의 동일하다.

## `PHOTO-ASSOCIATION-LAUNCH` — Photo association launch: selected payload only

Base 89803b18d0a8aba6cf74be668e802a0a3b59988d. #1371 added the fast path for one bare app ID; the shared launcher still registers Photos with `photos -- %f`. Local absolute path opens therefore constructed the complete argparse CLI, checked every installed app and loaded core before _run. The new path accepts only the exact registered shape and a slash-prefixed path. No path normalization, image decoding, application options, installation guard or QML changes. Missing/non-regular Photos payloads still fall back to the normal parser and fail closed; explicit flags and other invocation shapes still use argparse.

#### Evidence
CPython 3.13.5; exact extracted _main_locked function FNV-1a 0407e8be→3c9bc69f (UTF-16 code units); local fixture with all 18 catalog IDs and actual regular-file lstat checks using the same App.files/is_available bodies. The core FLAVOURS import is replaced with the identical tuple and _run returns its arguments: this is **CLI preparation only**, not import or Qt startup timing. 1,011 deterministic Unicode, whitespace, absolute path and flag-like filename comparisons matched. 101 paired alternating samples after 5 warmup pairs:
- baseline p50/p95/p99 0.440366 / 0.701341 / 0.895210 ms
- candidate p50/p95/p99 0.020355 / 0.033298 / 0.052250 ms
- selected payload checks 18→1 (all installed), 23→1 underlying lstat calls (pending companion files included).
- p50 about 21.6x on this preparation fixture. No measured end-to-end app opening gain, cold filesystem or Qt readiness result.
Added existing native launch test regressions; full repository CI and actual file association/Qt startup need validation. Draft until verified.

## `PHOTOS-WORK-OWNERSHIP` — 사진 앱 작업 제출과 완료 소유권 — 2026-12-10

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. [PDF의 별도 작업](https://github.com/choru06/Marshmallow/pull/1879)과 같은 ThreadPoolExecutor.submit의 enqueue-before-thread-start 계약이 PhotosHost에도 존재한다. Python 3.13 실제 Thread.start를 RuntimeError로 실패시키고 다음 요청을 허용하자 기존에 거부한 파일 쓰기가 실행되는 것을 재현했다. 신규 패키지/외부 코드 이식 없음. 실패한 one-worker pool을 cancel_futures=True로 폐기하고 새 pool 생성; 자동 재시도하지 않는다.

FutureDelivery.watch를 busy 알림 이전에 등록한다. 실제 delivery는 queued connection이므로 이미 완료된 future도 동기 재진입하지 않는다. callback이 preview/selection/photosChanged를 발행하는 동안 기존 future로 busy를 유지하고 callback 소유권만 소비하여 이중 완료를 막는다. 최종 changed 이전에 busy 해제; 이때 관찰자는 다음 요청을 시작할 수 있다. close는 idempotent하며 후속 제출/완료를 차단한다. 저장 실패 후 dirty/편집 상태 유지, 기존 에러 문구 및 예상 밖 예외 전파 유지. 의도된 내부 계약 변경: 중간 결과 알림에서는 busy=true; commit 완료 알림에서만 새 작업 가능.

검증: Python 3.13.5 실제 ThreadPoolExecutor, Thread.start 실패, tempfile, 실제 _start/_finish source slices (기준 UTF-16 FNV-1a 79736668, 996 chars, 후보 01368c23, 1847 chars), 실제 wait_for_photos 메서드; Qt signals/delivery와 호스트만 대역. 기존 1/4 (2 failures, 1 error) → 후보 4/4. 별도 baseline 실험에서 거부된 파일이 다음 요청 후 존재함을 확인. test_photos_qt.py에 실제 host.saveCopy/dirty, close/reentry/exception 네 개 회귀 추가. PySide6/전체 checkout 미확보로 실제 Qt 테스트 미실행; CI에서 필수. Qt 경고/전체 UI/실기기 검증을 통과했다고 주장하지 않는다.

## `PNG-BINARY-ALPHA-LANES` — PNG binary alpha — exact packed-lane reduction

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`, 원본 blob `457709965dbdd6012a30b06512eb7a0fc7c45237`.
후보 blob: `1a4ef319ad79eb15527cc5fbc110bc6eb2fdea6f`.

#### 원인 및 범위
0/255 알파만 있는 대형 균일 폭 strip은 일반 가중합 대신 불투명 표본만 더하고 표본 수로 나눌 수 있다. 기존 uniform-alpha 정수 lane 경로를 확장한다. 모든 알파의 이진성을 검증하고, 하나라도 중간값이면 기존 weighted gather 경로로 돌아간다. 완전 투명 bin은 원래 hidden RGB/gray 평균을 유지한다. 8×16×255=32640으로 16비트 lane 간 carry가 발생하지 않는다. 바이트 순서를 명시적으로 변환하며 신규 의존성/외부 코드를 추가하지 않는다. 이미 지원하는 균일 폭 1~8, 높이 2~16, 256개 이상의 bin에만 적용한다.

#### 검증
실제 CPython 3.13.5, Git blob 일치 확인 후 로컬 실행. 새 테스트 3개 중 경로 확인 테스트는 baseline에서 의도대로 실패하고 candidate에서 통과했다. 독립 scalar oracle과 960개 조합 비교, 마지막 row의 127 alpha fallback 확인. 기존 lane 테스트 4개 포함 7/7 통과 (6.706초). 이전 일반 8-bit alpha bitplane 실험은 이점이 없어 제외했다.

| strip (bin count × bin width × height) | alpha/channel | 기존 ms | 개선 ms | 배율 |
|---|---|---:|---:|---:|
| 1024×8×8 | random RGBA binary | 4.604 | 2.846 | 1.62 |
| 1024×8×16 | block RGBA binary | 7.319 | 3.833 | 1.91 |
| 1024×8×8 | gray+alpha binary | 2.337 | 1.980 | 1.18 |
| 1024×8×8 | sparse RGBA binary | 4.264 | 2.444 | 1.74 |
| 1024×8×8 | fractional RGBA | 4.254 | 4.227 | 1.01 |
| 256×2×2 | RGBA binary | 0.319 | 0.162 | 1.96 |

7 paired samples, alternating A/B order, 20 repetitions/sample, 2 warmups. Median per strip. Benchmark verifies byte equality. Strip-level only; no full PNG codec, Qt, GPU, or application responsiveness claim. Repository checkout was unavailable (DNS), so full CI remains necessary.

```sh
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:apps/native/files_png_box.py > /tmp/box-baseline.py
python -m unittest discover -s apps/native/tests -p 'test_png_box*.py' -v
python tests/benchmark_png_binary_alpha.py /tmp/box-baseline.py
```

#### 실제 bounded PNG decoder 후속 검증

원본 `files_png_preview.py` blob `7d9189a488356871ce3f212ac62fdb0e9f7b727a` 일치 확인. 로컬 최소 모듈 환경에서 의존하는 `files_preview.py`의 상수 세 개만 원본 값과 동일하게 제공했다. 디코더와 sampler 자체는 실제 소스이며 Qt GUI/전체 checkout은 아니다. 신규 통합 테스트 2/2: RGBA/gray-alpha/fractional scalar pixel oracle, sRGB 유지, progressive nearest publication 및 box refinement 일치. 총 기존·신규 테스트 9개 통과.

| synthetic PNG (filter None, 8-bit) | 기존 ms | 개선 ms | 배율 |
|---|---:|---:|---:|
| 8192×128 RGBA random binary | 111.922 | 82.338 | 1.36 |
| 8192×128 RGBA blocks | 106.423 | 73.913 | 1.44 |
| 4096×128 RGBA sparse | 75.298 | 57.261 | 1.32 |
| 4096×128 RGBA fractional | 66.084 | 67.688 | 0.976 |
| 8192×128 gray-alpha binary | 56.541 | 47.886 | 1.18 |

각 7 paired samples, 2 warmups, 결과 tuple 전체(인코딩된 PNG 바이트 포함) 일치. 일반 fractional 경로는 약 2.4% 회귀 관측(추가 이진성 검사 및 측정 변동 포함); 정확성은 유지. 실제 앱·GPU·Qt latency와 일반 PNG 전체에 대한 배율을 주장하지 않는다.

```sh
python -m unittest discover -s apps/native/tests -p 'test_png_binary_stream.py' -v
python tests/benchmark_png_binary_stream.py /tmp/box-baseline.py
```

## `PNG-BOX-SINGLE-ROW-LANES` — PNG 반복 행 축소의 정수 레인 재사용 (2026-12-10)

#### 원인과 변경

BoxSampler.push는 동일한 세로 방향 행을 하나의 유효 행으로 축소한다. 하지만 _reduce의 정수 레인 선택 조건은 다중 행만 허용하여, 가로 방향의 큰 정수 배율 축소까지 느린 픽셀별 경로로 되돌렸다. 기존 MIT 코드의 균일/이진 알파 레인 연산은 유효 행 1개에서도 정확하다. 동일 행의 반복 횟수 k는 분자 및 분모에서 상쇄되므로 정수 반올림 결과도 동일하다. 이 조건만 확장하고, 가변 알파의 단일 행에서는 불필요한 채널 전치를 피한다. 256개 이상 출력 빈, 1–8배의 동일 폭, 기존 가로 반복/캐시/제한은 그대로 유지한다.

외부 코드나 의존성 도입 없음. 기존 프로젝트 MIT 구현 재사용. GPL 컴포지터와 경계 변경 없음.

#### 검증

- 기준 main: e60c94c1b8360dc230b7b76b3038a2bd58fc63e9
- Python 3.13.5, Linux, 실제 BoxSampler 코드 및 원본 테스트 파일의 Git blob 해시 일치 확인.
- 추가 테스트 두 개: 기준 코드에서 각각 레인 호출 횟수 0으로 실패(출력값은 일치); 변경 후 통과.
- 기존 두 테스트 모듈 전체: 9/9 통과(6.955초). 1–8 폭, 모든 허용 채널/알파 유형, 반올림 전수 검사, 반복 행 캐시, 가변 알파 전치 생략 포함.
- 후보 blob: 소스 12f901245cd5b05985d130cbae59c76bc54db6fd; lanes 테스트 87332faabfa357164b70c0434f128f90f2f75829; binary 테스트 b7fb74171eedb5db99c4170859bec0c0a3b7125c.

#### 측정

4096×256 → 1024×64, 64개의 서로 다른 행을 각 4회 반복. 다중 행 대조군은 256개 서로 다른 행. 랜덤 시드 991, 두 워밍업 후 21회 교차 측정. 모든 실행의 출력 바이트를 기준과 비교. 이미지 디코더/IO/UI를 제외한 실제 push 경로. 단위 ms.

| 유형 | 기준 p50/p95 | 후보 p50/p95 | p50 배율 |
|---|---:|---:|---:|
| RGB | 43.752 / 48.035 | 5.624 / 6.095 | 7.78x |
| RGBA alpha=127 | 63.445 / 66.816 | 7.862 / 9.104 | 8.07x |
| RGBA 이진 알파 | 72.880 / 77.736 | 49.425 / 52.429 | 1.47x |
| RGBA 가변 알파 | 72.538 / 80.125 | 73.398 / 77.407 | 0.99x |
| RGBA 다중 행 대조 | 101.267 / 109.704 | 100.605 / 106.192 | 1.01x |

가변 알파의 중앙값 약 1.2% 증가(추가 분류 비용 가능성)를 숨기지 않는다. 실제 PNG 전체 처리나 프레임의 개선율로 해석하지 않는다. 로컬 Qt/전체 CI 실행은 하지 못했으므로 통합 검증은 CI에서 확인한다.

## `READER-CHUNK-FRAMING` — RSS/Atom HTTP chunk framing

기준 a71d92b0f9588771014f91f1316386182dcb86b1. CPython HTTPResponse는 chunk 뒤 2바이트를 검증하지 않고 버리며, 마지막 trailer의 EOF를 정상 종료로 취급한다. 실제 XML payload가 온전해도 HTTP framing이 실패한 관측이 parse/merge에 전달될 수 있다. FeedResponse로 chunk size CRLF/hex, chunk terminator CRLF, trailer 종료 및 field name/control 검증. 8 KiB line, 64 KiB trailer, 100 fields, 단일 chunk 최대 기존 MAX_FEED. 확장자는 bounded opaque metadata로 처리(전체 extension 문법 검증 아님). 기존 HTTPS/DNS pinning, response deadline 및 전체 body bound 유지. CPython 내부 chunk parser hook에 의존하므로 지원 Python 버전 CI 필요.

로컬 CPython 3.13.5에서 실제 원본 http.client.HTTPResponse와 신규 클래스 추출본 비교: malformed 7종과 trailer limit 3종을 원본이 정상 body로 수락, 후보 모두 거절. 실제 Unix socketpair 정상/불완전 종료 및 valid multi-chunk/extensions/trailer 포함 4 tests 통과. 로컬 fixture MAX_FEED 2MiB였으며 production은 기존 1MiB; 별도 production limit 테스트와 fetch/parser 경계 통합 시험을 PR에 포함(전체 checkout CI에서 확인 필요). 공개 인터넷 및 TLS 실측 아님.

재현: python3 -B -m unittest apps.native.tests.test_reader_chunk_framing

## `READER-EMPTY-PAGE` — 빈 리더 페이지의 중복 SQL 조회 제거

기준 `96409d6e37b98b730ad64dd6fb5b0897316ff59d`. `reader_core.py`의 title-only/unfiltered count+page 경로는 동일한 read transaction에서 COUNT=0임을 알아도 payload SELECT를 다시 실행한다. 특히 일치하지 않는 제목 검색은 SQLite UDF를 전 기사에 대해 두 번 호출한다. COUNT=0이면 offset=0의 정확한 빈 페이지를 즉시 반환하되 기존 contextmanager의 storage checks와 COMMIT/rollback은 그대로 수행한다. body-search materialized CTE, nonempty results, page clamp, 모든 정렬/필터 계약은 변경하지 않는다. 신규 외부 코드·의존성·라이선스 없음.

#### 대안 비교
기존 body CTE를 모든 title query/deep page에 확대하는 실험은 broad single-term 100 offset에서 10.26→15.96ms로 악화되었다. deep offset과 miss는 개선되지만 얕은 페이지 회귀와 추가 정렬/메모리를 피하기 위해 적용하지 않았다. count=0인 확정적 조건만 단락한다.

#### 검증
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

## `READER-MERGE-NOOP` — Reader 동일 기사 갱신의 SQL 무변경 경로

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 merge는 feed title과 모든 article을 매번 UPDATE하며 각 row마다 Connection.execute를 호출한다. 기존 transaction, input order, id hash, insert seen, unread/starred, retention 및 rollback 유지. lazy executemany를 사용하고 4개 기사 content field와 feed title의 SQLite IS NOT 조건으로 실질적으로 달라진 데이터만 UPDATE. NULL 비교까지 안전하며 현재 schema는 해당 값 NOT NULL. DB schema/의존성/네트워크 변경 없음.

#### 실행된 격리 검증
Linux CPython / SQLite in-memory (실제 production schema, 원문 merge 함수와 transaction; URL validator는 harness용 assert). GitHub와 로컬 method FNV-1a 동일: 기준 1507 chars f2b8233a, 후보 1963 chars b81186dc. 60개 random seed × 3번 merge(중복/신규/기존/retention/flags), 양쪽 120 malformed generator rollback 확인. 모든 SQL 행/플래그/순서 관련 필드 동일.

500개 기존 article, 200개 갱신, 한글 혼합 ~4KB 문자열, 40회 교차(4 warmup). ms:
| 시나리오 | 기준 p50/p95 | 후보 p50/p95 | SQL total_changes delta |
|---|---:|---:|---:|
| 동일 | 0.9751 / 1.2646 | 0.8330 / 0.9543 | 201→0 |
| 50% 변경 | 1.1889 / 1.4996 | 1.0076 / 1.3030 | 201→100 |
| 전체 변경 | 1.2728 / 1.4576 | 1.1064 / 1.2409 | 201→200 |
| 신규 및 retention | 2.0996 / 2.2986 | 1.9400 / 2.2471 | 401→400 |

total_changes는 논리 row mutation 수이지 물리 disk writes가 아니다. 실제 DB 저장소/Qt/네트워크 전체 시간 아님. 기존 `test_reader*.py` CI에 새 회귀 3개 추가. 실제 file-backed checkout 재현: `python -B apps/native/tests/benchmark_reader_merge.py --baseline /path/to/base --candidate /path/to/candidate --scenario same`. 작성 시점 이 전체 모듈 스크립트 및 CI는 미실행(전체 Git clone DNS 제한). #1271 인덱스 및 retention 경로와 독립(통합 시 양쪽 변경 유지), #1237 mark-read 별개.

#### Wave 4B 통합 검증 (2026-12-09)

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

## `READER-STORAGE-GENERATION` — Reader storage generation consistency

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 ReaderStore는 최초 private_path 확인 이후 파일/상위 폴더가 교체되거나 권한이 달라져도 기존 SQLite 연결의 결과를 반환한다. 이미 CalendarStore/TaskStore에서 사용하는 PrivateStorageIdentity를 재사용한다. 모든 public read에서 조회 전후 관찰, read snapshot/write transaction 전후 관찰 및 commit 전 검증/rollback을 수행한다. OPML import의 기존 transaction 안에서 feeds() 호출을 유지하기 위해 단일 SQL에는 별도 BEGIN 없이 _read_rows를 사용한다. 스키마와 읽기 순서, ID/flags는 그대로 유지한다. 같은 UID에 대한 보안 샌드박스가 아니며, 관찰 사이에 변경 후 복원되는 경쟁을 모두 차단한다고 주장하지 않는다. commit 이후 발견 시 이미 완료된 commit을 되돌릴 수 없다. UI의 기존 표시 캐시는 이번 범위 밖이다.

실제 CPython 3.13.5 / SQLite 3.46.1, 로컬 최소 모듈 환경. GitHub 원본 ReaderStore class 전체와 notes_store private_path/PrivateStorageIdentity/search_key 조각 FNV-1a 각각 85a1dea3/33b6864 일치 확인, candidate class a3b75e8c. 실제 SQLite DB, 파일 교체/상위 경로 교체/권한 복원, 7 read path의 SQL trace-time retirement, transaction rollback, 두 connection 및 nested read 검증. 원본 RED 11 failures → GREEN 6/6. 로컬 class 전체와 실제 helper 코드 검증, 전체 repo checkout/Qt/CI 미실행. 파일 stat 비용이 추가되는 안정성 수정이다.

```sh
python -m unittest discover -s apps/native/tests -p 'test_reader_storage_generation.py' -v
```

#### OPML 최종 게시 경계
기존 host의 OPML export 동작을 export_subscriptions로 옮기고 publish_new_file의 before_publish callback에서 저장소 identity를 재검사한다. 스테이징 fsync 이후, 링크 이전에 관찰된 파일/폴더/권한 변경은 출력과 staging 모두 남기지 않고 실패한다. 기존 destination no-replace, sync-warning 계약 유지. CPython 실제 filesystem/fsync/link, 원본 host와 동등한 callback 없는 export RED 3 subtest failures → GREEN 2/2; 앞선 6개 포함 8/8 통과. notes_files 실제 publisher 조각 FNV-1a 45821136, 원본 reader_opml ae86e743, 후보 35e9987b. 전체 UI/CI 대기.

## `TASK-SEARCH-METADATA` — Task search: skip body normalization when metadata satisfies all terms

Base a71d92b0f9588771014f91f1316386182dcb86b1. A task search matches whitespace-separated normalized terms independently over title/project/details/checklist. Existing concatenation uses a literal ASCII space (NFC starter and casefold-stable), so a term cannot cross this boundary; matching in the normalized metadata or body is equivalent. First normalize title + project; only normalize details + checklist for missing terms. Still materialize the same SQLite projection and validate returned checklist, preserve counts, ordering, limits, all result fields and errors on non-string corrupt rows. No cache or persistent private text, no DB write or schema change.

#### Actual CPython SQLite comparison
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

#### Wave 5B 통합 검증 (2026-12-09)
HEAD의 SQLite 투영·행 크기·읽기 트랜잭션 보호를 보존하면서 예정일 검증을 함께 통합했다. WSL Python 3.12의 test_task_store.py 22개 통과, 변경 Python 3.9 문법 검사 통과. 동일 2,000행 benchmark의 baseline→candidate p50 ms는 blender 62.697→50.528, 모델링 50.976→38.131, render 작업 52.432→31.565였다. 모든 조회 결과 동등성을 확인했다. 빈 쿼리는 32.943→38.911로 측정됐고 코드상 빈 쿼리 경로는 동일하므로 전체 쿼리 성능 향상을 주장하지 않는다. 다른 Qt 검사와 병행한 WSL 합성 관측이며 실기 지연이 아니다.

## `TASK-SEARCH-REFINEMENT` — Task search — same-class refinement

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 immutable snapshot의 정규화 record를 재사용하지만 매 키 입력마다 모든 record를 다시 확인한다. 이전 literal/fuzzy 각 term이 현재 동일 class의 term에 포함될 때에만 이전 매칭 record로 범위를 좁힌다. 특히 단일 초성에서 두 글자 fuzzy로 바뀔 때 class가 바뀌므로 전체 검색한다. 이전 record와 현재 record는 동일 snapshot 내부 참조이며 반환 리스트와 별개다. 새로운 snapshot에서는 모두 폐기한다. 외부 코드·의존성 추가 없음.
#### 검증
실제 production JS baseline/candidate 및 LauncherLogic을 V8에서 로드, 신규 RED 1 fail → GREEN 3/3. 25,000 seeded query transitions, identity/order exact; mixed normalization, fuzzy/class transition, blank, replacement, output mutation. 기존 regression [{"p":"tests/test_tasks_logic.js","pass":14,"fail":[],"checks":171},{"p":"tests/test_task_search_cost.js","pass":2,"fail":[],"checks":147}]. Node API 최소 대역 사용, 실제 Qt/전체 CI 미실행.
5 paired A/B, Date.now ms, 100 warmup sequences, 700 repetitions, checksum equal:
```json
[
  {
    "name": "typing",
    "calls": 15400,
    "pairs": [
      [
        323,
        225
      ],
      [
        320,
        233
      ],
      [
        335,
        242
      ],
      [
        351,
        236
      ],
      [
        339,
        245
      ]
    ],
    "median": [
      335,
      236
    ]
  },
  {
    "name": "unrelated",
    "calls": 8400,
    "pairs": [
      [
        258,
        279
      ],
      [
        243,
        267
      ],
      [
        247,
        288
      ],
      [
        245,
        296
      ],
      [
        256,
        261
      ]
    ],
    "median": [
      247,
      279
    ]
  },
  {
    "name": "broad",
    "calls": 4200,
    "pairs": [
      [
        142,
        151
      ],
      [
        163,
        194
      ],
      [
        151,
        177
      ],
      [
        160,
        146
      ],
      [
        140,
        153
      ]
    ],
    "median": [
      151,
      153
    ]
  }
]
```
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:companion-shell/TasksLogic.js >/tmp/tasks-baseline.js
node --test tests/test_task_refinement.js tests/test_tasks_logic.js tests/test_task_search_cost.js
node tests/benchmark_task_refinement.js /tmp/tasks-baseline.js
```

#### 후속 개선
같은 정규화 검색어는 결과 배열만 새로 반환하며 record 재순회를 제거. 이전 결과가 전체의 절반 이하인 경우에만 후보 축소, 두 개의 결과 배열 중복 구축을 없애고 nested closure 제거. 신규 4/4, 기존 후보에서 반복 검색 테스트 RED 확인. 7 paired samples (이전 5 paired와 별도 실행):
```json
[
  {
    "name": "typing",
    "calls": 15400,
    "pairs": [
      [
        326,
        228
      ],
      [
        341,
        218
      ],
      [
        347,
        226
      ],
      [
        313,
        210
      ],
      [
        299,
        216
      ],
      [
        308,
        204
      ],
      [
        322,
        209
      ]
    ],
    "median": [
      322,
      216
    ]
  },
  {
    "name": "unrelated",
    "calls": 8400,
    "pairs": [
      [
        240,
        257
      ],
      [
        242,
        253
      ],
      [
        237,
        253
      ],
      [
        244,
        248
      ],
      [
        238,
        244
      ],
      [
        260,
        248
      ],
      [
        236,
        271
      ]
    ],
    "median": [
      240,
      253
    ]
  },
  {
    "name": "repeated",
    "calls": 4200,
    "pairs": [
      [
        86,
        48
      ],
      [
        86,
        36
      ],
      [
        85,
        39
      ],
      [
        88,
        58
      ],
      [
        78,
        41
      ],
      [
        80,
        41
      ],
      [
        80,
        37
      ]
    ],
    "median": [
      85,
      41
    ]
  },
  {
    "name": "broad",
    "calls": 4200,
    "pairs": [
      [
        139,
        142
      ],
      [
        130,
        144
      ],
      [
        134,
        143
      ],
      [
        138,
        152
      ],
      [
        143,
        161
      ],
      [
        129,
        139
      ],
      [
        129,
        148
      ]
    ],
    "median": [
      134,
      144
    ]
  }
]
```
비연속 검색 비용과 broad case도 포함했다. 실제 QML/GUI 성능을 의미하지 않는다.

## `VIDEO-WEBVTT` — 영상 외부 WebVTT 평문 자막

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. [W3C WebVTT](https://www.w3.org/TR/webvtt1/) 및 [MDN](https://developer.mozilla.org/en-US/docs/Web/API/WebVTT_API/Web_Video_Text_Tracks_Format)의 시각/구간 규격과 [VLC 외부 자막](https://docs.videolan.me/vlc-user/en/support/faq/faqwindows.html) 사용 패턴을 비교했다. 경쟁 플레이어 직접 실행은 하지 않았다. 기존 영상 플레이어의 SRT, 싱크, 크기, 중첩, A-B 검토 기능에 VTT를 같은 선택/표시 경로로 연결한다.

지원: 로컬 UTF-8 BOM/CRLF, WEBVTT 헤더, cue ID, MM:SS.mmm 및 HH:MM:SS.mmm(0~99시간), ASCII space/tab, NOTE, 일반 위치 설정 및 STYLE/REGION 메타데이터는 평문 표시 정책상 무시, 기본 태그 제거, 화자명 보존, 여섯 entity 1회 decode. SRT의 문자 그대로 표시 정책은 유지. VTT는 배치/CSS/ruby 표현/인라인 타임스탬프/라이브 타임스탬프 매핑을 완전 구현하지 않는다. 타임스탬프 매핑 및 인라인 타임스탬프는 명시적 오류. 알 수 없는 태그는 평문 그대로. Qt의 Text.PlainText 유지. 최대 2MiB, 5000 cue, 1000자, 동시 4개, 헤더 포함 10001 블록. 동일 inode/경로 검증, 교체/링크/FIFO 차단. 순서와 끝 exclusive 경계 동일.

#### 검증
기준 video_core blob 2e432fa316ba6345fd039d00d966d09efeeb8f05 로컬과 일치. CPython 3.13.5 신규 5개 테스트 기준 모두 실패(하위 테스트 포함 failures=6/errors=3), 후보 5개 통과. 원격 기존 overlap 6개와 subtitle budget 4개도 동일 blob으로 재현하여 총 15/15. 5000 cue 동일 SRT/VTT: cue·interval index 전체 일치, 147059개 playback position 결과 동일. 5 warmup+31 교차 표본 생성시간 p50/p95 SRT 15.758/17.311ms, VTT 20.473/21.125ms. 동일한 index이지만 실제 프레임 지연이나 경쟁 제품 속도 측정은 아니다.

기존 #1385 SRT whitespace PR과 parser 주변 수정이 겹치므로 병합 시 해당 PR의 SRT separator/timing 수정 보존 필요. 이번 PR은 SRT 본체를 그대로 유지한다. CI에 신규 순수 테스트 등록, 기존 Qt decode 테스트에 VTT 표시 경로 추가. 전체 clone DNS 실패 및 PySide6 없음; Qt/전체 CI 미검증 Draft.

## `ZIP-CENTRAL-BUFFER` — ZIP central directory bounded-buffer validation

Parent #1256 (a6c26ce27d0a9375eeaaef43e881c607a90d893f). Per-entry read/seek/tell in _central performs redundant Python and stream work before ZipFile independently parses the same directory. Read the already validated <=8 MiB directory once, then use offsets/struct.unpack_from. Reject short read, header/magic/count/length overflow, existing EOCD/ZIP64/single-disk limits unchanged. Check cancellation before bounded read, per entry and on completion. The temporary buffer is released before ZipFile allocates its own directory. Tradeoff: up to 8 MiB transient bytes vs baseline per-header buffer, more contiguous I/O in exchange for fewer stream calls; no change to payload extraction, publication, CRC, or ZipFile parsing.

Actual local CPython file-backed zipfile fixtures, 20 alternating runs after warmup; baseline/candidate exact _central FNV-1a a699d6e7 / 2d51ea6.
| fixture | baseline median ms | candidate median ms |
|---|---:|---:|
| 100 entries | 0.080 | 0.027 |
| 4900 entries | 3.854 | 1.061 |
| 4900 entries, 1000-byte member comments | 5.634 | 1.587 |

4900 entries stream method calls read/seek/tell 4902/4903/4901 → 3/3/0 (not syscall counts). 5000 randomized central/EOCD mutations had identical accept/reject/count. New unit checks actual ZIP, malformed headers, short read and cancel; full checkout/CI pending. This is central preflight only, not end-to-end archive extraction. Stacked on #1256 to preserve cancellation and normalization; retarget after parent merge.


#### Wave 4B 통합 검증 (2026-12-09)

HEAD의 distinct-component cache, prefix 충돌 검사, CRC 검사 및 계획/검사/생성/해제의 취소 전파를 유지했다. 중앙 디렉터리 전체 버퍼만 새로 읽으며 stream 위치는 EOCD 시작에 남는다. 기존 per-header read 취소 fixture는 버퍼 read 시점으로 옮기고, 별도 취소 토큰 회귀로 entry 사이 체크도 유지했다. #1345의 게시 전 manifest, pinned root receipt, 게시 후 전체 트리/경로/부모 검증과 staging의 비재귀 정리를 결합했다. 게시 후 취소는 rollback으로 취급하지 않으며 외부 대체물은 삭제하지 않는다. WSL Linux/CPython 3.12.3에서 test_archive*.py 34개 통과. 4900-entry fixture는 read/seek 각각 3회이며, short read·header/count/length 손상·취소·외부 교체·sync 실패 회귀를 포함한다.

## `ZIP-LOCAL-HEADER-CONSISTENCY` — ZIP local header consistency

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. CPython 3.13.5의 ZipFile.open은 중앙 ZipInfo의 압축 방식/암호화 비트 및 중앙 patch/strong encryption bit를 사용한다. 로컬만 변경한 fixture는 일반 ZipFile.read에서 여전히 정상 payload를 반환한다. 기존 Marshmallow의 stored branch는 이를 그대로 통과시켰고 deflate branch의 로컬 method/암호화 검사는 payload 읽기 뒤에 분리되어 있었다. 두 방식의 공통 진입점에서 로컬 method가 중앙과 일치하는지, 로컬 암호화·patch·strong encryption bit가 없는지 검증한다. 기존 ZipFile filename/overlap 검사와 CRC, deflate exact span/end/size 확인을 유지한다. ZIP catalog inspection은 중앙 목록을 표시하는 기능이므로 변경하지 않는다. 신규 의존성/외부 코드 없음. stored member당 30-byte header read가 추가된다; 안전성 수정이며 속도 향상을 주장하지 않는다.
#### 검증
실제 CPython zipfile/zlib에서 production _member_chunks 원본/후보 함수 조각을 로드. 원본 함수 FNV-1a 75b9e729, 후보 c11c637f (동일 함수 조각의 Git blob SHA-1 각각 4891cb021e7a0fab676ef363840bef412f2baa46, 641b0e02201ca7e18bc90e1b1ba5061ece2dea46). archive_fs의 CHUNK와 cancellation만 동일 정의로 제공. 테스트 원본 RED 11 subtest failures → 후보 GREEN 3/3, malformed 18조합과 정상 16조합 (directory/empty/UTF-8/extra/nonzero offsets/descriptor/large chunk). 실제 전체 repo checkout 불가로 public verify/extract integration test는 추가했으나 CI에서 실행해야 한다. 
```sh
python -m unittest discover -s apps/native/tests -p 'test_archive_local_header*.py' -v
```

## `ZIP-VALIDATED-PARENT` — ZIP plan: reuse already verified exact ancestor paths

Base 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. The common extraction plan is called by ZIP catalogue inspection, CRC verification and extraction. It previously rebuilt, hashed and compared all prefix tuples even after exactly the same directory and all its ancestors had passed validation. For depth >=3, lookup the complete normalized parent once; skip ancestor loops only if its exact original tuple and directory type match. On a miss, retain the original ordered checks (including type/Unicode collisions and count errors). Parent prefixes cannot be removed or changed during a successful plan. No new cache, no deferred validation, no relaxation of size, encryption, path component, cancellation or local-header/CRC checks. Flat and two-component entries use the original loop.

#### Local verification

Linux/CPython 3.13.5. Extracted unchanged production _component/_parts FNV-1a bb794c96, _extract_plan fa341c66 → 32976310. 12,000 seeded generated ZipInfo sequences biased towards common parents, conflict injection, duplicates, type/flag/size/count faults, and 15 actual ZIP archives (including 4,997/4,998/4,999/5,000 files with implicit ancestor count) returned exactly identical plans or exception type/message. Uses actual zipfile; only the surrounding module imports are replaced with the original constants and check_cancel. Local measured only planning on already loaded ZipInfo lists, no compression, disk or GUI. 5 warmups, 101 alternating A/B samples per case (ms):
| 4,000 entries | baseline p50/p95/p99 | candidate p50/p95/p99 |
|---|---|---|
| 12 deep common ancestors | 43.562 / 54.088 / 86.506 | 23.583 / 28.873 / 65.600 |
| 40 interleaved parents | 19.718 / 23.780 / 62.631 | 16.690 / 18.612 / 65.020 |
| flat | 11.741 / 16.397 / 58.903 | 11.910 / 16.871 / 50.293 |
| shallow | 15.078 / 18.009 / 59.383 | 15.202 / 18.444 / 59.204 |

Deep p50 1.85x; shallow/flat <1.5% slower median, mixed p99 ~3.8% higher; tails include GC/environment noise. No end-to-end/OS cold-cache claim. New regressions in existing suite. Updated existing benchmark to use valid stored ZipInfo fixture sizes (previous synthetic nonempty files had inconsistent compressed size after stored-size validation was added) and representative deep/interleaved/shallow cases. Full checkout/Qt CI pending.

## `png-sub-scanline-reuse` — PNG Sub scanline reuse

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

#### Main integration and production-size workload

Rechecked against integrated main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1` (same PNG preview blob). With the merged binary-alpha BoxSampler blob `1a4ef319ad79eb15527cc5fbc110bc6eb2fdea6f`, all 13 locally available PNG unittest methods passed, including existing lane and binary-alpha regression tests.

The 8192x2304 RGBA fixture (18,874,368 pixels, 697,602 compressed bytes) exceeds the production 4096x4096 full-raster threshold, and is below the compressed input cap. It uses alternating eight-row bands of tiled seeded residual data. The same actual stream decoder is called with nearest and box sampling, with identical BoxSampler versions on both sides. One warmup pair, three measured alternating pairs; exact full return equality.

| Sampling | Baseline median ms | Candidate median ms | Speedup |
|---|---:|---:|---:|
| nearest | 1578.781 | 324.751 | 4.86x |
| box | 1549.664 | 300.557 | 5.16x |

Synthetic compressible image, not representative of every real texture; no GUI/PySide execution. Reproduce with:
```sh
python tests/benchmark_png_sub_cache.py /tmp/png_sub_base.py --large
```
