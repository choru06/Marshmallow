# Disk scanner: 순위 진입 여부를 먼저 판단
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 모든 regular file에 표시용 dict를 만들고 allocated/logical heap 각각에 함수 호출 및 metric dict lookup을 수행했다. 두 독립적인 top-K 진입 조건을 스칼라로 먼저 판단하여 양쪽 탈락 시 dict 생성하지 않음. 각 heap에서 최신 방문 우선 동점 순서 유지(공유 sequence는 개별 heap 내 엄격 증가), 실제 파일 stat, 디렉터리 traversal, 취소, hardlink dedup, 카테고리 및 결과 구조 동일. 동일 점수에서는 기존과 같이 교체 필요.

Linux 컨테이너에서 저장소의 독립 모듈 disk_scan.py 전체를 옮겨 실행했다. real filesystem 90개 sparse/allocated 파일 full sort 비교, 203개 정렬된 실제 DirEntry fixture: 기준 row 생성 406회(회귀 1 실패), 후보 6회(2/2 통과).
8,000 files + 8 dirs, warm filesystem, 21쌍 AB/BA, 전체 결과 equality:
- mixed p50 25.786→24.386ms, p95 27.070→25.454ms.
- ties p50 27.718→27.599ms, p95 30.375→28.710ms.
실제 파일시스템이지만 합성 파일 구성, GUI나 실제 디스크 cold cache 결과 아님. 실기/전체 CI 미검증.
```sh
python3 -B -m unittest apps.native.tests.test_disk_rank apps.native.tests.test_disk_lazy_rank
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/disk_scan.py >/tmp/mm-disk-base.py
python3 -B apps/native/tests/benchmark_disk_rank.py --baseline /tmp/mm-disk-base.py --candidate apps/native/disk_scan.py
```
