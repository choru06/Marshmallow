# Overview 글리프 coverage 합성의 row clipping

#1633의 원래 기준은 `16a4d8c568bd56edc8df0052e80f53591b2b710f`이다.
#1626이 적용된 통합 HEAD에는 같은 최적화가 `blend_glyph`로 이미 들어 있으므로,
production helper를 하나만 유지하고 두 변경의 테스트를 합친다.

## 합성 경로와 유지 조건

기존 glyph cache를 그대로 쓰고 glyph마다 output intersection을 한 번 계산한 뒤
연속 row slice로 합성한다. HEAD의 source 좌표 기준 clipping과 #1633의 destination
좌표 기준 clipping은 같은 교집합을 순회한다. HEAD 구현은 좌표를 `i64`로 확장하고
glyph 범위에서 교집합을 구하므로 음수 bearing과 완전히 화면 밖인 좌표를 처리한다.
픽셀마다 범위 검사를 반복하거나 별도 coverage 배열을 할당하지 않는다.

출력은 투명한 RGBA에서 시작하고 모든 쓰기는 premultiplied white의 네 성분을
같은 coverage로 채운다. 따라서 기존 alpha보다 coverage가 클 때만 네 바이트를
쓰면 기존 max coverage 합성과 바이트 단위로 같다. 투명 픽셀과 이미 덮인 픽셀은
쓰기를 생략한다. 일반적인 유색 RGBA 합성에 적용하는 최적화는 아니다.

font, advance/ellipsis, cache key/size, texture/damage identity는 변경하지 않는다.
새 의존성과 `unsafe`를 추가하지 않으며 MSRV는 Rust 1.80.1을 유지한다.

## 보존한 검증

- HEAD의 `raster` 참조 함수 및 모든 기존 테스트와 `compare_overview_glyph_cost`를 유지한다.
- HEAD의 `clipped_row_blend_matches_reference_for_overlapping_and_offscreen_glyphs`는
  네 출력 크기별 2,048개 합성(총 8,192개)과 `i32::MIN`/`i32::MAX` 좌표를 검사한다.
- #1633의 `reference_cached_blit` 참조 함수와
  `clipped_coverage_matches_per_pixel_reference_with_overlap`을 유지한다.
  후자는 이미 coverage가 있는 출력에 signed clipping, overlap, 폭/높이 0을 포함한
  10,000개 조합을 기존 per-pixel reference와 비교한다.
- #1633의 `compare_clipped_glyph_blit_cost`를 유지한다. reference와 candidate 모두
  같은 glyph cache를 먼저 채운 뒤 120개 label을 합성하며, warmup 이후 순서를 번갈아
  15회 비교한다. 이 수치는 label CPU microbenchmark이며 일반 frame time이 아니다.

원래 #1633 문서의 V8 모델 수치(5,877,184 bytes 일치, pixel loop
3,786,024→86,018, RGBA writes 86,018→42,877)는 해당 브랜치의 과거 fixture 결과다.
이번 통합에서 V8 모델은 재실행하지 않았으므로 Rust/renderer 측정값으로 해석하지 않는다.

검증 환경은 WSL2 `Marshmallow`이며 외부 target 디렉터리는 사용자에게 허용된
`/mnt/d/_Dev/.marshmallow-cargo-target-comp2`를 사용한다. Rust 단위 검사 결과와
renderer·중첩 Wayland 세션의 실제 동작 검증은 구분한다.

```sh
export CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-comp2
export RUSTFLAGS='-D warnings'
cargo test --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor overview_text
cargo +1.80.1 test --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor overview_text
cargo test --locked --manifest-path compositor/Cargo.toml
cargo test --locked --release --manifest-path compositor/Cargo.toml --bin marshmallow-compositor compare_clipped_glyph_blit_cost -- --ignored --nocapture
```

## 통합 검증 결과 (2026-12-09)

모든 Cargo 검사에 위의 `CARGO_TARGET_DIR`와 `RUSTFLAGS='-D warnings'`를 적용했다.

- stable (`rustc 1.100.1`): focused `overview_text` 검사 종료 코드 0,
  **6 passed, 0 failed, 2 ignored, 963 filtered out**.
- MSRV (`cargo +1.80.1 test`): 같은 focused 검사 종료 코드 0,
  **6 passed, 0 failed, 2 ignored, 963 filtered out**.
- `cargo test --locked --manifest-path compositor/Cargo.toml` 전체 검사는
  `src/group_overview.rs`의 `group_marker`(69행), `window_marker`(90행)가
  사용되지 않는다는 `dead_code` 오류로 non-test binary 컴파일에 실패했다.
  로그 저장용 pipeline 없이 명령을 직접 다시 실행해 실패와 실행 도구의 종료 코드 1을 확인했다.
  두 함수는 이번 담당 파일 밖에 있어 수정하지 않았다. 전체 검사를 통과한 것으로
  보고하지 않으며, 해당 경고 해결 후 재실행이 필요하다.
- 두 브랜치의 테스트 이름과 본문, `raster`와 `reference_cached_blit`을 모두 보존했다.
  HEAD production 소스는 그대로 유지했으며 #1633 테스트의 helper 이름은
  테스트 모듈 내부의 `use super::blend_glyph as blit_coverage`로 연결했다.
- 두 ignored timing 검사는 실행하지 않았다. release benchmark와 실제 renderer·중첩
  Wayland 세션도 실행하지 않았으므로 새 frame time 또는 성능 우위 수치를 주장하지 않는다.

전체 Cargo 로그는 외부 target 디렉터리의 `w8-overview-full-suite.log`에 남긴다.
