# Shell startup integrity — runtime inventory and Qt parser

Current main `a71d92b0f9588771014f91f1316386182dcb86b1`. CI #1398 job 147989453413 failed in Qt 6.10 with RecordingState.qml reserved token at `function validPath(path, native)` (old head line 99); ECMAScript/V8 tests were insufficient to catch QML's reserved identifier. Rename only the argument to nativeBackend; preserve tri-state dispatch, validation regex and call sites. Add native/portal and malformed path coverage to both QML and JS.

CI job 147989453084 reported 11 missing mandatory runtime files. Exact untruncated Git tree of current main compared against both start.sh lists: all 11 registered, only the three intentionally optional update recovery files remain outside inventory. No dangling listed paths. Five new tool pairs grouped as tools in doctor, HabitProgress in shell. No exception or relaxation to test_doctor. Regression explicitly removes a tool and habit module from a fake installation and checks both report groups.

Verification: current Git tree 371 runtime files, 400 required paths (including external assets); existing/new JS lifecycle bodies V8 6/6, 83 assertions. Full Qt parser regression and doctor Python CI pending. No native compositor actions executed. No direct main edit. The prior #1403 also registers HabitProgress.js; merge that single shared inventory addition only once.

## Wave 5B 통합 인계 (2026-12-09)

기준 HEAD `330694289af8c172f0f54fce27534af7a683b684`에서 15개 PR을 각각 merge-base와 비교했다. 소유 범위 77개 파일만 수정·생성했으며 git index, 커밋, 브랜치, workflow는 변경하지 않았다. 공유 트리의 다른 작업자 변경은 별도로 보존했다.

- #1384 + #1442 + #1473: 둥근 표지 경계·숨김 로딩 차단·실제 진행 각도와 탐색 수명주기를 결합했다. preload가 활성화되면 visible을 읽지 않도록 해 가시성 바인딩 루프를 방지한다. 탐색 커밋 시 현재 입력 가능 상태를 다시 확인한다.
- #1399 + #1412 + #1468: 자연 정렬 키 캐시·적응형 검색 인덱스와 RTL 날짜 탐색·undo 읽기 시간 및 대상 세대를 함께 보존했다.
- #1410 + #1414 + #1434 + #1435 + #1463: 요청 작업 공간·페이지 결속, Unicode scalar 및 원문 쿼리, 누른 시점 대상·명령·목적지, 드래그 입력 소유권을 결합했다.
- #1433 + #1459: 실제 IME 후보·스크롤·세션 세대와 긴 Disclosure 요약·접기 포커스를 보존했다. 최초 레이아웃 후 후보 추적 및 숨겨진 GridLayout 셀 충돌도 보완했다.
- #1403 + #1416: HabitProgress.js를 한 번만 등록하고 기존 누락 도구 10개와 새 런타임 6개를 모두 등록했다. 필수 경로 406개에 중복은 없다. 녹화 backend 구분 인수의 예약어를 수정했다.
- bridge 오류 전달 회귀는 Popen을 실제 파이프를 가진 Python 자식 프로세스로 대역 처리한다. 예상하지 않은 외부 명령을 거부하고 독립 세션 환경 변수를 제거해 JSON 오류 및 종료 코드 1을 확인한다.

### 확인한 검증

