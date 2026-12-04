# 공개 기술 연구 36 — 프로세스 수명·장애 복구·pidfd supervision

2026-12-04 · REC-01 / SYS-01 · [시스템 서비스](SYSTEM-SERVICE-EVENT-CONTRACTS.ko.md) · [배포 복구](RELEASE-RECOVERY-SUPPLY-CHAIN.ko.md)
Linux 6.18.64 x86_64, Python 3.13.5. 실제 child process 3개의 pidfd, readiness, exit status 및 timeout 이후 signal 전달을 시험. 시스템 서비스 설치 및 재시작은 하지 않았다.

## 공개 근거

- [pidfd_open(2)](https://man7.org/linux/man-pages/man2/pidfd_open.2.html): PID에 대한 process descriptor, poll/select 가능한 종료 상태, 일반 PID 문자열의 재사용 문제와 구별.
- [pidfd_send_signal(2)](https://man7.org/linux/man-pages/man2/pidfd_send_signal.2.html): 열린 process descriptor가 가리키는 대상에 signal 전달, 권한 검증은 별개.
- [systemd.service](https://www.freedesktop.org/software/systemd/man/257/systemd.service.html) 및 [systemd.unit](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html): Restart, RestartSec, TimeoutStopSec, StartLimitIntervalSec/StartLimitBurst. service restart와 사용자 작업의 재실행은 다른 문제.

## 직접 실행

| 사례 | 관측 |
| --- | --- |
| child exit 0 | pidfd readable, wait 반환 0 |
| child exit 7 | pidfd readable, wait 반환 7 |
| child sleep 10초, 20ms 대기 | readable 아님 |
| 동일 child에 pidfd SIGTERM | readable, wait 반환 -15 |

PID 1은 supervisord이며 systemctl --user is-system-running은 offline을 반환했다. 따라서 systemd user unit 실제 재시작, watchdog, cgroup cleanup 검증은 미실행이다. select readability는 readiness/health check가 아니라 이 fixture에서의 종료 관측이다.

```python
import os,subprocess,sys,select,signal
for code in (0,7):
    p=subprocess.Popen([sys.executable,'-c',f'import time;time.sleep(.05);raise SystemExit({code})'])
    fd=os.pidfd_open(p.pid)
    assert select.select([fd],[],[],2)[0]
    r=p.wait(timeout=2);os.close(fd);assert r==code
    print('pidfd ready exit',r)
p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(10)'])
fd=os.pidfd_open(p.pid)
assert not select.select([fd],[],[],.02)[0]
signal.pidfd_send_signal(fd,signal.SIGTERM)
assert select.select([fd],[],[],2)[0]
r=p.wait(timeout=2);os.close(fd);assert r==-15
print('timeout then SIGTERM',r)
```

신뢰된 단일 child 시험. production은 모든 예외 경로에서 close/reap, 타임아웃, descendant 및 process group/cgroup 정리, platform feature detection을 보장해야 한다. PID 숫자만 가지고 오래된 프로세스를 kill하지 않는다.

## 자가 복구 설계

- 기존 BridgeProcess/standalone daemon의 backoff 및 sessionEpoch 계약을 유지한다. shell/daemon/preview worker를 역할별로 분리하고 필요한 경우 systemd user manager로 관리한다. 두 supervisor가 동일 child를 독립 재시작하지 않도록 소유권을 명시.
- starting → ready(실제 handshake/capability) → degraded → stopping/exited → bounded retry 또는 quarantined. process 생존 자체를 ready로 판단하지 않는다. 정상 사용자 종료는 임의 재시작하지 않는다.
- 시작 실패 횟수, rate limit, 증가하는 지연, 안정 구간에서 counter 초기화. 실제 시스템에서 임계값을 측정/설정하고 반복 충돌 시 기본 UI/기능 제한 및 수동 복구를 제공.
- 재시작 시 generation 증가, 오래된 응답/AI lease/작업 target 폐기. 완료 여부가 확인되지 않은 사용자 action은 자동 재전송하지 않는다. read-only snapshot은 재조회 가능. 설치/메모/파일 저장은 별도 journal/CAS/복구 계약으로 보호.
- 로그는 exit kind/코드/backend/revision/시간/횟수 및 redacted diagnostic 위주. 사용자 파일 내용, command line secret, 환경변수 및 clipboard 원문 기록 금지.

REC-P01: 기존 daemon별 readiness/owner/timeout 및 정상 종료 구분.
REC-P02: 실제 systemd user session에서 restart rate limit, watchdog, signal 및 자식 cleanup. systemd 없는 환경의 fallback 별도.
REC-P03: IPC disconnect/partial frame, session generation, crash 이후 사용자 action 미재생.
REC-P04: 24시간 crash/reconnect stress와 memory/FD/process leak 계측.

pidfd의 실제 child 종료/신호 동작은 검증했으나 자동 재시작 엔진이나 기존 마시멜로 서비스는 실행하지 않았다.
