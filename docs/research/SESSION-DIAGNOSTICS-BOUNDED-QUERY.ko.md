# 세션 진단의 D-Bus 응답 경계
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 query는 subprocess.run(capture_output=True)로 stdout/stderr를 무제한 수집하며 deadline은 suspend를 제외한 monotonic clock이고 JSON 파싱 이후 재검증이 없었다. 진단 전용 stdout 256KiB 제한, stderr 폐기, BOOTTIME 공통/개별 deadline, 250ms 상대 wait, 200ms bounded reap, UTF-8 및 JSON 중첩 32단계와 중복 key 거절을 적용. --auto-start=no 유지, 독립 서비스 관측/기존 응답 형태 유지. #1419의 공통 bridge 코드와 충돌하지 않도록 독립 diagnostic 경로만 변경. 실제 D-state 종료나 spawn 자체의 hard deadline을 보장하는 것은 아니다.

CPython 3.13.5 Linux: 독립 query/capture 함수 6/6 테스트 통과. 실제 Python child stdout 정확한 한도 및 초과, 1MiB stderr 폐기, nonzero/EOF 전후 timeout, FD 회수; mock clock/정체 reap; 3000 nesting, 중복 key와 escaped string. 초기 fixture에서 Python 3.13 JSON이 3000 nesting을 수락해 명시적 lexical depth 제한을 추가했다. 실제 dbus-run-session의 busctl NameHasOwner 존재/부재 각각 정상 응답 true/false. 임시 bus는 현재 root container에서 실행했고 Wayland/실제 fcitx/portal은 미검증. 기존 test_session_diagnostics.py에서 transport mock seam을 이동하고 새 tests 추가. 전체 checkout/CI 미검증.

재현: python3 -B tests/test_session_diagnostics.py
