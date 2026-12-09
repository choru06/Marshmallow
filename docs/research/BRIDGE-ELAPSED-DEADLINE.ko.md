# 공통 CLI의 절전 포함 deadline 및 회수 경계
기준 main a71d92b0f9588771014f91f1316386182dcb86b1. #1360 통합 이후에도 monotonic 시간 제한은 suspend를 포함하지 않으며 Popen context exit는 무제한 wait를 수행한다. CLOCK_BOOTTIME 기준 절대 deadline, 최대 250ms 상대 wait, read/EOF/종료/성공 반환 재검증, 직접 자식의 최대 200ms reap 시도로 변경. 기존 8MiB 합산 제한, locale, 오류 형태, 동작 재시도 금지 유지. 커널의 실제 D-state 종료나 process spawn 자체의 hard deadline을 보장하는 것은 아니다. 종료하지 않은 자식은 OS/Popen의 이후 회수에 맡기며 추가 signal/다른 PID 종료를 하지 않는다.

검증: Linux CPython 컨테이너에서 main/candidate output 함수 및 신규 4 test를 추출 실행. baseline 3 failures(ready pipe/EOF 이후 절전 clock, 무제한 context wait), candidate 4/4 통과. 절전/커널 정체는 mock, 정상 UTF-8/시간 초과는 실제 Python 자식 프로세스. 전체 checkout 및 실제 suspend/driver 장애는 미실행.
재현: `python3 -B tests/test_bridge_output_bounds.py` (기존 6 + 신규 4). CI의 기존 runtime recovery 경로 유지.
