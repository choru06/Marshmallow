# 물리 터치 슬롯 충돌 탐색의 복잡도 제한

기준 main: da4bce187ead90236a5bd12cf4e152bbd63aafb8. 장치별 로컬 touch slot을 seat wire ID로 변환할 때, 기존 충돌 경로는 후보마다 전체 활성 접촉을 순회했습니다. 일반 raw ID 경로는 그대로 두고, 충돌/invalid ID일 때만 활성 signed wire ID 집합을 구축합니다. 기존 가장 작은 빈 ID 선택, anonymous slot, 음수 wire ID 충돌 방지, drain/cancel/reset 의미를 보존합니다. 지속 캐시를 두지 않아 이중 상태 불일치 위험이 없습니다.

독립 V8 상태 모델: 40,000 operations/80,000 비교(반환값 및 전체 상태) 일치. 밀집 충돌에서 누적 ID 검사/집합 항목 접근 모델:

- 12 contacts: 363 → 154
- 64 contacts: 45759 → 4158
- 144 contacts: 508079 → 20878
- 256 contacts: 2829055 → 65790

이는 알고리즘 work 모델이며 Rust 벤치마크가 아닙니다. 실제 Rust regression 두 개 추가: sparse/anonymous/invalid, drain/reuse, dense 256 contacts와 3 간격 재할당. Cargo 환경 부재로 컴파일/Wayland/libinput 실기 테스트 미실행. CI에서 `cargo test --manifest-path compositor/Cargo.toml physical_touches` 실행 필요.
