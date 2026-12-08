# Overview text의 반복 glyph rasterization 제거

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. Overview의 기존 label slot cache는 전체 text/width/scale이 같을 때만 재사용한다. 검색어 입력, 제목 변경, 슬롯 전환 시 전체 glyph bitmap을 다시 rasterize한다. 정적 번들 폰트의 coverage는 char+integer scale에만 의존하므로 11개 label slot과 공유하는 Glyphs cache를 도입한다. 512 entries/2MiB coverage payload 상한, FIFO eviction, 빈 glyph/oversize bypass, renderer에 속한 buffer identity 및 기존 label cache 그대로. 색·clip·advance·ellipsis·premultiplied coverage·fallback 문자/scale 변경 유지. 새 dependency 없음. 실제 전체 label 메모리 상한이 아니라 추가 glyph coverage payload 상한임.

신규 Rust tests: 이전 raster 함수 원문과 10가지 제목 × 4폭 × 4scale의 전체 픽셀 bytes 비교; 폭/슬롯 변경에서 raster miss 불변, scale 분리, 3072 glyph churn에서 entry/byte bound 및 퇴출 후 재래스터 일치. 기존 Pixman label tests 유지. 별도 release 비교 `cargo test --release --manifest-path compositor/Cargo.toml compare_overview_glyph_cost -- --ignored --nocapture` (120개 변경 제목, 7회 교차 + warmup; 실제 title raster 경로). 로컬 cargo/Wayland 부재로 실행 미완료. UI 프레임/실제 GPU 지표는 미측정.
