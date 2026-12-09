# 검색·카탈로그 요청의 그룹 관측 재사용

기존 검색은 각 창마다 그룹 멤버십을 순회하고, 동일 그룹의 외부 ID/최소화 상태 및 정렬 해시를 반복 계산했다. 카탈로그 역시 각 그룹 항목과 대표 창의 marker를 다시 구했다. 이번 변경은 동기 읽기 요청 한 번에만 유효한 참조 인덱스를 사용한다. 그룹이 없는 경우 전체 stack의 hidden map은 만들지 않고, workspace 전용 카탈로그에는 그룹 인덱스 자체를 만들지 않는다.

완전한 foreign identity가 없는 그룹의 raw membership은 유지하므로 ungrouped 검색에 잘못 나타나지 않는다. 기존 group marker 정렬/해시와 window marker tuple, 검색 점수/페이지 순서, hidden/groupVisible/groupSize 정책을 유지한다. marker 충돌 시 peer cache의 기존 marker key 의미도 유지한다. 새로운 전역 캐시나 무효화 이벤트는 없다. 변경은 검색/카탈로그 읽기 경로이며 #1596의 실행 요청 lookup 및 #1546의 token scoring 변경과 별개다.

검증: 독립 V8 모델 400개 합성 상태에서 261,790개 filter 결과 일치, group identity 관측 횟수 384,931→27,059. 이는 모델 관측 횟수이며 Rust wall-clock benchmark가 아니다. Rust 회귀는 32×32 그룹과 마지막 멤버 identity 누락, 비그룹 창, 원래 그룹 marker 비교를 추가했다. 이 환경에는 Rust/Wayland 런타임이 없어 실제 cargo test 및 통합 검증은 CI에 남긴다.
