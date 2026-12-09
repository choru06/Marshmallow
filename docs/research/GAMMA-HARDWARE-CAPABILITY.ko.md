# Gamma control: 실제 CRTC ramp 크기와 하드웨어 실패 전달

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 이전 handler는 등록되지 않은 output에 256을 기본값으로 보내고 hardware 크기를 2..4096으로 clamp했습니다. Winit/순수 headless에는 실제 감마 경로가 없지만 gamma_size를 보내며, secondary CRTC의 크기는 초기화에서 누락됩니다. 하드웨어 적용 실패는 log만 남겨 client는 성공으로 오인할 수 있습니다.

실제 mapped Output과 backend identity에서 매 acquire 시 ramp 크기를 조회, 중복 이름/미지원/상한 외 크기 거부. 정확한 크기만 전달, 크기 변경은 기존 controller 실패 및 reset. apply_pending_gamma에서도 현재 hardware 크기를 재검증하고 실패 시 owner를 failed로 retire하며 한 번의 identity reset을 예약; reset 실패 시 무한 재시도 없음. 백엔드가 없는 경우 no-op 성공 제거. 기존 최대 할당/권한/exclusive 계약 유지. [wlr gamma protocol](https://wayland.app/protocols/wlr-gamma-control-unstable-v1)의 unsupported/failed 계약. #1681 FD 읽기와 독립이나 동일 파일의 일부 import/constant hunk 인접하므로 통합 시 두 변경 유지. VT 재개 때의 원래 calibration 복원과 실제 driver gamma 동작은 별도 검증이 필요합니다.

Rust unit tests: unsupported 4종, 정확 크기 4종, 기존 owner size 변경/실패/reset 1회/다른 output 격리. Rust compiler/DRM 미실행.

## Wave 9 통합 검증

Wave 3의 `focus_ring_paint`, `super_tap_armed`, `input_reloader`, `reapply_input_config()`와 `add_extra_outputs()`의 `output_config::apply_output_configs(self)` 호출을 그대로 보존했습니다. 기존 gamma FD의 positional read 및 스트림 거부도 유지했습니다.

WSL에서 `CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-comp3`, `RUSTFLAGS="-D warnings"`로 지정된 gamma_control 단위 검사 13개가 통과했습니다. 미등록 출력 거부 회귀 검사는 변경 전 실패, 변경 후 통과를 확인했습니다. 위 원본 PR의 "Rust compiler/DRM 미실행" 기록과 구분하며 실제 DRM/CRTC 적용은 아직 검증하지 않았습니다.

전체 검사에서 `compositor/tests/prototype_protocols.rs::wlr_gamma_control_enforces_exclusivity_and_resets_on_disconnect`는 882행의 `gamma_size advertised`에서 실패했습니다. 순수 headless에는 감마 하드웨어가 없으므로 `failed`를 받고 크기를 받지 않는 계약으로 테스트를 갱신해야 합니다. 배타 소유권·disconnect reset의 프로토콜 검사는 감마 지원 백엔드가 있는 별도 fixture에서 검증해야 합니다. 해당 테스트 파일은 이번 작업의 소유 범위 밖이므로 수정하지 않았습니다.

MSRV 검증: 같은 WSL 환경과 `RUSTFLAGS="-D warnings"`로 `cargo +1.80.1 build --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor`가 통과했습니다. 전체 컴포지터 검사는 1088개 통과, 4개 실패, 22개 생략입니다. 실패는 위 감마 프로토콜 검사, `wlr_output_power_toggles_dpms_and_broadcasts`, `continuous_strip_reveals_wide_focused_tile_and_preserves_partially_visible_neighbor`, `viewport_clips_oversized_current_page_buffer_to_its_assigned_cell`이며 해당 통합 테스트 파일들은 수정하지 않았습니다.
