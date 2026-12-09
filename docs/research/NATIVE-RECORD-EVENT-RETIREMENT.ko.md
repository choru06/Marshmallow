# Native recording event retirement

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. CLOCK_MONOTONIC 기반 105초 한도는 suspend 중 진행되지 않으며, select가 반환된 직후 및 이미 수신한 여러 event 사이에서 deadline/parent abort가 재검증되지 않는다. CLOCK_BOOTTIME 및 동일 deadline을 send/receive/각 event 전에 확인하고 남은 시간으로 I/O timeout을 제한한다. 기존 프로토콜·녹화 요청·stop/cancel·경로 검증 그대로. 이미 compositor가 게시한 파일 자체를 취소하는 변경은 아니다. 실제 녹화 compositor의 clock은 별도 정책이다.

검증: 실제 Linux socketpair/pipe와 mock BOOTTIME을 사용하는 CPython unittest. 기존 production blob 6e93d2e9db9d30297ae9e7f1478a11ad30cb1b20과 기존 테스트 blob 2bd166a72356fd0611fb205a6ff6714f4625156d 로컬 hash 일치. 기존 5개 + 신규 4개 테스트, main에서 4 failure (2 subtest 포함), 개선 9/9 PASS. 후보 blob 332e0fbac0624498b7a714f4bdecef9d71c50150, CI가 직접 실행하는 기존 테스트 파일에 통합한 최종 테스트 blob 5eea48a17ecbeeb5069ef6a3ff9e4df7e3b438cd. 통합 후 동일 9/9 PASS. 실제 suspend/Wayland 녹화는 미실행.

```sh
python -B tests/test_native_record.py -v
```