- 담당 Node 15개 파일: 83 passed, 0 failed.
- 담당 QML 27개 파일은 Qt 6.12 qmlformat 파서에서 모두 성공했고 진단 출력이 없었다. 15개 원 PR에서 추가된 회귀 테스트 함수 24개도 모두 보존되어 있다.
- 담당 QML: 11개 실행 스위트, 272 passed, 0 failed, QML 경고 0. 기본 검사기의 Qt Virtual Keyboard 경로 탐색은 가상환경을 찾지 못해 ime_composition을 건너뛴다.
- 설치된 Qt Virtual Keyboard 6.12.1의 실제 plugin/QML 경로를 임시 qtpaths6 메타데이터로 제공한 별도 ime_composition: 9 passed, 0 failed, 0 skipped, 경고 0.
- 전체 QML 최종 실행: 101개 발견, 100개 실행, 2301 passed, 2 failed. ime_composition 1개 스위트는 기본 탐색기에서 건너뛰었고 위 별도 검사로 9/9를 실행했다. 실패는 소유 범위 밖 session_extras의 구형 IME 호출과 theme_colors의 live text scale 검사다. QML 경고는 0이며 전체 GREEN은 아니다.
- bridge 79/79, doctor 30/30, Sugar evidence 계약 4/4, 담당 Python 13개 파일의 Python 3.9 grammar 검사 및 start.sh 구문 검사 통과.
- 새 런타임 파일 6개가 모두 실제 존재하고 필수 목록에 한 번씩 포함됨을 확인했다.
- 여섯 Sugar renderer main의 낮/밤 실행 12/12 성공 및 QML 경고·binding error 0을 확인했다. 검증 자료는 `/tmp/mm-pr1403-main-verify-q85y6vcy/verification.json`에 있다. Ribbon 두 모드는 취소 후 release 프레임 표본이 부족해 `frame_samples_complete=false`이며 성능 표본 완성이나 실기기 성능 향상을 주장하지 않는다.
- IME Candidates와 Disclosure Fold 렌더러도 낮/밤 main 실행을 통과했다. `/tmp/mm-w5-ime-1433`, `/tmp/mm-w5-disclosure-1459`에 PNG 14개·MP4 4개·JSON 10개가 있으며 QML 경고는 0이다.
- 전체 Node를 원본 CRLF 체크아웃에서 실행한 시점 결과: 1123 passed, 12 failed, 총 1135. QML 텍스트 읽기만 임시 LF 정규화한 후속 공유 트리 결과: 1135 passed, 1 failed, 총 1136. 11개 실패는 CRLF에 민감한 fixture 추출이고, 남은 test_timer_pause_clock.js는 sessionGeneration fixture 누락이다. 원본 파일은 수정하지 않았다.
- test_start_here.py 원본 실행: 27 passed, 2 failed. test_standalone_start.py 원본 실행: 5개 테스트에서 10개 subtest 실패. 소유 범위 밖 standalone/start.sh와 gesture.sh의 CRLF가 원인이다. 임시 LF 사본에서는 각각 해당 preflight 2/2와 standalone launcher 5/5가 통과했다.
- 모든 QML 검사는 Qt 6.12.1 offscreen/software 및 서비스 대역 기반이다. 실제 Wayland/Fcitx/GPU·실기기 검증과 Rust 검증은 수행하지 않았다. Rust 파일은 이 작업에서 변경하지 않았다.

### 소유 범위 밖 필수 인계

1. `tests/qml/tst_session_extras.qml:779,782,784`의 세 `ime.send()` 호출에 네 번째 인수 `ime.lookupSession`을 추가해야 한다. 세션 인수 생략을 허용하면 오래된 조작을 거르는 안전계약이 약해지므로 제품 API는 완화하지 않았다. 임시 사본의 해당 세 호출만 갱신했을 때 session_extras 27/27·경고 0을 확인했다.
2. `tests/test_timer_pause_clock.js`의 생산 함수 실행 fixture에 `sessionGeneration`과 현재 TimerState 상태 의존성을 반영해야 한다.
3. Linux 실행 사본의 `companion-shell/standalone/start.sh`, `companion-shell/standalone/gesture.sh` 등 셸 스크립트는 LF로 체크아웃해야 한다.
4. #1403의 기존 6개 `sugar-{skin,detents,ribbon,reading-seal,state-marks,weather}-evidence.yml`에 `tests/sugar_evidence.py`, `tests/test_sugar_evidence.py` path trigger 및 Qt 설치 전 `python3 -B candidate/tests/test_sugar_evidence.py`를 반영한다.
5. #1403의 `sugar-historical-revalidation.yml`과 runtime-recovery.yml의 recovery UI `-X faulthandler -v` 진단 변경을 반영한다. 이 진단 추가는 기존 segfault 해결 주장이 아니다.
6. #1433의 `sugar-ime-candidates-evidence.yml`, #1459의 `sugar-disclosure-fold-evidence.yml`을 통합한다. 공통 evidence helper/test 변경 trigger와 계약 사전 검사도 새 workflow에 포함하는 편이 일관적이다.
7. CI coverage 확인 당시 이 작업의 `tests/test_sugar_evidence.py`와 다른 작업의 `tests/test_qml_visual_lookup.py`가 workflow에서 누락되었다. 오케스트레이터의 workflow 통합 후 다시 검사한다.
8. 이 작업은 날씨 제품 코드를 변경하지 않아 Plasma weather mirror 동기화는 필요하지 않다.
9. `tests/qml/tst_theme_colors.qml:161`의 `test_color_specimens_follow_live_text_scale_and_do_not_round_up`가 전체 실행 및 별도 재실행에서 실패했다. 별도 실행 결과 6 passed, 1 failed이며 소유 범위 밖 `AccentPreview`/theme color layout 담당자에게 인계한다.

