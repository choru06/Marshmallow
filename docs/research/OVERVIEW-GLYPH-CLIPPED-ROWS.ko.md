# Overview glyph clipped row blend

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 bundled font glyph bitmap 합성은 모든 pixel에서 destination bounds 확인 및 4-byte write를 수행. glyph rect와 label rect의 교집합을 한번 계산한 뒤 row slice로 처리; 이미 동일 또는 더 높은 alpha는 premultiplied white RGBA invariant에 의해 변화 없음. Fontdue metrics/advance/fallback/ellipsis/cache keys와 eviction, glyph raster, 색, damage ID 및 GPU 경로 그대로. #1589 plate raster, #1594 cursor raster와 별개. 기존 실제 font byte reference test 그대로 사용.

독립 JS 모델: 8192 overlapping/offscreen synthetic glyphs, 누적 52199424 bytes 비교 전부 일치. 방문 2035238→260899, RGBA write 260899→27012; 합성 work count이지 actual Rust time이 아님. Rust 기존 160 font title/width/scale pixel tests + synthetic 8192 differential cases 추가, 컴파일러 없음으로 미실행. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml clipped_row_blend_matches_reference_for_overlapping_and_offscreen_glyphs
cargo test --locked --manifest-path compositor/Cargo.toml shared_glyph_cache_is_pixel_exact_across_titles_widths_and_scales
```
