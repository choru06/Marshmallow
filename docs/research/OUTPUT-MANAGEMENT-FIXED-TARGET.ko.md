# 출력 관리 Test/Apply의 실제 backend 계약

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 기존 신규 output-management handler는 mode/enable을 Smithay Output/Space에만 변경하고 succeeded를 보냅니다. Headless render target(Pixman image/GLES buffer/direct KMS framebuffer)은 초기 할당된 크기를 사용하고 winit은 host resize가 target을 정합니다. FramePacer도 초기 refresh를 사용합니다. secondary unmap은 scanout을 해제하지 않으며 render_virtual은 해당 output의 lock/dirty를 계속 처리합니다. 논리 state만 변경하면 실제 mode/enable과 어긋나며 렌더/lock 실패를 초래할 수 있습니다.

[wlr output management protocol](https://wayland.app/protocols/wlr-output-management-unstable-v1)의 Test/Apply 응답 계약에 따라 공통 preflight를 추가. 현재 구현에서 지원되는 논리 position/scale/transform과 기존 mode 명시(동일 mode, custom refresh 0 포함)는 보존. 실제 backend 재할당/DRM modeset/blank가 필요한 전환은 어떠한 mutation 전에 failed. 기본 validation의 geometry/serial/전체 head 규칙은 유지. 향후 backend transaction이 구현되면 이 guard를 그 capability/preflight로 대체해야 합니다. 실제 mode switching 구현이 아니라 허위 성공과 화면 손상 방지입니다.

Rust regression: advertised/custom mode, refresh wildcard, enable/disable, 논리 32개 조합. 실제 Rust/Wayland/DRM은 현재 환경에서 미실행.
