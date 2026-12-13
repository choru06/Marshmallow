# 호환 계층·앱 실험실·AI·CI/통합 PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **5건**

`apps/compat/`, 앱 실험실, `mallow_agent`, CI 워크플로우 및 웨이브 통합 점검 관련 PR 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `APP-LAB-PUBLICATION-OWNERSHIP.ko.md` | 앱 실험실: 요청 및 결과 게시 경계 |
| `CI-LANE-20261210.md` | CI Lane — eliminate duplicate feature-branch jobs |
| `COMPAT-WORK-SUBMISSION.ko.md` | 호환성 센터 작업 시작 실패 및 승인 대상의 소유권 |
| `SHELL-STARTUP-INTEGRITY.ko.md` | Shell startup integrity — runtime inventory and Qt parser |
| `TEXT-PROPERTY-MEMO.ko.md` | Wave 5B 통합 검증 (2026-12-09) |

---

## `APP-LAB-PUBLICATION-OWNERSHIP` — 앱 실험실: 요청 및 결과 게시 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AppLabState.complete는 결과를 적용하기 전에 inFlight=null을 게시한다. 동기 busyChanged가 새 선택을 시작하면 이전 결과가 새 선택에 섞이거나 정상 성공이 무시된다. lastOperationChanged 및 selectedIdChanged에서도 예약 이전 재진입이 가능하다. private non-notifying launch/selection/completion gate로 등록 및 결과 적용 전체를 보호하고 exact transport/app identity 확인 후 dispatch한다. 결과를 모두 적용한 뒤 slot을 반환, 반환 신호 중 재진입은 다음 event turn에서 가능. 기존 transport drain/late reply, opaque icon token, 설정 저장 semantics 유지. 외부 의존성 없음.

실제 QML 함수 V8 mock: main 1 pass/4 fail -> 5 pass/0 fail, 27 assertions. 등록/선택 재진입, 완료 중 중복 응답/선택, Loader transport 교체, 동기 완료 및 시작 실패. Qt fixture 추가(미실행). 실제 앱 실행/Qt 통합 미실행. Draft.

## `CI-LANE-20261210` — CI Lane — eliminate duplicate feature-branch jobs

2026-12-10 KST. GitHub Actions API reported 642 queued workflow runs. In its first 100 results, 36 were non-main push runs, 49 PR runs, 15 main push runs. 33 non-main push runs had an identical workflow name + head SHA among those PR runs (observed sample, not an estimate of the entire queue). A branch push followed by opening/updating a PR schedules the same expensive checks twice.

Nine primary push/PR workflows now automatically run on main and tags, plus all pull requests under their existing path filters; a developer can explicitly run the same workflow on a pre-PR branch using workflow_dispatch. PR path filters are unchanged; tag behavior is preserved. Main native-package merge-integrity checks retain unique per-run groups and before/head validation. Manual runs cannot enter the main-only diff step with an empty before SHA. Runtime recovery groups by PR number or ref and event to avoid manual/fork-name interference; other modified concurrency groups separate manual from automatic runs.

No job steps, runner requirements, test selection or PR gating were removed. Historical evidence workflows are not altered. The coverage test guards the explicit event shape, path parity and main merge-integrity condition. Nine remote-file comparisons confirmed triggers, filters, and unchanged job bodies except for the manual-event safety guard. Actual Actions execution must be checked after review; existing queued runs are not canceled by this PR. The queue snapshot is volatile and does not imply a measured speedup.

## `COMPAT-WORK-SUBMISSION` — 호환성 센터 작업 시작 실패 및 승인 대상의 소유권

기준 `e60c94c1b8360dc230b7b76b3038a2bd58fc63e9`. Python ThreadPoolExecutor.submit은 작업을 enqueue한 뒤 thread.start에서 실패할 수 있다. 실패한 executor를 재사용하면 거부된 VM/등록/수정 작업이 다음 요청에서 실행될 수 있다. 사진/PDF와 동일한 실제 Python 경합을 호환성 센터의 _submit에서 해결한다. 실패 executor를 cancel_futures=True로 폐기하고 새 executor 생성; 자동 재실행 없음. 완료 알림 전에 _action, future, launch plan ID와 wanted flags를 확정한다. queued delivery 등록 후 changed 발행. 실패 알림 중 새 요청이 수락되어도 기존 호출자가 wanted flag를 뒤늦게 지우지 않도록 관련 5개 호출 경로의 intent 관리를 _submit으로 이동한다. component plan 초기화는 중간 changed 없이 함께 게시한다. close 시 plan ID도 폐기. 기존 explicit approval, 실행 정책, 백업/파일 권한/GPL 경계 변경 없음. 신규 외부 코드 없음.

