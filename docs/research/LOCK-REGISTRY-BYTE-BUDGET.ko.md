# Wayland lock capability registry byte budget
기준 a71d92b0f9588771014f91f1316386182dcb86b1. MAX_MESSAGES=8192만으로는 최대 길이 65532-byte frame을 수천 번 처리할 수 있다. 읽기 전용 capability probe에 2MiB 누적 frame byte 한도 추가. frame header에서 declared length를 검사해 초과 body를 기다리지 않으며 sync 이후 read-ahead는 계산하지 않는다. recv 한 번 최대 64KiB와 기존 message/time limit 유지. 실제 registry가 2MiB를 넘으면 보수적으로 unavailable로 판정한다. 잠금/인증/절전 실행에는 변경 없음.

로컬 CPython 3.13.5에서 원본/후보 messages/session_lock_advertised 추출본 비교: 2,401,020-byte stream(42 frames)은 기존 True, 후보 byte limit rejection. 64KiB fixture recv 호출 37→32; 실제 Unix socketpair 정상 및 초과 재현, exact limit/read-ahead/split/header-only early rejection 및 message cap 테스트 4/4. 실제 Wayland compositor 미검증. 기존 tests/test_native_lock.py에 추가(기존 runtime-recovery workflow).

재현: python3 -B tests/test_native_lock.py
