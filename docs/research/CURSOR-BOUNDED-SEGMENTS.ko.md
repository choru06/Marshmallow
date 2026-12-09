# Cursor raster: bounded segment rejection

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. confined nested fallback cursor의 실제 9개 shape와 scale 1–4는 기존과 동일. 각 segment는 endpoint AABB 안에 있고 최대 stroke threshold는 1.75 logical px다. AABB에서 2px 밖의 sample은 정확한 distance 호출이 불필요하다. threshold 부근은 기존 hypot 수식 유지; dark stroke는 다른 segment에 의해 덮이지 않으므로 즉시 반환 가능. Arrow polygon fill의 crossing 계산은 그대로 유지. 캐시 hit, hotspot, premultiplied RGBA, damage/texture ID 및 scale 정책 변화 없음.

검증: 실제 Rust shape 좌표를 추출한 독립 V8 모델에서 모든 scale의 모든 4x supersample 1105920개가 일치. distance 호출 5529600→493367 (91.08% 감소). 동일 모델 27 cursor/sample, 2 warmup, 11 paired alternating, P50 1867→1531ms/P95 2074→1598ms. 실제 Rust wall time 또는 cursor latency 아님. Rust 원본 sample/raster를 보존한 전수 비교와 release benchmark 추가, 미실행. 기존 cache tests 유지. 외부 코드 없음. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml segment_rejection_preserves_all_supported_cursor_samples
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_bounded_segments -- --ignored --nocapture
```