검증: Python 3.13.5 실제 ThreadPoolExecutor와 임시 파일, Thread.start에 RuntimeError/OSError 주입. 원본 _submit FNV-1a 3bfa3069, prepareLaunch e727e0fd, 수정 2f2eaf5d/f8d18ef9. 해당 실제 메서드를 실행해 초기 4개 회귀 기준 1/4(1 failure, 2 errors), 수정 4/4, 추가 실패 알림에서 재시도 intent 보존 검사 포함 수정 5/5. Qt signal/delivery/host는 대역. 기존 test_future_delivery_qt.py에 실제 CompatHost와 public prepareLaunch/checkWaydroid를 사용한 네 가지 Qt 회귀 추가. 전체 checkout 및 PySide6 미확보로 실제 Qt runtime 검증은 CI 필요. 다른 _finish의 별개 후속 흐름은 이 변경 범위에 포함하지 않는다.

## `SHELL-STARTUP-INTEGRITY` — Shell startup integrity — runtime inventory and Qt parser

Current main `a71d92b0f9588771014f91f1316386182dcb86b1`. CI #1398 job 147989453413 failed in Qt 6.10 with RecordingState.qml reserved token at `function validPath(path, native)` (old head line 99); ECMAScript/V8 tests were insufficient to catch QML's reserved identifier. Rename only the argument to nativeBackend; preserve tri-state dispatch, validation regex and call sites. Add native/portal and malformed path coverage to both QML and JS.

CI job 147989453084 reported 11 missing mandatory runtime files. Exact untruncated Git tree of current main compared against both start.sh lists: all 11 registered, only the three intentionally optional update recovery files remain outside inventory. No dangling listed paths. Five new tool pairs grouped as tools in doctor, HabitProgress in shell. No exception or relaxation to test_doctor. Regression explicitly removes a tool and habit module from a fake installation and checks both report groups.

Verification: current Git tree 371 runtime files, 400 required paths (including external assets); existing/new JS lifecycle bodies V8 6/6, 83 assertions. Full Qt parser regression and doctor Python CI pending. No native compositor actions executed. No direct main edit. The prior #1403 also registers HabitProgress.js; merge that single shared inventory addition only once.

#### Wave 5B 통합 인계 (2026-12-09)

기준 HEAD `330694289af8c172f0f54fce27534af7a683b684`에서 15개 PR을 각각 merge-base와 비교했다. 소유 범위 77개 파일만 수정·생성했으며 git index, 커밋, 브랜치, workflow는 변경하지 않았다. 공유 트리의 다른 작업자 변경은 별도로 보존했다.

- #1384 + #1442 + #1473: 둥근 표지 경계·숨김 로딩 차단·실제 진행 각도와 탐색 수명주기를 결합했다. preload가 활성화되면 visible을 읽지 않도록 해 가시성 바인딩 루프를 방지한다. 탐색 커밋 시 현재 입력 가능 상태를 다시 확인한다.
- #1399 + #1412 + #1468: 자연 정렬 키 캐시·적응형 검색 인덱스와 RTL 날짜 탐색·undo 읽기 시간 및 대상 세대를 함께 보존했다.
- #1410 + #1414 + #1434 + #1435 + #1463: 요청 작업 공간·페이지 결속, Unicode scalar 및 원문 쿼리, 누른 시점 대상·명령·목적지, 드래그 입력 소유권을 결합했다.
- #1433 + #1459: 실제 IME 후보·스크롤·세션 세대와 긴 Disclosure 요약·접기 포커스를 보존했다. 최초 레이아웃 후 후보 추적 및 숨겨진 GridLayout 셀 충돌도 보완했다.
- #1403 + #1416: HabitProgress.js를 한 번만 등록하고 기존 누락 도구 10개와 새 런타임 6개를 모두 등록했다. 필수 경로 406개에 중복은 없다. 녹화 backend 구분 인수의 예약어를 수정했다.
- bridge 오류 전달 회귀는 Popen을 실제 파이프를 가진 Python 자식 프로세스로 대역 처리한다. 예상하지 않은 외부 명령을 거부하고 독립 세션 환경 변수를 제거해 JSON 오류 및 종료 코드 1을 확인한다.

##### 확인한 검증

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

##### 소유 범위 밖 필수 인계

