# 공개 기술 연구 57 — 세션 감독: 차단된 SIGCHLD와 pidfd 대안

2026-12-07 · REC-P01/02 · [연구 36](PROCESS-SUPERVISION-PIDFD.ko.md). 신규 [#449](https://github.com/choru06/Marshmallow/pull/449) head 99dea5ea876d88b7240ef6092b7c4163cfac4228. 해당 PR 본문은 inherited SIGCHLD mask를 확인하여 차단된 경우만 최대 0.2초 selector 대기, 정상 환경 무폴링 유지, 실제 7/7 테스트를 보고한다. 이번 연구는 기존 PR을 대체하지 않고 pidfd readiness의 독립 비교를 수행했다.

## 실제 환경과 결과

Linux 6.18.64 x86_64, Python 3.13.5. 최초 일반 python으로 시작하니 thread 수 10, 메인 thread SIGCHLD를 막아도 wakeup FD가 때때로 readable이 되었고 pending assertion 및 차단 기대 assertion이 각각 실패했다. 이를 숨기지 않고 기록한다. 다른 thread의 signal delivery 가능성이 있으나 원인을 직접 추적하지 않았다. python -S로 시작해 실제 thread 수 1을 확인하고 다시 비교했다.

| 단일 스레드 fixture | SIGCHLD wakeup pipe (100ms) | pidfd readiness | wait code | pending SIGCHLD |
| --- | --- | --- | --- | --- |
| SIGCHLD blocked | false | true | 7 | true |
| SIGCHLD unblocked | true | true | 7 | false |

두 경우 실제 child 종료 코드를 얻었다. [signal(7)](https://man7.org/linux/man-pages/man7/signal.7.html)의 signal mask는 thread별, [pidfd_open(2)](https://man7.org/linux/man-pages/man2/pidfd_open.2.html)의 descriptor는 종료 시 poll 가능. Python wakeup fd는 signal handler 실행 경로와 관련되며 차단된 환경에서 무기한 selector가 항상 깨어난다고 보장할 수 없다.

```python
# python -S 로 실행 (single thread 조건 확인)
import os,signal,subprocess,sys,select
assert len(os.listdir('/proc/self/task'))==1
for blocked in (True,False):
    old=signal.pthread_sigmask(signal.SIG_BLOCK if blocked else signal.SIG_UNBLOCK,{signal.SIGCHLD})
    r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
    oldhandler=signal.signal(signal.SIGCHLD,lambda *_:None)
    oldfd=signal.set_wakeup_fd(w)
    try:
        p=subprocess.Popen([sys.executable,'-S','-c','import time;time.sleep(.05);raise SystemExit(7)'])
        fd=os.pidfd_open(p.pid)
        try:
            assert select.select([fd],[],[],2)[0]
            wake=bool(select.select([r],[],[],.1)[0])
            code=p.wait(timeout=2)
            print(blocked,wake,code,'pending',signal.SIGCHLD in signal.sigpending())
            assert wake!=blocked and code==7
        finally:os.close(fd)
    finally:
        signal.set_wakeup_fd(oldfd);signal.signal(signal.SIGCHLD,oldhandler)
        signal.pthread_sigmask(signal.SIG_SETMASK,old);os.close(r);os.close(w)
```

신뢰된 짧은 child만 실행한 실험이다. production의 child 예외 정리/kill/reap 및 signal 처리 소유권은 별도 보장한다. 실제 supervisor/컴포지터에서 영구 정체를 재현한 것은 아니다.

## 적용 gate

REC-S01: #449의 현재 conditional poll fallback 유지 및 실제 SIGCHLD mask·정상 무폴링·exit code 전달 CI를 확인.
REC-S02: 지원되는 Linux에서 selector pidfd 등록의 선택적 대안 검토. pidfd_open 실패 시 기존 검증된 signal/conditional timeout fallback, child reaping과 descriptor cleanup, 소켓 deadline 병합. pidfd readiness는 startup readiness가 아니다.
REC-S03: 멀티스레드 mask, child already exited, 다른 waiter/SIG_IGN/SA_NOCLDWAIT, pidfd 미지원, socket disconnect 및 logout once. OS signal mask를 임의 변경하지 않는다.
REC-S04: 실제 세션 login/lock/suspend 및 child exit와 old generation 응답의 회귀. 동일 UID나 pidfd를 전체 process sandbox로 취급하지 않는다.

현재 연구는 실제 syscall/signal 독립 fixture만 수행했고 #449의 코드 또는 main은 변경하지 않았다.
