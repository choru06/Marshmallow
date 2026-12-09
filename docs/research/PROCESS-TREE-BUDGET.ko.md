# 확장 프로세스 트리의 표시 예산 기반 정렬

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 기존에는 접힌 큰 트리에서만 lazy sibling ranking을 사용했다. 기본 확장 상태에서도 최대 512행만 보이므로 방문하지 않는 가지의 정렬 키 계산과 전체 정렬은 필요 없다. 검색의 전역 순위와 작은 트리 경로는 그대로. 모든 부모 식별자, 중복 PID, cycle 및 uid/start tick 검증은 유지. 기존 sibling ordering/표시 예산 코드를 재사용한다.

## 로컬 검증
Linux CPython, 기준 process_tree.py Git blob `6ccb29fee6de13917c3a6b579990f57c5688db21` 일치, 후보 blob `72e5aac61a9fb6bfe6a65af3f96711dec6fa1b82` 일치 예정. 실제 processes.py의 검색/정렬 원문 FNV-1a a9458aac. 전체 clone DNS 제한 때문에 해당 순수 코드 격리 비교.
- 4096개 깊은 chain, 기본 512행, name 정규화 호출 4097→0, 결과 일치. (이전 4096개의 이름 + 빈 검색어 1회.)
- seed 20261209의 무작위 200 트리 × 4 정렬 × 6 검색 = 4800 비교 일치. 중복 PID, 임의 부모, 누락/UID/시작 tick, cycle, 제한 및 접기 포함.
- 4096행 합성 구조, 15회 교차(1회 warmup) median ms. 결과 일치. 아래는 name 순서; 다른 정렬도 비교.
| 구조 | 기준 | 후보 |
|---|---:|---:|
| flat | 8.178 | 7.740 |
| star | 11.595 | 10.901 |
| deep | 10.672 | 5.271 |
| balanced | 10.466 | 6.496 |
| groups | 11.065 | 6.409 |
| mixed | 11.944 | 6.747 |

pid 순 flat 4.172→4.221ms로 이점 없음(약 1.2% 차이). 전수 비교는 CPU 함수 비용이며 /proc I/O, Qt 프레임, 실제 시스템의 트리 분포가 아니다. 새로운 test_process_tree.py 회귀는 기존 Native apps CI에 포함. 재현: `python -B apps/native/tests/benchmark_process_tree_budget.py --baseline /path/to/base --candidate /path/to/candidate --shape deep --order name`.