1. `tests/qml/tst_session_extras.qml:779,782,784`의 세 `ime.send()` 호출에 네 번째 인수 `ime.lookupSession`을 추가해야 한다. 세션 인수 생략을 허용하면 오래된 조작을 거르는 안전계약이 약해지므로 제품 API는 완화하지 않았다. 임시 사본의 해당 세 호출만 갱신했을 때 session_extras 27/27·경고 0을 확인했다.
2. `tests/test_timer_pause_clock.js`의 생산 함수 실행 fixture에 `sessionGeneration`과 현재 TimerState 상태 의존성을 반영해야 한다.
3. Linux 실행 사본의 `companion-shell/standalone/start.sh`, `companion-shell/standalone/gesture.sh` 등 셸 스크립트는 LF로 체크아웃해야 한다.
4. #1403의 기존 6개 `sugar-{skin,detents,ribbon,reading-seal,state-marks,weather}-evidence.yml`에 `tests/sugar_evidence.py`, `tests/test_sugar_evidence.py` path trigger 및 Qt 설치 전 `python3 -B candidate/tests/test_sugar_evidence.py`를 반영한다.
5. #1403의 `sugar-historical-revalidation.yml`과 runtime-recovery.yml의 recovery UI `-X faulthandler -v` 진단 변경을 반영한다. 이 진단 추가는 기존 segfault 해결 주장이 아니다.
6. #1433의 `sugar-ime-candidates-evidence.yml`, #1459의 `sugar-disclosure-fold-evidence.yml`을 통합한다. 공통 evidence helper/test 변경 trigger와 계약 사전 검사도 새 workflow에 포함하는 편이 일관적이다.
7. CI coverage 확인 당시 이 작업의 `tests/test_sugar_evidence.py`와 다른 작업의 `tests/test_qml_visual_lookup.py`가 workflow에서 누락되었다. 오케스트레이터의 workflow 통합 후 다시 검사한다.
8. 이 작업은 날씨 제품 코드를 변경하지 않아 Plasma weather mirror 동기화는 필요하지 않다.
9. `tests/qml/tst_theme_colors.qml:161`의 `test_color_specimens_follow_live_text_scale_and_do_not_round_up`가 전체 실행 및 별도 재실행에서 실패했다. 별도 실행 결과 6 passed, 1 failed이며 소유 범위 밖 `AccentPreview`/theme color layout 담당자에게 인계한다.

##### 수정·생성 파일 전체 (77개)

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

## `TEXT-PROPERTY-MEMO` — Wave 5B 통합 검증 (2026-12-09)

#1425와 #1431을 길이별로 결합했다. ASCII/완성형 한글은 기존 독립 경로를 유지한다.
복잡한 입력 256~1023 UTF-16 단위는 스캔마다 1024슬롯/4096바이트의 직접 매핑 캐시를 사용한다.
전체 코드 포인트 태그를 확인하므로 충돌 시 다른 문자의 속성을 재사용하지 않는다.
1024단위 이상은 114개 희소 페이지(속성 데이터 29,184바이트와 페이지 배열)를 최초 한 번 구성한다.
긴 스캔은 페이지의 7개 속성 비트를 직접 읽어 반복 범위 검색과 분류 함수 호출을 없앤다.
이때 별도 4 KiB 캐시는 할당하지 않는다. 페이지는 불변 Unicode 속성만 보존하며 입력 문자열과
클러스터 경계 상태는 보존하지 않는다. 짧은 입력은 기존 분류 경로를 유지한다.

단순히 두 PR을 겹친 구현은 VM 경계 호출 비용과 중복 캐시 때문에 일부 입력에서 느렸다.
통합본은 긴 스캔에서 현재/직전 scalar 속성을 직접 읽되 제어문자 우선순위, GB9c,
GB11의 이전 pictograph, Hangul, RI, 공백·줄·바이트 규칙을 유지한다.
두 PR의 원래 검사에 더해 255/256/257/1023/1024/1025/8192단위의 84개 결정적 혼합 입력을
페이지 없는 참조 스캔과 비교한다. 전체 scalar의 7개 속성 일치 검사도 유지한다.

#### 실제 Qt 6.12.1 비교

WSL Marshmallow, PySide6 QJSEngine, 각 소스를 독립 엔진에서 실행했다.
2회 준비 후 7회 측정 중앙값(ms/scan), 엔진 순서를 번갈아 측정했다.
모든 결과의 다섯 통계가 같음을 비교했다. diverse는 Python→Qt 전달이 불가능한
고립 surrogate만 U+FFFD로 바꾼 50,000개 scalar 입력이다. UI 프레임 시간 측정은 아니다.

