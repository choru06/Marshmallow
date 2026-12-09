# Session supervisor: recover from pidfd registration failure

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. SIGCHLD가 차단된 환경에서 supervisor는 pidfd를 열고 selector에 등록하여 polling을 끈다. pidfd open 성공 뒤 selector.register OSError는 기존 코드에서 finally의 terminate로 이어져 건강한 compositor를 종료할 수 있었다. startup guard의 기존 fallback 방식과 맞춰 등록 실패 시 fd를 닫고 이미 마련된 200ms bounded child.poll()을 유지한다. 정상 pidfd/signal 경로의 idle polling은 추가하지 않으며 child signal mask, IPC, SIGKILL 금지 정책을 유지한다.

검증: 로컬 production base hash c4d0ee8f19a47987d8a575d572135f7dc1e8e62f 일치. 실제 Linux pidfd, SIGCHLD mask, subprocess, selector를 사용하고 register에만 OSError를 주입. main에서 OSError 재현, 후보 48a5029c5f5a4e6d01e85eb373b13f5257aecd50에서 child 정상 exit 7, polling 0–0.2s, fd closure, mask 보존, socket directory cleanup 모두 PASS. Python 3.9 grammar PASS. 같은 시나리오를 기존 CI test_session_supervisor.py에 추가. 전체 repository/Wayland compositor 실행은 미검증.

```sh
python -B tests/test_session_supervisor.py
```
