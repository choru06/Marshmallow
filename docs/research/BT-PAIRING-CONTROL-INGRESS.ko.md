# Bluetooth 페어링 control 경로의 관측 분리

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. `serve`는 모든 요청 뒤 worker.refresh()를 await한다. 이 read는 unique owner 및 GetManagedObjects를 조회하며 4초 deadline이다. pairing flow는 같은 select loop에서 poll되므로 Pair 설치 직후, Confirm/Cancel 및 busy 응답 시에도 전체 조회 동안 진행하지 못한다. discovery는 active pairing 전에 이미 종료되며 모든 다른 대상 작업은 busy다.

- Pair의 fresh managed_objects 대상 검증과 owner/adapter/agent 체크, Pair/CancelPairing/RemoveDevice 등의 실제 쓰기 및 retry 정책은 변경하지 않는다.
- flow가 active일 때 control state와 ack를 먼저 publish하고 전체 장치 목록 조회를 생략한다. 주변 목록의 관측은 pairing 완료 시 한 번 다시 읽고 결과 publication 이전에 갱신한다. 진행 중 주변 목록은 읽기 전용이며 쓰기 권한으로 사용하지 않는다. flow가 없는 기존 discovery/remove/error 경로 그대로.
- 실제 private dbus fixture: discovery 종료 후 Pair에는 fresh authority 조회 1개만(기존 2개), active flow의 busy/confirm에 인위적 1초 GetManagedObjects 응답 지연을 부여해 500ms 안에 각각 ack, 완료 뒤 fresh read 1개 및 성공한 장치가 nearby에서 제거되는지 검증. 기존 private pairing failure/timeout/cancel/agent tests 유지.
- 기존 runtime-recovery의 private_bus_ ignored test 집합에 자동 포함. 재현: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_pairing_control_does_not_wait_for_object_snapshot -- --ignored --nocapture`.
- 작성 시점 로컬 Rust 부재; 실행 검증은 CI 전 미완료. 실제 Bluetooth hardware, 전력/CPU/latency profile 아님. 4초는 기존 읽기 제한이지 실측 개선폭이 아니다.
