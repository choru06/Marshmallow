# 프로세스 검색의 구조화된 후보 작업 절감
기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 일반 검색은 모든 PID를 문자열로 변환하고 상태 불일치 행도 그 비용을 지불했다. ASCII decimal만 canonical PID와 일치할 수 있으므로 query-only 분리, state 선필터, 단일 이름 term 빠른 경로, 혼합 검색의 이름 우선 및 지연 PID 변환을 적용. 숫자 단독 검색은 기존 PID-first shortcut 보존. 정렬 및 identity 계약 변경 없음.

Linux 컨테이너에서 원본/후보 search_text~filter_processes 구간 실제 코드를 실행 (FNV-1a UTF-16: 7702f437 / 234ac8fa). 4096행, 250개 결정적 혼합 query 및 추가 고정 query 결과 동일. PID conversion 회귀 기준 4 subcase 각각 4096회(실패), 후보 각각 0회(통과). 후보 3 tests 통과. 실제 Python 함수 A/B 교대 60쌍 p50/p95 ms (한 그룹 전체):
- 이름/상태 4 query: 4.138/5.406 → 2.295/3.469
- 혼합 3 query: 3.285/4.100 → 2.275/2.793
- 숫자 3 query: 3.170/4.435 → 2.882/4.426
합성 데이터이며 Qt end-to-end, /proc I/O, 전력 수치 아님. 로컬 extraction은 reference로 기준 함수를 사용했고 저장소 테스트는 독립적인 단순 reference 구현을 포함한다. 전체 모듈/CI 미실행.

```sh
python3 -B -m unittest apps.native.tests.test_process_query_partition
git show 8c1df618aee53ad01af8330087ff28e29db6db86:apps/native/processes.py >/tmp/mm-process-base.py
python3 -B apps/native/tests/benchmark_process_query_partition.py --baseline /tmp/mm-process-base.py --candidate apps/native/processes.py
```
#1300은 tree sort budget, #1310은 /proc observation; 별도 search 변경.
