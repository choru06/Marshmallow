# Overview 글리프 coverage 합성의 row clipping

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 glyph cache를 그대로 쓰되 glyph마다 output intersection을 한 번 계산하고 연속 row slice로 합성한다. 음수 bearing, offscreen, 폭/높이 0, glyph overlap, clipping은 기존 per-pixel reference와 동일. premultiplied white RGBA에서 max coverage가 증가하지 않으면 4바이트 쓰기 생략. font, advance/ellipsis, cache key/size, texture/damage identity 변경 없음. 외부 의존성 없음.

독립 V8 수식 모델 10000개 signed clipping/overlap/zero-size 조합, 5877184 bytes 전부 동일. synthetic model pixel loop 3786024→86018, RGBA writes 86018→42877; 이는 해당 fixture의 연산 횟수이며 일반 frame time 아님. Rust differential test 및 동일 warm glyph-cache 비교 benchmark 추가, 실제 Rust/renderer 미실행. 기존 real-font Hangul/Latin pixel reference 유지. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml clipped_coverage_matches_per_pixel_reference_with_overlap
cargo test --locked --release --manifest-path compositor/Cargo.toml compare_clipped_glyph_blit_cost -- --ignored --nocapture
```
