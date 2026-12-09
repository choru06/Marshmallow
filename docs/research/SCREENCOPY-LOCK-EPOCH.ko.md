# Screencopy 광고 및 잠금 세대 경계

기준 main 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. [wlr-screencopy protocol](https://wayland.app/protocols/wlr-screencopy-unstable-v1)은 frame별 SHM buffer event를 한 번 보내도록 정의합니다. 기존 구현은 ARGB와 XRGB를 두 번 광고해 v1~v3 클라이언트가 버퍼 할당·copy를 중복 처리할 수 있습니다. 원래 첫 광고인 ARGB8888만 발행하여 wire 계약을 맞춥니다. 기존 converter의 XRGB 지원은 호환성을 위해 유지합니다.

lock handler는 기존 lock_epoch를 lock/unlock마다 갱신합니다. frame 준비 시 이를 고정하고 copy 전 및 readback 후 재검사합니다. lock/unlock 사이에 보류된 요청은 실패하고 공유 메모리를 수정하지 않으며 quota는 기존 single-use take로 반환됩니다. 신규 요청은 정상 작동. trusted-client 제한 및 이미 완료된 캡처의 권한은 그대로입니다. 별도 capture cache나 protocol 확장은 없습니다.

실제 headless prototype protocol 회귀: v3 SHM event 1회, lock 전 frame 생성 → lock/confirm → unlock → stale copy 실패 및 sentinel SHM 전체 보존 → fresh copy 성공. Rust/Wayland runtime 부재로 미실행. v1/v2 및 실제 grim/portal/다중 출력 검증도 필요합니다.
