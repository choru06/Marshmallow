# Intel PMU syscall binding reuse
기준 a71d92b0f9588771014f91f1316386182dcb86b1. _open_event는 매 이벤트마다 CDLL(None,use_errno=True) 및 syscall.restype를 다시 초기화한다. 성공한 binding 하나를 지연 캐시하고 각 호출의 perf_event_attr, syscall 번호, descriptor ownership, errno 및 flags는 그대로 유지한다. 동시 최초 접근에서는 lru_cache가 중복 초기화할 수 있지만 정상 warm 경로는 공유한다. 초기화 실패는 캐시하지 않는다. 새 FD나 장치 핸들을 보존하지 않는다.

Linux CPython 3.13.5 x86_64에서 실제 perf_event_open을 64회씩 60쌍 AB/BA 교대로 호출: 커널은 모두 EACCES(13). 원본/후보 errno 동일, 64회 CDLL 호출→1회(첫 batch), p50 0.798066→0.163311ms, p95 3.379428→0.274276ms. 추가 8 thread ×64회 모두 errno 13 유지. 정확한 attr/argument layout, 초기화 실패 재시도, 동시 thread-local errno를 검증하는 신규 3 tests는 추출 함수에서 통과. 실제 GPU counter read/성능 또는 whole sample 개선율은 아님. 기존 test_process_intel_groups.py CI 실행 경로 유지.

재현: python3 -B -m unittest apps.native.tests.test_process_intel_groups
 git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/native/process_intel.py >/tmp/mm-intel-base.py
 python3 -B -m apps.native.tests.benchmark_intel_perf_binding --baseline /tmp/mm-intel-base.py
