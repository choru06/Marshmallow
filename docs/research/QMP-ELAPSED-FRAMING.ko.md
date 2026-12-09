# QMP 송수신 elapsed deadline과 선형 프레이밍
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 blocking sendall/recv timeout은 suspend 중 정지한 상대 대기 이후 커널 송신을 수행할 수 있다. 단독 소유 소켓을 nonblocking으로 전환; EAGAIN 시 최대 250ms poll 및 elapsed deadline 재검증 후 진행; partial send는 남은 바이트만 쓰며 deadline/오류 시 기존 action의 close/no-retry 정책 유지. clock check와 syscall 사이의 원자적 보장이나 이미 전송된 명령 취소는 아님. 또한 이미 검사한 prefix를 다시 탐색하지 않고 bytearray slice의 추가 bytes 복사를 제거한다. 64KiB frame, 128 event, UTF-8/JSON/ID/command 계약 불변.

CPython 3.13.5, 전체 qmp.py 원본/후보 FNV-1a UTF-16 0c47f2be/a16882b4, CompatError는 실제 core.py와 같은 ValueError subclass만 fixture로 제공. 신규 4 테스트: baseline 2 실패(33,652,748 검사 바이트 및 mock late send), 후보 4/4 통과. 실제 Unix socketpair 교환 및 timeout, fragment/coalesced/정확 한도, partial send+elapsed mock. 64KiB fixture, 교대 9/30/30쌍, p50 ms:
- 1 byte 56.630→33.505
- 64 bytes 1.029→0.676
- 4096 bytes 0.112→0.105
합성 recv fragmentation이며 실제 QEMU throughput/절전 아님. CI compat 전체 discovery.
```sh
python3 -B -m unittest apps.compat.tests.test_qmp_transport_boundary
git show a71d92b0f9588771014f91f1316386182dcb86b1:apps/compat/qmp.py >/tmp/mm-qmp-base.py
python3 -B apps/compat/tests/benchmark_qmp_framing.py --baseline /tmp/mm-qmp-base.py --candidate apps/compat/qmp.py
```

추가 회귀 검증: 기존 deadline 5 및 response contract 5 테스트를 실제 소켓 fixture에서 실행. 첫 실행에서 만료 응답을 읽지 않고 닫을 때 정상적으로 발생 가능한 peer ECONNRESET을 기존 fixture가 실패로 간주하는 2건 발견. 의도적으로 만료시킨 응답에서만 BrokenPipe/ConnectionReset 허용, 명령 목록 및 폐기/재시도 금지 검증 그대로 유지. 조정 후 10/10 통과. 실제 AF_UNIX socket send queue 8128 bytes 포화 상태에서 5회 50.36–51.47ms 내 종료, 상대가 받은 데이터는 기존 filler뿐(추가 command byte 0). 이 상황을 신규 다섯 번째 테스트로 추가, 신규 5/5 통과. 총 15 tests (추출 모듈/로컬 fixture), 전체 CI는 대기.
