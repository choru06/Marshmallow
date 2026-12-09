# 입력 연속성 II — 정밀 스크롤, 포커스, 펜 진단 (2026-12-09)

기반: #1458의 물리 입력 수명주기 수정. 이 후속 변경은 이전 PR을 base로 하며 독립 세션 compositor와 기존 Qt 셸/Kit를 재사용한다.

## 발견한 실제 결함과 해결

- Overview의 fractional remainder가 같은 discrete 분류의 다른 장치, source 또는 axis에서 재사용되면 의도하지 않은 한 단계 이동을 일으킬 수 있었다. device/source/axis/target을 경계로 remainder를 초기화하고 해당 장치 분리 때만 폐기한다.
- Wayland scroll frame에서 기존 코드는 backend가 제공한 physical relative direction을 잃고, 일부 wheel의 유효 v120이 amount=0일 때 사라졌다. source별 pixel/v120/explicit finger stop을 분리하고 비유한 값/범위 밖 wire 값을 차단하며 의미 없는 frame은 전달하지 않는다. client 스크롤 가속이나 natural scroll 방향을 다시 적용하지 않는다.
- ToolPage는 focus 자체와 content 크기만 관찰했다. FocusScrollView와 동일한 active focus ancestry 정책을 재사용하여 이동/크기/회전/scale/clip 변경 시 표시된 focus를 노출한다. 명시적으로 스크롤한 동안에는 geometry 변경에 의한 강제 복귀를 하지 않는다.
- ShortcutsWidget에서 Page Up/Down이 이제 현재 page slot을 유지하여 이동하고, 마지막 불완전 페이지에서는 가장 가까운 유효 slot으로 간다. 좌우 RTL 및 기존 방향 탐색은 유지한다.
- 셸 TouchButton 및 native Kit에서 Qt semantic Select를 Return/Enter와 같은 활성화 계약으로 처리하고 auto-repeat는 실행하지 않는다. 이것은 키 매핑 호환성 개선이며 물리 게임패드 드라이버나 권한이 필요한 adapter를 구현한 것은 아니다.
- 입력 점검 카드에 local stylus/airbrush 전용 hover/contact와 실시간 pressure 및 위치 표시를 추가했다. 테스트를 시작한 상태에서만 동작하며 결과 요약에 좌표, tool ID, pressure를 포함하지 않는다. 값 0은 필압 지원/고장을 판정하는 근거가 아니며 tilt/palm rejection은 이 UI로 판정하지 않는다.
- 입력 점검의 wheel 방향은 Qt pixel delta가 유효한 이동을 나타낼 때 해당 축에서 angle delta보다 우선한다.

## 공개 기술 근거