| 입력 | 기준 a71d92b | #1425 캐시 | #1431 페이지 | 통합 |
| --- | ---: | ---: | ---: | ---: |
| mixed | 71.49 | 62.33 | 69.41 | 50.61 |
| jamo | 122.10 | 108.01 | 118.53 | 67.39 |
| indic | 125.39 | 114.15 | 114.38 | 63.41 |
| cjk | 102.78 | 86.13 | 94.69 | 62.23 |
| diverse | 77.17 | 87.52 | 75.84 | 42.30 |

Node v24.23.0에서도 두 PR의 benchmark를 같은 기준 소스와 실행했다.
`benchmark_text_properties.js`의 기준→통합 중앙값(ms/3 scans)은
mixed 180.01→39.77, jamo 414.01→123.51, indic 346.69→79.74,
cjk 200.55→71.90, diverse 206.73→69.61이었다.
ASCII는 0.872→0.880으로 측정 오차 범위였다.
`benchmark_text_unicode_pages.js`의 101회 p50은 mixed 0.762→0.321,
emoji 0.505→0.260, diverse 0.491→0.227, 첫 복잡 입력 0.640→0.327ms였다.
합성 입력/호스트 부하에 의존하는 값이며 모든 입력이나 tail latency의 개선을 보장하지 않는다.

재현 명령(저장소 루트, Bash):

```sh
node tests/benchmark_text_properties.js <(git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js)
node tests/benchmark_text_unicode_pages.js <(git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js)
node --test tests/test_text_tools.js tests/test_text_tools_hangul.js tests/test_text_unicode_pages.js
```

아래는 #1425 단독 구현 당시의 원본 측정 기록이다. 현재 통합 구현 설명과 구분한다.

---

### Bounded Unicode property memoization for live text counts

Base a71d92b0f9588771014f91f1316386182dcb86b1. The complex grapheme scanner repeatedly binary-searches immutable Extend and Indic_Consonant ranges. A long complex scan (>=256 UTF-16 units) uses a local 1024-slot Uint32Array (4096 bytes); each slot encodes the full scalar + 1 and two flags. On collision recompute. No string, normalization, boundary context or user data is retained after the scan; small and ASCII/Hangul-only paths remain unchanged. Other Unicode rules and whitespace/byte/line semantics remain unchanged. The diverse case can be slower because there is no locality.

#### Actual V8 comparison
Repository source 00fdb2882c30ac4a9ca99e29609e632ff741a4cb; 3 scans per sample, 5 alternating measured rounds after warmup, milliseconds (Date.now, isolated V8). Fixture is synthetic; no Qt UI timing. All 6 case counts equal, plus 800 randomized mixed strings; two new regression bodies executed in V8 successfully. Raw results:
{
  "ascii": {
    "length": 102000,
    "median": [
      24,
      23
    ],
    "samples": [
      [
        24,
        24,
        23,
        24,
        23
      ],
      [
        24,
        23,
        23,
        23,
        24
      ]
    ]
  },
  "mixed": {
    "length": 108000,
    "median": [
      183,
      146
    ],
    "samples": [
      [
        184,
        184,
        183,
        181,
        183
      ],
      [
        146,
        146,
        146,
        145,
        149
      ]
    ]
  },
  "jamo": {
    "length": 84000,
    "median": [
      464,
      374
    ],
    "samples": [
      [
        474,
        464,
        460,
        465,
        460
      ],
      [
        374,
        375,
        376,
        374,
        374
      ]
    ]
  },
  "indic": {
    "length": 90000,
    "median": [
      484,
      358
    ],
    "samples": [
      [
        460,
        484,
        486,
        478,
        492
      ],
      [
        342,
        358,
        358,
        351,
        365
      ]
    ]
  },
  "cjk": {
    "length": 85000,
    "median": [
      322,
      261
    ],
    "samples": [
      [
        321,
        326,
        324,
        322,
        317
      ],
      [
        261,
        266,
        261,
        259,
        260
      ]
    ]
  },
  "diverse": {
    "length": 96465,
    "median": [
      249,
      262
    ],
    "samples": [
      [
        249,
        246,
        255,
        248,
        250
      ],
      [
        262,
        268,
        273,
        258,
        262
      ]
    ]
  }
}

Reproduce: git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/TextTools.js > /tmp/text-base.js; node tests/benchmark_text_properties.js /tmp/text-base.js; node tests/test_text_tools.js. Full Node/Qt CI pending.
