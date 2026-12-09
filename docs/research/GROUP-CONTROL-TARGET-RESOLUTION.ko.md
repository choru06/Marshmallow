# 창/그룹 명령 대상의 단일 관측 해석

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. navigate/relocate는 대상마다 window_marker를 호출하므로 stack.workspace_of/is_minimized의 선형 position 탐색을 반복하고, 그룹 멤버의 minimized와 group hash를 다시 계산한다. inventory가 이미 사용하는 group_inventory를 재사용하여 동기 명령 하나의 immutable stack snapshot에서 marker를 해석한다. Group 없는 경우 minimized map도 만들지 않는다. 동일 marker tuple 및 source workspace 필터, 모든 후보 중 정확히 1개만 수락하는 규칙, stale-session/lock/busy/rate-limit/auto-restore/실제 이동 검증 모두 유지. 영속 캐시/새 프로토콜/외부 코드 없음. #1546 검색 scorer 및 #1553 shell dispatch와 별개.

검증: 독립 V8 tuple/lookup 모델 4개 규모 × 9개 workspace, 5408 marker tuple 모두 동일. 4096-window 첫 workspace 기준 모형의 row 방문/lookup 카운트 4213192→9216; 모델 계측이며 실제 Rust 성능 수치 아님. 단순 충돌, 누락, 다른 workspace, 그룹 생성/해제, minimize/restore, 이동 후 marker 갱신을 실제 Rust TestServer fixture로 추가(미실행). 기존 inventory marker/hash 동등성 테스트 유지. cargo/Qt/Wayland 없음, Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml target_resolution_rejects_collisions_and_preserves_exact_identity
cargo test --locked --manifest-path compositor/Cargo.toml
```
