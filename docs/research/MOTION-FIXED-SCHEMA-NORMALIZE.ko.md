# 모션 override 정규화의 고정 스키마 경로

기준 1199a3e6a600bcc38a12ead63092616beeb23bd9. 정적 제어 배열에서 상위 필드 3개를 한 번만 제외합니다. 매 정규화마다 임시 배열을 생성하거나 없는 값에 bounded()/known()를 호출하지 않습니다. 입력 속성 읽기 순서와 횟수는 기존과 같고, 상속 값 및 getter, 잘못된 값, declaration-order JSON, timeline canonicalization, 저장/모션 품질은 그대로입니다. 입력 키 열거를 시도한 후보는 큰 외부 맵에서 선형 비용을 추가하므로 폐기했습니다. 최종 구현은 고정 스키마 순회만 수행합니다.

## 검증 및 측정
원격 전체 motion.js 원문 FNV-1a UTF-16 adc5d6a5 → 52cef8bd. V8 전체 모듈 및 SettingsSchema 의존 모듈을 로드하고 15,015개 seeded/경계 입력의 serialized 결과(순서 포함) 동일 확인. 정적 정의의 numeric default 및 choice ID 계약 확인. 상속, 비열거, accessor, NaN, Infinity, 잘못된 타입, 50,000개 무관 키 포함. 신규 Node VM 회귀 3건 추가, 실제 Node/Qt/CI 대기.

101 교차 warm 표본, 4회 warmup pair; 각 표본은 500회(밀집 100회, 전체 설정 20회) 평균 ms/op, Date.now 1ms 해상도.

| 입력 | 기존 p50/p95/p99 | 개선 p50/p95/p99 |
|---|---|---|
| 빈 override | .024/.024/.026 | .006/.008/.008 |
| 소수 override | .024/.026/.036 | .008/.010/.012 |
| timeline override | .036/.038/.040 | .020/.022/.026 |
| 밀집 override | .070/.070/.070 | .060/.060/.060 |
| 50,000개 unknown keys | .026/.028/.028 | .010/.010/.010 |
| 전체 설정 (100 tasks, 8 profiles) | 1.00/1.05/1.20 | .80/.85/.85 |

재현: node tests/benchmark_motion_override_normalization.js BASELINE CANDIDATE. CPU 처리만 측정, QML/디스크/전체 시작 및 cold latency 미검증. #1812는 같은 파일의 resolve 경로로 별개 변경입니다.
