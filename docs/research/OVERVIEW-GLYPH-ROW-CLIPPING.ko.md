# Overview glyph blending: clipped rows and monotone coverage

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. fontdue glyph raster cache는 유지하고 실제 label bitmap에 glyph coverage를 합성할 때 clipping을 각 pixel에서 수행하던 경로를 source/destination row slice로 변경한다. 버퍼는 처음 0이며 premultiplied white RGBA의 네 채널이 모두 alpha와 동일한 invariant로 max union을 수행하므로 alpha가 기존값 이하이면 write를 생략해도 byte-exact. metrics, font, fallback glyph, ellipsis, cache key, texture identity, scale, layout 변경 없음.

검증: 독립 V8 bitmap 모델 mixed 24,000 glyph composites, 345,028,960 byte observations 완전 일치. pixel visits 24,608,073→2,911,371, writes 2,911,371→1,541,472. 150개 24-glyph label-like workload에서도 최종 픽셀 일치, visits 3,644,276→3,629,034, writes 3,629,034→1,906,310. 3 warmups, 15 alternating pairs, checksum 일치, V8 model mixed P50 517→107ms/P95 552→131ms, label-like P50 1112→592ms/P95 1289→667ms. Rust/fontdue/GPU 시간 주장이 아니다. 실제 Rust 기존 font differential 유지, 1200×8 synthetic masks + 4 extreme origins 및 release benchmark 추가, Rust compiler unavailable로 미실행. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml clipped_glyph_rows_preserve_union_coverage_at_every_boundary
cargo test --locked --manifest-path compositor/Cargo.toml shared_glyph_cache_is_pixel_exact_across_titles_widths_and_scales
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_clipped_glyph_rows -- --ignored --nocapture
```
