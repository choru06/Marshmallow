# Overview plate: uniform pixel fast path

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 SDF, AA coverage, 색 및 그림자 수식은 그대로 유지한다. outer=inner=1이면 원래 premultiplied RGBA가 정확히 [fill RGB,255]임이 확정된다. 그림자가 없는 outer=0이면 초기화된 투명 texel 그대로다. 이 두 경우에만 불필요한 채널별 곱셈·반올림·alpha clamp를 생략한다. 중간 coverage, rim, shadow에는 기존 계산. Skins LRU, texture identity, logical geometry, 렌더러, 외부 의존성 변화 없음. #1528의 QML CrystalFinish 및 #1543 GlyphCache와 별개다.

검증: 독립 JS 수식 모델 216개 plate, 81130896 RGBA bytes 모두 동일. 총 20282724 texel 중 17850534 uniform fill, 13432 transparent texel 빠른 경로. 동일 모델 12 plate/표본, 3 warmup, 15쌍 교대로 P50 1006→766ms, P95 1044→873ms. 이는 V8 모델만의 CPU raster time이며 Rust/GLES 또는 프레임 성능 주장이 아니다. Rust 원본 blend differential 216 조합과 release benchmark 추가, compiler/Qt/GPU 없음으로 미실행. Rust MSRV 1.80.1 유지. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml uniform_pixels_preserve_every_rgba_byte
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_uniform_pixels -- --ignored --nocapture
```
