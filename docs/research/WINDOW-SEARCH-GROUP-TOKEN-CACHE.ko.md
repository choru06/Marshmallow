# Window search group token cache

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. #1546의 query token 계획과 main의 QueryGroups는 field 및 group marker 반복을 줄였으나 direct miss마다 같은 group의 peer max score를 재평가한다. query 하나의 group marker당 최대 8개 Option<u32> slot으로 max를 memoize (0도 cache hit). direct match가 존재하면 peer 함수 자체를 호출하지 않는다. 동일 marker의 최초 관측 group 선택을 유지하면서 peer fields 생성은 첫 direct miss까지 지연한다. 요청 단위 immutable cache, session/marker/정렬/페이지/Unicode/필터 계약 유지. 영속 캐시/외부 의존성 없음.

독립 numeric score oracle 105400 ranked rows, old/new 결과 모두 일치. 랜덤 행렬의 peer score visits 1097564→178739; 32 groups ×32 members ×8 token, 각 token 정확히 한 member가 match하는 합성 시나리오 226176→7296 (96.77% 감소). 이는 점수 호출 수, 실제 Rust elapsed latency 아님. 실제 Rust differential test 31 group sizes ×24 fixtures ×12 queries, zero memoization/direct-only assertions 및 15 paired release benchmark 추가 (Rust 미실행). 기존 필드/페이지/프로토콜 tests 보존. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml group_peer_cache_matches_reference_and_memoizes_zero
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_group_token_cache -- --ignored --nocapture
```
