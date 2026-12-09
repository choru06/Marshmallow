# Rust 데몬 JSON 출력의 복제·메모리 경계

기준: [8c1df618](https://github.com/choru06/Marshmallow/commit/8c1df618aee53ad01af8330087ff28e29db6db86).

## 관찰 및 선택

창 이벤트의 공통 출력 경로에서 기존 `main.rs`는 dedup에 사용되는 전체 `Value`를 복제한 뒤 sessionEpoch를 넣고 `to_vec`으로 직렬화했다. 8 MiB 검사도 직렬화 이후였다. 창 목록이 크거나 이스케이프가 많은 경우 추가 전체 트리 및 제한을 초과하는 출력 버퍼가 생긴다. 이는 소스에서 확인한 비용이며 실제 세션의 최상위 병목이라는 프로파일 증거는 없다.

새 경로는 원래 스냅샷을 빌려 epoch만 덮어쓰는 SerializeMap 투영을 사용한다. 모든 데몬 레코드는 제한을 적용하는 writer에서 먼저 완성하고, 기존 stdout 잠금/한 줄/flush 및 epoch 활성화 순서를 유지한다. 256 KiB 이하의 창 출력 버퍼는 연결 내에서 재사용하며 그보다 큰 용량은 출력 뒤 해제한다. 재연결 시에는 버퍼를 폐기한다. 백엔드 조회, dedup, JSON 스키마, 액션 검증은 변경하지 않는다. JSON 객체 키 순서는 계약이 아니다. 입력 스냅샷 자체의 메모리나 stdout 대기 시간에 대한 제한은 아니다.

## 검증 명령

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml
cargo test --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml paired_window_encoding_benchmark -- --ignored --nocapture
```

벤치마크는 기존 clone + to_vec과 실제 후보 encoder를 동일한 합성 창 목록(32/512/4096개)으로 번갈아 실행한다. 41회 × 4건, p50/p95 ns/record, JSON 값 동등성 검사. 시간 합격 임계치는 두지 않는다. 실제 compositor/Wayland IPC, stdout/QML 준비, GPU, RSS/전력은 포함하지 않는다. 실장비에서 창 열기/닫기, 제목 변경, 작업 공간 이동, 재연결 및 다중 출력 조건을 같은 장비에서 측정해야 한다.

이번 작업 환경에는 cargo/rustc와 로컬 GitHub clone 네트워크가 없어 Rust 실행 및 red-green, release A/B 수치를 확보하지 못했다. 기존 CI가 테스트를 실행하도록 두고, 실측 값이 없는 상태에서 성능 향상률을 주장하지 않는다. 기존 진행 중인 창 요청 격리 PR #1226 및 일반 창 권한 검증 PR #1250과 목적은 다르지만 main.rs 통합 시 충돌 여부 확인이 필요하다.

## GitHub Actions release benchmark

Run 48197308316 (41 samples per size; ns):

| Windows | Baseline p50 | Candidate p50 | Baseline p95 | Candidate p95 |
|---:|---:|---:|---:|---:|
| 32 | 13739 | 7523 | 17189 | 9013 |
| 512 | 256242 | 114743 | 269509 | 120770 |
| 4096 | 2172365 | 962544 | 2192888 | 982708 |

These measurements precede integration of main 5ed64bd. Protocol tests passed on the measured revision; rerun on the integrated revision. Synthetic record encoding only, not compositor frame latency.
