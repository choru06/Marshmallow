# 포인터 confinement의 convex interior 경로

기준 main 16a4d8c568bd56edc8df0052e80f53591b2b710f. [Wayland pointer constraints](https://wayland.app/protocols/pointer-constraints-unstable-v1), [wl_region](https://wayland.freedesktop.org/docs/html/apa.html). 기존 구현은 hole/disconnected region의 첫 출구를 보존하기 위해 정확한 ordered sweep을 수행한다. 이 정책은 유지한다. 단, 두 끝점이 bounds 및 각 region의 마지막 Add rectangle 내부에 있으면 half-open 직사각형의 convexity와 last-covering operation 규칙상 모든 중간점도 허용된다. 이 경우 이벤트 Vec 생성, 2~6개 또는 그 이상의 이벤트 기록, 정렬, 세 BTreeSet 상태 갱신을 하지 않고 정확한 원래 end를 반환할 수 있다. 단순 interior motion은 0 event 기록. 나머지는 기존 sweep 그대로, input/constraint region 둘 모두 조건 충족 필요. 포인터 lock, focus, session lock, delta 유효성, 경계 반올림, region budget 변경 없음.

#1512/#1533은 native gestures/tablet 입력 경로이며 이 파일은 수정하지 않는다. 새로운 dependency나 외부 코드 없음. Rust MSRV 1.80.1 유지. 실제 입력 장치 지연 수치는 주장하지 않는다.

## 검증
- 수학적 독립 V8 모델: 30,000 결정적 혼합 ordered region/segment 조합 중 fast path가 증명된 2265개, 27735개는 fallback. 증명된 경우 모든 operation 경계/중간점 8373개 허용 여부 검사 통과. Rust 실행으로 간주하지 않는다.
- 실제 Rust 기존 sweep과 후보를 비교하는 6×6×512=18,432 회귀 조합, 마지막 Add/hole/empty/half-open edge 직접 검사 추가. 기존 protocol tests 유지. 실제 Rust 테스트는 컴파일러 부재로 미실행.
- 재현 가능한 100,000 motion/표본, 15쌍 교대, release-mode ignored microbenchmark를 같은 Rust 파일에 추가. p50/p95 수치는 아직 없음. 새 코드의 fast path에서 sweep이 호출되지 않는 연산 구조만 확인. 전체 checkout DNS 실패, cargo/rustc, Wayland/GPU/실기기 미실행. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml convex_interior_fast_path_matches_ordered_sweep
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_convex_interior_motion -- --ignored --nocapture
cargo test --locked --manifest-path compositor/Cargo.toml
```
