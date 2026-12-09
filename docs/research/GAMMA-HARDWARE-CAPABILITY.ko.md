# Gamma control: 실제 CRTC ramp 크기와 하드웨어 실패 전달

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 이전 handler는 등록되지 않은 output에 256을 기본값으로 보내고 hardware 크기를 2..4096으로 clamp했습니다. Winit/순수 headless에는 실제 감마 경로가 없지만 gamma_size를 보내며, secondary CRTC의 크기는 초기화에서 누락됩니다. 하드웨어 적용 실패는 log만 남겨 client는 성공으로 오인할 수 있습니다.

실제 mapped Output과 backend identity에서 매 acquire 시 ramp 크기를 조회, 중복 이름/미지원/상한 외 크기 거부. 정확한 크기만 전달, 크기 변경은 기존 controller 실패 및 reset. apply_pending_gamma에서도 현재 hardware 크기를 재검증하고 실패 시 owner를 failed로 retire하며 한 번의 identity reset을 예약; reset 실패 시 무한 재시도 없음. 백엔드가 없는 경우 no-op 성공 제거. 기존 최대 할당/권한/exclusive 계약 유지. [wlr gamma protocol](https://wayland.app/protocols/wlr-gamma-control-unstable-v1)의 unsupported/failed 계약. #1681 FD 읽기와 독립이나 동일 파일의 일부 import/constant hunk 인접하므로 통합 시 두 변경 유지. VT 재개 때의 원래 calibration 복원과 실제 driver gamma 동작은 별도 검증이 필요합니다.

Rust unit tests: unsupported 4종, 정확 크기 4종, 기존 owner size 변경/실패/reset 1회/다른 output 격리. Rust compiler/DRM 미실행.