### 수정·생성 파일 전체 (77개)

- `companion-shell/ArtworkGeometry.js`
- `companion-shell/CalendarInteraction.js`
- `companion-shell/CalendarWidget.qml`
- `companion-shell/DesktopNavigatorLogic.js`
- `companion-shell/DesktopNavigatorTool.qml`
- `companion-shell/DesktopPaletteLogic.js`
- `companion-shell/DesktopPaletteTool.qml`
- `companion-shell/DisclosureHeaderGeometry.js`
- `companion-shell/ImeCandidateList.qml`
- `companion-shell/ImeLookupLogic.js`
- `companion-shell/ImePopup.qml`
- `companion-shell/ImeState.qml`
- `companion-shell/Island.qml`
- `companion-shell/IslandTimerDial.js`
- `companion-shell/MediaArtwork.qml`
- `companion-shell/MediaSeekBar.qml`
- `companion-shell/MediaTimeline.js`
- `companion-shell/NavigationIntentButton.qml`
- `companion-shell/RecentFileView.js`
- `companion-shell/RecordingState.qml`
- `companion-shell/SettingIntent.js`
- `companion-shell/TasksLogic.js`
- `companion-shell/TasksWidget.qml`
- `companion-shell/TimerProgressDial.qml`
- `companion-shell/WindowSearchLogic.js`
- `companion-shell/WindowSearchTool.qml`
- `companion-shell/WorkspaceOverviewLogic.js`
- `companion-shell/WorkspaceOverviewTool.qml`
- `companion-shell/doctor.py`
- `companion-shell/start.sh`
- `companion-shell/templates/DisclosureSection.qml`
- `docs/research/NAVIGATION-UNICODE-CONTRACT.ko.md`
- `docs/research/SHELL-STARTUP-INTEGRITY.ko.md`
- `docs/research/SUGAR-CALENDAR-COMPASS.ko.md`
- `docs/research/SUGAR-DISCLOSURE-FOLD.ko.md`
- `docs/research/SUGAR-EVIDENCE-INTEGRITY.ko.md`
- `docs/research/SUGAR-IME-CANDIDATES.ko.md`
- `docs/research/SUGAR-UNDO.ko.md`
- `tests/benchmark_recent_task_search.js`
- `tests/qml/tst_desktop_navigator.qml`
- `tests/qml/tst_desktop_palette.qml`
- `tests/qml/tst_hig_templates.qml`
- `tests/qml/tst_ime_candidate_view.qml`
- `tests/qml/tst_ime_lookup_revision.qml`
- `tests/qml/tst_island.qml`
- `tests/qml/tst_media.qml`
- `tests/qml/tst_planner_widgets.qml`
- `tests/qml/tst_recording_state.qml`
- `tests/qml/tst_window_search.qml`
- `tests/qml/tst_workspace_overview.qml`
- `tests/render_sugar_detents.py`
- `tests/render_sugar_disclosure_fold.py`
- `tests/render_sugar_ime_candidates.py`
- `tests/render_sugar_reading_seal.py`
- `tests/render_sugar_ribbon.py`
- `tests/render_sugar_skin.py`
- `tests/render_sugar_state_marks.py`
- `tests/render_sugar_weather.py`
- `tests/sugar_evidence.py`
- `tests/test_artwork_geometry.js`
- `tests/test_bridge_protocol.py`
- `tests/test_calendar_interaction.js`
- `tests/test_desktop_navigator_logic.js`
- `tests/test_desktop_palette_logic.js`
- `tests/test_disclosure_header_geometry.js`
- `tests/test_doctor.py`
- `tests/test_ime_lookup_logic.js`
- `tests/test_island_timer_dial.js`
- `tests/test_media_timeline.js`
- `tests/test_navigation_intent.js`
- `tests/test_recent_file_view.js`
- `tests/test_recording_start_lifecycle.js`
- `tests/test_sugar_evidence.py`
- `tests/test_task_undo_intent.js`
- `tests/test_tasks_logic.js`
- `tests/test_window_search_logic.js`
- `tests/test_workspace_overview_logic.js`
