# 독립 세션 compositor IPC 출력 경계

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. MIT `companion-shell/standalone/compositor_ipc.py`는 기존 MAX_OUTPUT_BYTES=262144를 subprocess.run(capture_output=True)가 stdout/stderr 전체를 메모리에 보관한 뒤 적용했다. stderr도 표시 글자 수만 제한했다. 잘못된 helper는 메모리와 응답 시간을 불필요하게 소비할 수 있다.

대안: 임시 파일로 redirect하면 메모리는 절감하지만 디스크 쓰기가 제한되지 않는다. 스트림 하나씩 읽으면 다른 pipe가 채워져 교착할 수 있다. Linux 표준 라이브러리 selectors로 두 pipe를 독립적으로 drain, 각 256 KiB 저장 상한 및 추가 1 byte 판정, 64 KiB 이하 read. EOF 이후에도 같은 monotonic deadline으로 wait; timeout, cap 초과 및 예외 발생 시 직접 시작한 child만 kill/reap한다. process group이나 외부 daemon을 signal하지 않는다. 정상 JSON/argv/exit error 형식과 GPL compositor의 별도 프로세스 경계 보존. 의도적 계약 변경: stdout/stderr 초과는 즉시 해당 오류, invalid/nonfinite/None timeout은 실행하지 않고 invalid timeout. 과대 출력이 exit error/timeout보다 먼저 검출되면 크기 오류가 우선. 새로운 외부 코드/의존성 없음.

## 실제 검증

Git blob SHA로 원본 모듈과 전체 unittest 파일을 byte-for-byte 복원했다 (74f834994077e403d29dc74046656f81dfb31bce, d0898a112f5d9e8d2f3efe2b1a04757c0c125608). Python 3.13.5, Linux. 실제 subprocess executable fixtures를 추가한 RED 17/19 (stdout/stderr limit 초과 시 기존 timeout). 별도 invalid-timeout RED 0/1. 최종 `python -B -W error::ResourceWarning tests/test_compositor_ipc.py -v` 20/20, 0 failures, 3.269s. 정확한 상한 2 streams, timeout after EOF, trickle output, child reap 및 기존 13 테스트 유지.

후보 blob: 352e63f79c250c392bb6ae1d334c8a9eb475e170, 9eed291ba169da83e86db9d37e6d28a10a21bb7e.

5 paired trials, one warmup, 각각 새 Python process에서 query 측정, Linux ru_maxrss(KiB, helper process 자체). 32 MiB synthetic stdout fixture (64 KiB writes 512회, 기존/후보 모두 reply too large). 아래 값은 container의 높은 startup RSS/스케줄링 영향을 포함하며 실기기 UI 성능 주장 아님.

| fixture | 기존 median ms / peak KiB | 후보 median ms / peak KiB |
| --- | ---: | ---: |
| 정상 JSON | 684.973 / 95628 | 654.757 / 95756 |
| 32 MiB reply | 776.462 / 161040 | 518.048 / 96012 |

Raw normal baseline: [[746.217,95628],[789.627,95636],[684.452,95624],[684.973,95632],[625.358,95500]], candidate: [[643.59,95884],[654.757,95760],[650.439,95756],[662.169,95756],[709.042,95756]]. Large baseline: [[736.677,161048],[788.214,161040],[776.462,161036],[682.889,161032],[824.434,161160]], candidate: [[492.657,96016],[517.678,96012],[570.162,96012],[518.048,96012],[541.883,96012]]. 전체 checkout/실제 compositor 및 CI는 미실행.
