# 입력 경험 통합 II — 실제 앱 제스처 전달과 읽기/편집 연속성

2026-12-09 · 선행 PR #1458 위에 쌓는 후속 변경. Linux/Wayland 독립 세션 우선. 기존 터치 타깃, HIG, 모션 및 포커스 정책 유지.

## 발견과 설계

1. 기존 dispatcher는 touchpad의 swipe를 viewport 전용으로만 처리하고 pinch/hold를 무시했다. 예약되지 않은 swipe도 소실되었다. 실제 앱 확대·회전·스크롤 중단에 필요한 [Wayland pointer-gestures](https://wayland.app/protocols/pointer-gestures-unstable-v1) 이벤트를 Smithay 0.7.0의 [pointer handle](https://github.com/Smithay/smithay/blob/v0.7.0/src/input/pointer/mod.rs), [protocol state](https://github.com/Smithay/smithay/blob/v0.7.0/src/wayland/pointer_gestures.rs)로 전달한다. 3-finger viewport 예약이 성공하면 해당 스트림은 끝까지 compositor 소유. pinch의 scale은 절대 배율, rotation과 이동은 이전 이벤트 대비 값이다. hold는 [libinput](https://wayland.freedesktop.org/libinput/doc/latest/gestures.html)의 취소 가능한 의미 이벤트이며 클릭을 합성하지 않는다.
2. 한 seat에 한 gesture만 소유한다. device ID, gesture kind, WlSurface, 마지막 pointer enter serial을 기록. 다른 장치/종류의 이벤트, focus leave/reenter, grab, lock, overview, assist, touch contact, device removal 및 세션 중단을 분리한다. Smithay의 pointer leave 취소를 존중하고 새로운 client에 terminal event를 보내지 않는다. 정상 종료는 정확히 한 번. 입력의 비유한 값 및 wl_fixed 표현 범위를 벗어나는 샘플은 취소한다. 별도 권한, 전역 키 주입, 앱 변경이 없다.
3. Overview의 0.75+0.50 fractional wheel 잔량이 서로 다른 마우스/터치패드에서 하나의 이동이 되는 문제를 device owner에 묶어 해결한다. 제거한 장치의 잔량만 폐기. v120가 한 축에만 있는 backend의 나머지 연속 스크롤을 잃지 않도록 축마다 변환. 앱으로 가는 axis 값은 유한/유효 범위만 통과시킨다. 진단 영역은 angle과 pixel 값이 다를 때 pixel을 우선하여 정밀 터치패드의 실제 방향을 표시한다.
4. 수동 스크롤 후 같은 TextInput/TextEdit를 편집해도 화면 밖에 남는 문제와, 긴 editor의 상단으로 매번 이동하는 문제를 해결한다. 새 focus는 기존 visibleBounds, 명시적 편집은 변환/clip을 적용한 실제 cursorRectangle을 reveal한다. scroll ownership은 사용자가 다시 편집할 때만 되돌아오며, 프로그램이 text/caret만 변경하면 수동 스크롤을 덮어쓰지 않는다. [Qt TextEdit](https://doc.qt.io/qt-6/qml-qtquick-textedit.html)의 textEdited(Qt 6.9+)는 기존 Qt 6.10/6.12 프로젝트 범위 안이다.

## 검증

- 커밋된 FocusGeometry.js/InputCheckLogic.js와 3개 JS 테스트 파일의 콜백 18개를 V8에서 최소 Node API 대역으로 실제 실행. 기존 clipping·focus reveal·고정 입력 점검 및 신규 caret clipping/precision 방향 회귀 통과. 전체 Node runner는 미실행.
- Rust: headless TestServer + 실제 Wayland client protocol 객체를 사용하는 pinch/swipe/hold begin/update/end, wrong-device, removal, focus change, focus reentry, invalid samples, host recovery 및 Overview fractional isolation 테스트 추가. Cargo 미설치로 실행하지 못함.
- Qt Quick: 같은 editor에서 수동 scroll 후 실제 keyClick으로 cursorRectangle이 다시 viewport에 들어오는 테스트 추가. Qt runtime 미설치로 미실행.
- clone DNS 실패; GitHub API의 고정 commit으로 작업. 전체 CI와 실기기 검증을 병합 전 요구. 기존 선행 PR을 먼저 검토/병합하고 이 브랜치의 base를 main으로 바꿀 것.

## 다음 검증 게이트

실제 터치패드에서 앱의 pinch scale/rotation, hold-to-stop, 시스템 3-finger swipe 충돌, 여러 장치 교대, lock/unlock과 pointer capture를 확인한다. Krita/Blender/브라우저의 실제 적용 여부는 각 앱 및 toolkit의 protocol 지원에 의존한다. 실제 latency·gesture accuracy·접근성 합격 수치 없음. tablet-v2 및 controller 입력 어댑터는 이 PR의 범위가 아니다.
