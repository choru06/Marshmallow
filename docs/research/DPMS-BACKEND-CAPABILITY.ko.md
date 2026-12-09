# DPMS: backend power confirmation 이전 허위 Off 및 렌더 정지 방지

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 신규 output-power SetMode는 logical HashMap만 변경하고 Off event를 보냅니다. 실제 backend는 connector/CRTC power commit을 하지 않으며 primary render_frame이 early return해서 마지막 framebuffer를 그대로 보여 줍니다. secondary는 해당 상태를 보지도 않고, wake_all은 production input 경로에 연결되지 않았습니다. 화면이 실제로 꺼지지 않고 조작 불가능하게 보일 수 있습니다.

현재 backend capability를 명시하고 지원되지 않은 경우 global을 광고하지 않음. handler bind/mutation에 같은 방어, render_frame에서 phantom Off early-return 제거. 권한을 넓히거나 가짜 DPMS를 소프트웨어 blank로 대체하지 않습니다. 실제 CRTC power transaction, pending flip/watchdog, lock protection, resume/wake ownership을 구현할 때에만 capability를 활성화해야 합니다. [wlr output power protocol](https://wayland.app/protocols/wlr-output-power-management-unstable-v1). 이 PR은 지원되지 않는 기능을 fail-closed로 표시하는 안전 복구이며 실제 DPMS 구현이 아닙니다.

TestServer trusted registry regression 및 stale internal flag render 경로 검사 추가. Rust/실기기 미실행.
