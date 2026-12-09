# Overview text의 반복 glyph rasterization 제거

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. Overview의 기존 label slot cache는 전체 text/width/scale이 같을 때만 재사용한다. 검색어 입력, 제목 변경, 슬롯 전환 시 전체 glyph bitmap을 다시 rasterize한다. 정적 번들 폰트의 coverage는 char+integer scale에만 의존하므로 11개 label slot과 공유하는 Glyphs cache를 도입한다. 512 entries/2MiB coverage payload 상한, FIFO eviction, 빈 coverage도 재사용, oversize bypass, renderer에 속한 buffer identity 및 기존 label cache 그대로. 색·clip·advance·ellipsis·premultiplied coverage·fallback 문자/scale 변경 유지. 새 dependency 없음. 실제 전체 label 메모리 상한이 아니라 추가 glyph coverage payload 상한임.

신규 Rust tests: 이전 raster 함수 원문과 10가지 제목 × 4폭 × 4scale의 전체 픽셀 bytes 비교; 폭/슬롯 변경에서 raster miss 불변, scale 분리, 3072 glyph churn에서 entry/byte bound 및 퇴출 후 재래스터 일치. 기존 Pixman label tests 유지. 별도 release 비교 `CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target cargo test --release --locked --manifest-path compositor/Cargo.toml compare_overview_glyph_cost -- --ignored --nocapture` (120개 변경 제목, 7회 교차 + warmup; 실제 title raster 경로). UI 프레임/실제 GPU 지표는 미측정.

CI 추가 제안: 기존 debug test binary의 비교 test를 별도로 실행한다(`cargo test --locked --manifest-path compositor/Cargo.toml compare_overview_glyph_cost -- --ignored --nocapture`). debug timing이며 release 비교는 위 명령으로 별도 재현. 테스트 전후 pixel equality와 miss count가 gate이고 timing은 runner 부하에 따라 달라지므로 hard wall-clock threshold를 두지 않는다. 통합 작업의 파일 소유 범위에 따라 `.github/workflows/compositor.yml`은 변경하지 않았다.

2026-12-09 WSL 통합 검증: Rust MSRV 1.80.1 build 성공. `RUSTFLAGS="-D warnings"`의 headless 43개, multi_output 4개, group_control 5개, config_cli 2개 통과(실기기·중첩 세션용 16개 기본 제외). 전체 Cargo 단위 검사는 소유 범위 밖 `compositor/src/wm/magnet.rs:124`의 `super::geometry` 경로 오류(E0433)에 차단되어, 이 오류 수정 뒤 재검증이 필요하다.

대체 단위 검증은 원본 파일을 수정하지 않고 `rustc --test -D warnings`의 임시 crate root에서 overview_text 및 wm의 focus/geometry/batch_layout/snap_assist/stack/snap_groups를 직접 참조했다. 255개 통과, 비교 벤치마크 1개 기본 제외 후 별도 실행 1개 통과. 해당 모듈의 전체 픽셀 비교와 기하 순서 비교도 통과했다. 최적화하지 않은 이 대체 바이너리의 120개 제목 비교 중앙값은 31.824ms → 11.139ms, distinct rasterization은 22개였다. Cargo 전체 단위 검사나 실제 입력·GPU 측정의 대체 통과로 간주하지 않는다.
