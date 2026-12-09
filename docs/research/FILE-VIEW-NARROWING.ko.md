# 파일 탐색의 검색 후보 범위 재사용

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. 탭별 정렬 및 이름 정규화 캐시는 이미 있으나 매 검색마다 전체 최대 5000개 행을 다시 검사한다. 동일 행 목록·정렬·숨김·분류 상태에서 새 NFC/casefold 문자열이 이전 문자열을 포함할 때만 이전 후보의 부분집합을 검사한다. Unicode 조합 및 backspace에서 조건 불충족 시 전체 검사. 한 탭에 최대 하나의 비어 있지 않은 검색 결과 tuple만 유지하고 호출자에는 독립된 list를 반환한다. 읽기 전용 row만 재사용; 변경된 파일 승인 매핑은 snapshot으로 교체하며 변경 행/탭 탐색에서 캐시를 폐기한다.

## 작성 시점 검증 (Linux CPython, repo 전체 checkout 아님)
GitHub 소스의 순수 filter_rows/BrowserTab 관련 구간을 로컬에 복원하여 FNV-1a 일치 확인(기준 d2a0b77c/c8cd832e, 후보 85f364a9/20f37fbe). 새 회귀 조건은 기준에서 5000개 전수 검사 7회로 실패, 후보에서 5000,92,92,92,92,92,92로 통과. 정렬 3×숨김 2×분류 4×검색 15개 + 동일 결과 list 변이/스냅샷 변경과 승인 매핑 교체를 실제 함수로 확인.

5000개 혼합 파일 합성 데이터, 동일 Python 프로세스 안에서 양쪽 함수 교차 40회(1회 워밍업), 한글 혼합 검색 9단계(이름 인덱스 초기화 포함), 결과 일치:
- 기준 p50 5.308 ms / p95 5.908 ms / max 6.600 ms
- 후보 p50 1.444 ms / p95 1.609 ms / max 1.706 ms
- p50 약 72.8% 감소. Qt 프레임, 실제 파일시스템 I/O 또는 전체 앱 성능 수치 아님.

전체 모듈 재현: `python -B -m unittest apps.native.tests.test_files_search_narrowing`, `python -B apps/native/tests/benchmark_file_view_narrowing.py --baseline /path/to/base --candidate /path/to/candidate`. Native apps CI의 test_files*.py에 새 회귀 포함. 전체 저장소 Git clone/DNS 제한 때문에 정식 모듈 전체 테스트와 Qt 실기 검증은 미실행.
