# group-control CLI: bounded Wayland sync

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 queue.roundtrip은 연결 뒤 registry와 요청 reply를 각각 무기한 기다릴 수 있다. [wayland-client EventQueue](https://docs.rs/wayland-client/0.31/wayland_client/struct.EventQueue.html), [ReadEventsGuard](https://docs.rs/wayland-client/0.31/wayland_client/backend/struct.ReadEventsGuard.html) 계약과 저장소 drm_lease.rs 및 tests/headless/idle_frames.rs의 poll 관례를 재사용하여 explicit wl_display.sync + prepare_read/poll을 도입한다. 연결 성공 이후 두 단계가 공유하는 5초 monotonic deadline, EINTR 시 남은 시간 재계산, HUP/ERR/flush failure fail closed. mutation은 단 한 번 전송하며 timeout은 성공/실패의 확정 증거가 아니므로 자동 재시도 없음. 기존 control-unavailable JSON, version 검증, display/env 제약 및 권한 계약 유지. 새로운 의존성 없음.

범위: Connection::connect_to_env의 socket connect 자체는 기존 구현 그대로이며 backlog가 가득 찬 상황의 connect timeout까지 보장하지 않는다. dispatch_pending의 한 호출 내부를 preempt하지도 않는다. Rust test는 실제 UnixStream pair의 silent peer, 실제 wl_callback done + 두 번째 silent callback, disconnect를 사용. 컴파일 환경 부재로 미실행. Linux poll/Unix socketpair smoke 별도 수행 예정/기록은 PR comment 참조. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_control_client::tests
```
