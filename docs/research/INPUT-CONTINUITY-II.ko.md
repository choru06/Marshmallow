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
