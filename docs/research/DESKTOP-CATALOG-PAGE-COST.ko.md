# 통합 탐색 카탈로그의 요청 비용 제한

기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #1415는 window_search.rs의 페이지 정렬, 본 변경은 독립 desktop_catalog.rs의 앱/그룹/작업 공간 카탈로그. 기존 응답 schema, visibility/active/Z 순서, 유효 marker fallback, query AND/rank, page clamp와 total은 그대로 유지합니다. 공개 [Rust slice select_nth_unstable_by](https://doc.rust-lang.org/std/primitive.slice.html#method.select_nth_unstable_by) API를 사용하며 외부 구현 복사·의존성 추가 없음.

- 빈 검색의 score는 기존 score(&[],fields)=Some(0)입니다. 앱·그룹·workspace의 검색용 Field 생성 생략, 그룹은 표시할 첫 3개 이름만 읽음.
- 대표 창 선택은 기존 max_by_key의 (visible,active,Z) 순서를 유지합니다. snapshot 역순에서 현재 유효 후보보다 이길 수 있는 경우에만 window_marker 호출. 높은 후보의 marker가 없는 경우 다음 유효 후보로 계속 진행. Z는 snapshot enumerate에서 유일.
- 페이지의 양 끝을 선형 partition한 뒤 최대 8개만 정렬. 전체 결과 수 및 페이지 범위 불변.

V8 독립 산술·선택 모델(실제 Rust 실행 아님): 대표 후보 1040 조합 일치, marker 평가 33280→5452; 같은 순위 분류의 1000개 유효 창에서 1000→1. 페이지 4545 조합 일치. 모델의 partition 구현은 Rust 표준 라이브러리와 동일한 알고리즘이라고 주장하지 않으며 계약만 검증. 실제 시간/CPU/GPU 감소율 아님. Rust 회귀 두 개 추가, 기존 compositor CI 대상. Rust compiler/Smithay/Wayland runtime 부재로 컴파일, headless 및 실제 latency 미검증. 실제 앱 8/64/256개에서 빈 검색, 그룹 혼합 검색, p50/p95 및 marker 생성 수 전후 측정 후 병합.
