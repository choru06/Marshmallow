# 외부 창 관리 프로토콜의 출력 멤버십

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 wlr-foreign-toplevel-management는 visible stack window 전부를 primary output에만 연결합니다. 다중 출력에서 보조 화면에 배치된 창도 primary로 보고되며 spanning window, parked viewport cell의 출력 멤버십도 잘못됩니다. [protocol](https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1)과 [Smithay 0.7 Space](https://docs.rs/smithay/0.7.0/smithay/desktop/space/struct.Space.html) 기준.

실제 committed surface bbox와 output geometry의 양의 면적 교차, viewport cell clip을 교차합니다. 출력 경계에 닿기만 한 경우 제외. 현재 viewport 애니메이션, Overview thumbnail, occlusion, DPMS 상태가 논리 배치를 변경했다고 보고하지 않음. hidden/minimized/workspace unmap 제외. 클라이언트별 wl_output resource로 변환하여 기존 selective done 및 leave/enter 순서 유지. subscriber가 없으면 snapshot 생성 생략. #1705 창-workspace 멤버십 권한, #1683 mode 전환과 별도.

Rust pure 교차 9 cases, TestServer 실제 mapped window의 primary/secondary/span/edge/offscreen/minimize, 기존 black-box protocol에 output enter/leave/restore assertions 추가. Rust compiler/실제 compositor 실행 환경이 없어 미실행. 실제 다중 출력 dock/panel 검증 및 main 통합 CI 필요. 출력별 power 정책 및 전면 fullscreen occlusion의 새 의미는 도입하지 않습니다.
