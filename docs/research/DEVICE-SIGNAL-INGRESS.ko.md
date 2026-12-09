# 장치 관측 이벤트의 불필요한 D-Bus 전달 및 재조회 제거

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존 장치 작업자는 시스템 버스의 모든 NameOwnerChanged를 128개 용량 큐에서 수신한 뒤 다섯 이름만 사용한다. 관련 없는 클라이언트 churn도 메시지 전달·역직렬화·select wakeup을 발생시킨다. 다섯 이름을 bus-side arg0 match로 한정하고 병렬 등록한다. 어느 stream 종료도 기존처럼 전체 관측 재연결로 이어진다. 장치 조회/쓰기의 unique owner 확인 및 invalidation은 그대로다. BlueZ는 미페어링 Device1의 명시적인 추가 및 무관한 프로필 interface 추가/제거만 생략한다. Paired 변화, 기존 Device1 제거, adapter/agent/battery, 불명확한 구조는 보수적으로 새 조회한다. 기존 BlueZ 페어링 worker 및 discovery 동작은 변경하지 않는다.

검사:
- 일반 Rust 회귀: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml`
- 실제 private dbus-daemon: `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml private_bus_owner_filter_excludes_unrelated_name_churn -- --ignored --nocapture`
- 같은 private bus에서 기존 broad stream과 신규 exact stream을 함께 등록하여 관련 없는 소유권 128번 획득/해제(256 signals) 전달 수 비교. 목표 broad 256, exact 0; 다섯 이름의 획득/해제 모두 수신 확인. 별개 하드웨어 절전 또는 CPU 실측은 아니다.
- runtime-recovery.yml의 기존 private_bus_ 검사에 자동 포함된다. 로컬 Rust 환경 없음; 작성 시점 미실행.
