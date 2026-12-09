# 창 명령과 장치 명령의 수신 경로 분리

## 근거 및 범위
기준 main: `8c1df618aee53ad01af8330087ff28e29db6db86`.
`src/main.rs`의 단일 stdin 스레드는 창 명령의 동기 `session_action_reply`가 끝날 때까지 다음 줄을 읽지 않는다. Hyprland IPC 하나는 최대 3초이고, 창 작업의 fresh snapshot에는 여러 요청이 포함된다. 최대 16개 창 닫기에는 매 후속 대상 재검증도 있다. 이미 별도 장치/페어링 작업자가 있어도 수신 자체가 막힌다. QML은 동시에 한 창 명령만 허용하므로 추가 창 명령은 대기열에 쌓지 않고 명시적으로 busy 응답한다. 장치/페어링의 기존 만료, 큐, 응답 형식과 세션·대상 검증은 유지한다. stdout 직렬화는 기존 emit이 맡는다. 새 외부 의존성, 프로세스, 폴링은 없다. 인터랙티브 데몬에 대기 중인 스레드 하나가 추가된다.

## 검증
- `cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml`
- `node --test tests/test_standalone_logic.js`
- `window_ingress` 통합 테스트는 실제 데몬과 임시 Unix 소켓의 Hyprland 대역을 사용한다. 창 검증을 의도적으로 멈춘 동안 밝기 및 페어링 응답, 추가 창 명령 거부, 명령이 아직 실행되지 않았음을 확인하고 해제 후 정상 실행과 이전 세션 거절, 슬롯 재사용을 확인한다. 장치 미사용 모드의 unavailable 응답으로 수신 격리만 검증하며 실제 장치 성공을 주장하지 않는다.
- 동일한 조건의 비교: 깨끗한 두 worktree에서 같은 Rust 도구 체인과 빌드 프로필로 데몬을 빌드한다. 기준 바이너리를 절대 경로로 지정하고 후보에서 다음을 실행한다.

```sh
cargo build --locked --manifest-path /path/to/baseline/companion-shell/standalone/rust/Cargo.toml
MM_BASELINE_DAEMON=/path/to/baseline/companion-shell/standalone/rust/target/debug/marshmallow-daemon \
  cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml \
  --test window_ingress compare_real_daemon_ingress -- --ignored --nocapture
```

두 데몬 각각 5회, 순서를 번갈아 같은 1초 지연으로 밝기 응답까지의 시간(원자료·중앙값·최대)을 비교한다. 사용자 요청의 실제 하드웨어 지연, 시스템 호출, PSS, Qt 프레임은 별도 측정이 필요하다. 이 변경을 작성한 환경은 Git clone DNS 접근과 Rust 도구 체인이 없어 실행 수치 또는 테스트 통과를 기록하지 않는다. CI 실행 결과 확인 전 병합하지 않는다.