[libinput scrolling](https://wayland.freedesktop.org/libinput/doc/latest/scrolling), [v120 wheel API](https://wayland.freedesktop.org/libinput/doc/latest/wheel-api.html), [Wayland wl_pointer](https://wayland.app/protocols/wayland), [Smithay 0.7 AxisFrame](https://smithay.github.io/smithay/smithay/input/pointer/struct.AxisFrame.html), [Qt PointHandler](https://doc.qt.io/qt-6/qml-qtquick-pointhandler.html), [Qt HoverHandler](https://doc.qt.io/qt-6/qml-qtquick-hoverhandler.html), [Qt handlerPoint](https://doc.qt.io/qt-6/qml-qtquick-handlerpoint.html).

## 검증 및 제한

신규 JS 회귀 테스트 5개: 99,840개 페이지 이동/RTL 조합, focus ancestry, precision wheel, 1,001개 유효 필압 샘플 및 잘못된 값, 48개 의미 키/modifier/활성/repeat 조합. V8에서 실제 소스와 테스트 콜백 실행(최소 Node API 대역); 실제 Node runner 전체 실행이나 물리 입력 지연 측정은 아니다.

Rust axis payload 및 remainder isolation 테스트, Qt Quick ToolPage focus reveal 테스트 추가. 로컬 clone DNS 제한, Rust/Qt runtime 부재로 빌드/통합 실행 미완료. CI와 실기기 검증이 병합 전 필요하다. 펜 tablet-v2 compositor delivery, controller adapter, app-facing pinch/hold, per-device touch ownership은 여전히 별도 구현이 필요하다. 성능 개선율 및 세계 최고 수준의 UX를 실측으로 입증했다고 주장하지 않는다.

## Wave 5B 통합 검증 (2026-12-09)

위 기록은 개별 PR 작성 당시의 상태다. 통합 기준 HEAD는 `33069428`이며, #1386의 merge-base는 `8c1df618`, 나머지 담당 PR의 merge-base는 `a71d92b0`이다. 각 기준부터 해당 원격 브랜치까지의 diff를 비교했다.

- #1471에 포함된 #1458을 중복 적용하지 않고, 장치 제거·host recovery·정밀 축 전달·잔여량 격리·포커스·펜 진단·의미 키 처리를 함께 유지했다.
- #1428의 시간 기반 EMA와 동일 timestamp 정지/반전 취소를 결합했다. 두 PR의 Rust 회귀를 모두 보존했다.
- #1441의 `overview_entries()` 단일 순회와 #1444의 대표 marker 후보 가지치기·빈 검색 비용 절감·최대 8개 페이지 정렬을 함께 적용했다. 숨김 창 수, 대표 창 fallback, 전체 정렬과 동일한 페이지 결과의 회귀를 보존했다.
- #1386 ToolPage 접촉 잠금과 #1471의 조상 geometry 관찰을 결합했다. #1470의 실제 수평 가용 영역 및 외부 포커스 제외, #1475의 마지막 접촉 해제 시 reset 우선 처리·수동 스크롤 취소·숨김 timer 정리를 유지했다. 포커스 변경 처리에서는 갱신 전 `focusPath` binding을 읽는 순서 의존을 피하도록 현재 포커스의 조상을 직접 확인한다.
- native-session이 호출하는 `on_pointer_button`을 `pub(crate)`로 수정했다. #1471의 사용되지 않는 `scroll_overview` 테스트용 래퍼는 제거했다. lint 억제와 MSRV 상향은 추가하지 않았다.

WSL `Marshmallow`, Qt 6.12.1 offscreen/software, 기존 Quickshell 대역으로 확인했다. 모든 Cargo 호출의 target은 stable `/mnt/d/_Dev/.marshmallow-cargo-target`, MSRV `/mnt/d/_Dev/.marshmallow-cargo-target-msrv`를 사용했다.

| 검사 | 결과 |
| --- | --- |
| compositor `cargo test --locked`, `RUSTFLAGS="-D warnings"` | 902 passed, 0 failed, 기존 ignored 17개 |
| native-session 바이너리 단위 검사, `-D warnings` | 853 passed, 0 failed, 기존 ignored 1개; 기본 검사와 중복되는 항목 포함 |
| stable `cargo build --locked --features native-session`, `-D warnings` | 성공, private-method 오류 없음 |
| Rust 1.80.1 기본 및 native-session `cargo build --locked`, `-D warnings` | 각각 성공 |
| 담당 Node 5개 파일 | 20 passed, 0 failed |
| Qt `focus_scroll` / `gestures` / `pointer_pull` / `tool_contact` | 34 / 34 / 11 / 6 passed, 0 failed, QML 경고 0건 |
| 합성 QTabletEvent로 실제 InputCheckCard 확인 | 호버→접촉→필압 70%→80%→해제 확인 |
| Python 3.9 grammar 검사 | 통과; Python 소스 수정 없음 |

공유 작업 트리 전체 Node 검사 시점에는 1,124 passed / 12 failed였다. 담당 밖 `test_app_lab_transport.js` 8개, `test_profile_launch_queue.js` 2개, `test_pairing_recovery.js` 1개, `test_timer_pause_clock.js` 1개 실패는 수정 권한 밖이므로 남겼다. CI coverage는 `tests/test_qml_visual_lookup.py`, `tests/test_sugar_evidence.py` workflow 등록 누락으로 1 passed / 1 failed였다. 본 작업의 새 JS 파일은 기존 `node --test tests/test_*.js`, 새 QML suite는 기존 자동 탐색으로 실행된다. `.github/workflows/*`와 Plasma mirror는 수정하지 않았다.

전체 QML 검사에서는 담당 밖 `SessionExtras::test_ime_opt_in_selection_and_stale_reply`의 `JSON.parse(worker.writes[0])`가 실패했다 (`tst_session_extras.qml:785`). 공유 작업의 `ImeState.send`에 추가된 네 번째 `expectedSession` 인자를 이 기존 테스트가 전달하지 않아 요청이 거부된다. 관련 테스트를 고칠 때는 현재 `ime.lookupSession`을 전달해야 하며, 제품의 세션 소유권 검사를 완화해서는 안 된다. 해당 파일은 이 작업의 수정 허용 범위 밖이다.

전체 QML 실행은 101 suite를 발견했고, 실제 실행 통과 98개 / 실패 2개 / 건너뜀 1개였다. 실행기의 `99 passed / 2 failed` 집계에는 Qt Virtual Keyboard 미설치로 건너뛴 `ime_composition` 1개가 포함된다. QML 경고는 0건이다. 두 실패는 위 `session_extras`와 담당 밖 `ThemeColorStudio::test_color_specimens_follow_live_text_scale_and_do_not_round_up` (`tst_theme_colors.qml:161`, 배율 변경 후 `minimumReadWidth` 증가 기대)다. 따라서 담당 검증과 별개로 공유 트리 전체 GREEN은 달성하지 못했다.

`theme_colors`는 같은 원본 테스트용 imports를 사용한 격리 비교에서도 후보와 HEAD의 `FocusScrollView.qml`·`FocusGeometry.js` 모두 같은 161행 기대에서 실패했다. 이번 포커스 통합의 회귀로 확인되지는 않았으며, 해당 테스트와 글자 측정 환경을 담당자가 조사해야 한다.

이 검증은 물리 펜/터치패드, DRM/VT 전환, 실기기 latency 측정을 대신하지 않는다.

### 변경 파일

- 수정 19개: `apps/native/qml/Marshmallow/Kit/MallowKeys.js`; `companion-shell/`의 `FocusGeometry.js`, `FocusScrollView.qml`, `InputCheckCard.qml`, `InputCheckLogic.js`, `ShortcutsNavigation.js`, `ShortcutsWidget.qml`, `SwipeGesture.qml`, `ToolPage.qml`, `TouchButton.qml`, `gesture.js`; `compositor/src/`의 `desktop_catalog.rs`, `input.rs`, `input/touch_tests.rs`, `native_session.rs`, `overview.rs`, `wm/gesture.rs`; `tests/qml/tst_focus_scroll.qml`, `tests/test_focus_geometry.js`.
- 신규 11개: `docs/research/`의 `DESKTOP-CATALOG-PAGE-COST.ko.md`, `INPUT-CONTINUITY-II.ko.md`, `INPUT-LIFECYCLE-AND-MULTIMODAL-UX.ko.md`, `SUGAR-CONTACT.ko.md`, `SUGAR-SCROLL-RESET.ko.md`, `VIEWPORT-GESTURE-TIME-CONSISTENCY.ko.md`; `tests/qml/tst_tool_contact.qml`, `tests/test_focus_scroll_reset.js`, `tests/test_input_continuity.js`, `tests/test_input_velocity.js`, `tests/test_tool_contact.js`.
