# 입력 경험 통합 III — 네이티브 펜과 물리 접촉 소유권

2026-12-09 · #1458 → #1512 후속. 기존 HIG와 컴포지터 보안 경계를 유지한다.

## 실제 변경
- Smithay 0.7.0 tablet-v2 global 및 libinput 장치/툴 이벤트 연동. 펜/지우개 등의 장치 유형, hover/proximity, 실제 tip down/up, pressure, tilt, distance, rotation, slider, wheel, side button 전달. 압력으로 down을 추정하지 않고 마우스 클릭을 합성하지 않는다.
- 물리 tool/device 소유권과 stroke/버튼 grab으로 선이 다른 표면에 넘어가지 않도록 한다. 정상 hover에서는 hit-test를 다시 수행. focus 변경 후 현재 축을 다시 전달하고 비유한 값을 차단, 범위 밖 값을 제한한다.
- 장치 제거/세션 중단/잠금/Overview/표면 숨김/파괴 시 버튼 up, tip up, proximity out 및 물리 수명주기 정리. 경계에서 취소된 접촉은 물리 proximity-out 이후 새 입력으로 재개한다.
- 직접 입력의 primary output geometry와 rotation/origin을 사용. nested Winit의 이미 변환된 터치 좌표는 다시 변환하지 않는다.
- libinput touch slot은 장치별 값이므로 장치 ID와 local slot 조합을 충돌 없는 seat slot으로 매핑. 관련 장치의 cancel/removal만 seat stream을 취소하고 살아 있는 다른 접촉은 모두 lift할 때까지 drain. 서로 무관한 unplug는 진행 중인 stream을 끊지 않는다.
- mouse unplug의 synthetic release로 Overview/Snap Assist action이 commit되지 않도록 미리 disarm. DeviceAdded/Removed는 idle activity로 보지 않는다.

## 근거
- [Wayland tablet-v2](https://wayland.app/protocols/tablet-v2): tool type, proximity, tip, axes, frame 및 implicit grab.
- [libinput tablet support](https://wayland.freedesktop.org/libinput/doc/latest/tablet-support.html): pressure와 tip의 분리, 장치 그룹에 기반한 touch arbitration. 하드웨어 그룹을 모르는 compositor가 모든 터치를 차단하지 않는다.
- [Smithay v0.7.0 tablet manager](https://github.com/Smithay/smithay/tree/v0.7.0/src/wayland/tablet_manager), [backend input](https://github.com/Smithay/smithay/tree/v0.7.0/src/backend/input): 실제 API 및 wire event 동작을 대조했다.

## 검증/한계
- Rust 단위 회귀: axis range, finite/half-open bounds, local slot collision, 잘못된 device release, cancel/drain, 144개 접촉 slot 재사용.
- headless 실제 Wayland protocol fixture: tablet proximity, pressure, tilt, tip, duplicate down, button, wrong-device, unplug, no synthetic mouse input; 동일 raw slot의 두 touch device 및 unrelated removal/drain. 테스트 추가는 실행 결과가 아니다.
- 현재 실행 환경에 rustc/cargo/Qt가 없고 기존 로컬 clone DNS 제한으로 전체 build·테스트를 직접 실행하지 못했다. CI 통과 및 실기기 측정 전 draft 유지.
- 펜의 전용 cursor surface 렌더, tablet pad/ring, libinput 미지원 장치의 palm detection, 사용자 지정 pressure curve, device→output 설정, 동시 익명 tool descriptor 충돌, application-specific brush/hover UX, controller adapter는 별도 구현 필요. 잠금/Overview에서는 이번 tablet 입력을 보수적으로 차단한다. 전용 펜 cursor나 모든 앱의 필압을 실측 완료했다고 주장하지 않는다.
- Smithay 0.7 tablet handle lifetime/late-binding 및 실제 device unplug의 protocol removal semantics는 물리 장비와 client protocol integration으로 추가 확인해야 한다.

자체 리뷰 보강: signed wire ID와 anonymous slot 간 alias 방지, 활성 접촉 개수로 slot 탐색 상한 설정, pointer unplug 시 strip reorder preview 폐기, 움직이거나 크기가 변경된 root geometry의 held pen stroke 취소. 새 단위/통합 회귀는 아직 Rust에서 실행하지 못했다.
