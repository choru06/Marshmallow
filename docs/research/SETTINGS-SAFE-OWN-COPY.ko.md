# 설정 스냅샷 복제 비용 감소

기준 4b3b9bbfd13fa006c166804aba5b97acb65d2b2f. #1407의 task 배열 공유 정책을 유지합니다. 일반 JSON 키는 할당으로 생성하고, 상속된 키(예: __proto__, constructor, toString, 사용자 정의 setter/읽기 전용 속성)는 기존 defineProperty를 사용합니다. 대상은 새 ordinary object이므로 키 순서 및 own enumerable writable configurable descriptor 유지. 배열 map, 중첩 복제, task identity, 정규화, 저장 및 개인정보 계약 불변.

## 로컬 근거
원격 전체 SettingsSchema.js와 세 의존 모듈을 V8 함수 평가기로 실행했습니다. FNV-1a UTF-16 원문 3407516d → 3cda6ea7. 3000 seeded 입력에서 clone/copyOptions 값과 키 순서 비교, descriptor 및 상속 setter 검증, 기존 test_settings_schema.js 604 카운트 통과. 전체 9053 assertion 호출. 실제 Node VM/QML 통합 실행은 아직 대기입니다.

100 tasks + 8개 정규화 프로필의 warm CPU ms/op. 101 교차 AB/BA 표본, 4회 warm-up pair; 100회 복제/20회 편집 batch의 평균, Date.now 1ms 해상도. 동일 결과.

| 구간 | 기준 p50/p95/p99 | 개선 p50/p95/p99 |
|---|---|---|
| clone | 0.62 / 0.66 / 0.67 | 0.29 / 0.31 / 0.35 |
| copyOptions | 0.44 / 0.48 / 0.53 | 0.21 / 0.23 / 0.26 |
| copy + normalize | 1.50 / 1.90 / 2.15 | 1.25 / 1.55 / 1.85 |

재현: node tests/benchmark_settings_clone.js BASELINE CANDIDATE (실제 Git revision 전체 모듈/고해상도 raw batch 결과). 전체 설정 저장/fsync/Qt 렌더링 및 cold start 측정과 구분합니다. CI 대기.
