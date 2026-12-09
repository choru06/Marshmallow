# Month recurrence cell index
기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 월 반복 일정이 42일 grid를 매번 전수 탐색하는 비용을 제거한다. 월 반복 일정이 실제로 있을 때에만 day-of-month별 셀 위치를 구축하며, 42일 grid에서 동일 숫자는 최대 2개다. lo/hi inclusive, 29/30/31일이 없는 달 건너뛰기, 범위 밖 셀 count 0, 일정 정렬/agenda limit, 주간 경로 및 SQL은 유지. 외부 의존성 없음.
## 실제 SQLite 검증
CPython 3.13.5/SQLite 3.46.1, GitHub production view 함수 원본/후보 FNV-1a 259c1b16/a87cc24 일치 확인. 실제 constructor/transaction/civil/view_days/occurs_on 및 PrivateStorageIdentity 포함 최소 모듈. 신규 RED 1 failure(84,000 number reads) → GREEN 3/3(42 reads). 4×2 mixed/dense/sparse/monthly view 및 71×2 seeded/경계 월·주간 view exact equality against per-day oracle (151 views including access-count test). 1900/2000/2100 leap, 월말, 범위 시작/종료, agenda limit 유지. 전체 checkout/Qt/CI 미실행.
## 전체 CalendarStore.view 2,000 rows, 동일 DB
6 paired warmups 후 51 AB/BA pairs per mode, perf_counter_ns; baseline/candidate result exact. P50 ms:
|mode|baseline|candidate|
|---|---:|---:|
|dense daily|8.495|8.475|
|sparse none|7.963|8.006|
|monthly|12.064|8.739|
|mixed|10.288|9.485|

monthly 1.38×, mixed 1.08×; dense/sparse essentially unchanged. 독립 첫 실행에서도 monthly 11.650→8.322 (1.40×), mixed 9.562→8.570. 실제 UI 응답 시간이나 FPS 아님.
```sh
git show 6e0fc25924f6a6250a04f371ccce7c80951d0bc1:apps/native/calendar_core.py >/tmp/calendar-old.py
python -m unittest discover -s apps/native/tests -p test_calendar_month_index.py -v
python -m apps.native.tests.benchmark_calendar_month_index /tmp/calendar-old.py
```
