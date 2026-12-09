# Rust 데몬 JSON 출력의 복제·메모리 경계

기준: [8c1df618](https://github.com/choru06/Marshmallow/commit/8c1df618aee53ad01af8330087ff28e29db6db86).

## 관찰 및 선택

창 이벤트의 공통 출력 경로에서 기존 `main.rs`는 dedup에 사용되는 전체 `Value`를 복제한 뒤 sessionEpoch를 넣고 `to_vec`으로 직렬화했다. 8 MiB 검사도 직렬화 이후였다. 창 목록이 크거나 이스케이프가 많은 경우 추가 전체 트리 및 제한을 초과하는 출력 버퍼가 생긴다. 이는 소스에서 확인한 비용이며 실제 세션의 최상위 병목이라는 프로파일 증거는 없다.

새 경로는 원래 스냅샷을 빌려 epoch만 덮어쓰는 SerializeMap 투영을 사용한다. 모든 데몬 레코드는 제한을 적용하는 writer에서 먼저 완성하고, 기존 stdout 잠금/한 줄/flush 및 epoch 활성화 순서를 유지한다. 256 KiB 이하의 창 출력 버퍼는 연결 내에서 재사용하며 그보다 큰 용량은 출력 뒤 해제한다. 재연결 시에는 버퍼를 폐기한다. 백엔드 조회, dedup, JSON 스키마, 액션 검증은 변경하지 않는다. JSON 객체 키 순서는 계약이 아니다. 입력 스냅샷 자체의 메모리나 stdout 대기 시간에 대한 제한은 아니다.

## 검증 명령

```sh
CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-sa RUSTFLAGS="-D warnings" cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml -- --test-threads=1
CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-sa RUSTFLAGS="-D warnings" cargo test --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml paired_window_encoding_benchmark -- --ignored --nocapture
```

벤치마크는 기존 clone + to_vec과 실제 후보 encoder를 동일한 합성 창 목록(32/512/4096개)으로 번갈아 실행한다. 41회 × 4건, p50/p95 ns/record, JSON 값 동등성 검사. 시간 합격 임계치는 두지 않는다. 실제 compositor/Wayland IPC, stdout/QML 준비, GPU, RSS/전력은 포함하지 않는다. 실장비에서 창 열기/닫기, 제목 변경, 작업 공간 이동, 재연결 및 다중 출력 조건을 같은 장비에서 측정해야 한다.

## Wave 4B 통합 검증 (2026-12-09)

HEAD 56349e92의 비동기 창 요청 경로 `window_actions`와 기존 백엔드·세션·재연결 처리를 보존했다. WSL Marshmallow에서 위 경고 오류화 검사로 126개 통과, 0개 실패, 명시적 실행용 36개 ignored를 확인했다. 기본 병렬 실행에서는 기존 `native_sleep_guard::tests::python_guard_lock_is_exclusive_and_private`의 drop 직후 재잠금이 한 번 EWOULDBLOCK으로 실패했고, 단일 테스트 스레드로 전체를 재실행해 통과했다.

release A/B 1개 통과. 같은 WSL에서 합성 창 32/512/4096개 각각의 p50은 baseline 8,000/173,049/1,397,844 ns, candidate 4,979/76,860/631,069 ns였다. p95는 baseline 10,680/192,924/1,431,986 ns, candidate 5,490/82,723/654,323 ns였다. 이 수치는 JSON 인코딩만 측정하며 실제 세션 전체 성능으로 일반화하지 않는다.

Rust 1.80.1 빌드를 위해 serde 1.0.228과 Wayland protocols 0.32.9 / wlr·plasma 0.3.9를 고정하고 기존 lockfile의 호환되지 않는 전이 의존성을 조정했다. Cargo.toml의 rust-version은 기존 1.75를 유지했다. 1.80.1 빌드는 소유 범위 밖 `src/wayfire.rs:29`에서 `dyn BufRead` → `dyn Read` trait upcasting(E0658)으로 차단된다. 해당 파일 소유자는 `read_frame`을 `R: Read + ?Sized` 제네릭으로 바꾸고 전체 MSRV 검사를 재실행해야 한다. 본 작업에서는 소유 범위 밖 파일을 수정하지 않았다.

CI 인계: `.github/workflows/standalone-rust.yml`에 PR #1354의 release `paired_window_encoding_benchmark -- --ignored --nocapture` job을 추가해야 한다. 이 작업에서는 워크플로를 수정하지 않았다. 실제 Wayland 세션·실기기는 미검증이다.

private D-Bus 명시적 회귀 검사는 별도로 32개 통과했다. 새 `record_output.rs` 자체는 임시 독립 Cargo harness에서 Rust 1.80.1 + `RUSTFLAGS="-D warnings"`로 4개 통과, 벤치마크 1개 ignored, stable Clippy `--all-targets -- -D warnings`도 통과했다. harness와 빌드 산출물 모두 D: 경로를 사용했다. 전체 crate의 stable Clippy는 기존 소스 `window_workspace.rs`, `kwin.rs`, `labwc.rs`, `ext_toplevel.rs`, `wayland_outputs.rs`의 6개 lint로 차단되므로 전체 Clippy 통과를 주장하지 않는다.
