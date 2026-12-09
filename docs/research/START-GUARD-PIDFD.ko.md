# 시작 보호 프로세스의 SIGCHLD 차단 환경 pidfd
기준 main a71d92b0f9588771014f91f1316386182dcb86b1. launcher가 SIGCHLD를 차단하면 startup guard는 셸 수명 내내 0.2초마다 poll한다. 기존 supervisor의 pidfd 접근과 같은 패턴을 startup guard에 적용한다. SIGCHLD가 차단된 경우만 자식 pidfd를 selector에 등록; 성공 시 timeout 없이 wait. pidfd 없음/open 실패/등록 실패는 기존 0.2초 fallback. signal mask, 종료 signal dispatch, 기존 lock 및 child 종료 정책 불변. pidfd readiness를 signal socket으로 착각하지 않고 해당 socket이 ready일 때만 drain; 등록 실패 및 정상 종료 FD 회수.

Linux 컨테이너에서 _child 전체 함수 추출본으로 실제 Python 자식 + 실제 blocked SIGCHLD 사용: baseline 3/3 신규 테스트 실패(pidfd 미사용), 후보 3/3 통과, FD 수와 signal mask 유지. 1.1초 sleep child 3쌍 AB/BA: 기준 selector waits 11/10/10, empty wakes 10/9/9; 후보 waits 1/1/1, empty wakes 0/0/0. Python wrapper launch overhead 포함, elapsed 성능/전력 개선 비율 주장 없음. 정상 SIGCHLD 환경의 기존 무폴링 동작은 그대로. 전체 CI 및 실제 Wayland 장시간 전력 미검증.
```sh
python3 -B tests/test_session_start_guard.py
git show a71d92b0f9588771014f91f1316386182dcb86b1:companion-shell/standalone/session_start_guard.py >/tmp/mm-guard-base.py
python3 -B tests/benchmark_start_guard_pidfd.py --baseline /tmp/mm-guard-base.py --candidate companion-shell/standalone/session_start_guard.py
```
