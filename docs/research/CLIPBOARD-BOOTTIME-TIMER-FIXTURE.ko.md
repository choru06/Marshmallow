# 공개 기술 연구 64 — 클립보드 만료 timerfd 및 이벤트 수명

2026-12-07 · SYS-01 / REC-S02. [#450](https://github.com/choru06/Marshmallow/pull/450)은 merged 확인. 현재 main a976818edd3e0feafc6a40641b68d28797fbe3db의 [session_extras.py](https://github.com/choru06/Marshmallow/blob/a976818edd3e0feafc6a40641b68d28797fbe3db/companion-shell/session_extras.py#L124), blob 57743242a747d3b7d81c5a6ec2589e0f91dc0dd8. wait_clipboard는 pidfd+signal wakeup pipe, 유한 deadline에 BOOTTIME absolute timerfd, 미지원은 500ms polling, pidfd 미지원은 기존 timed wait. 기존 코드가 이미 유휴 폴링을 제거했으므로 새 감독 루프를 중복 제안하지 않는다.

## 실제 독립 timerfd 시험

Linux 6.18.64 x86_64 / Python 3.13.5. 실제 timerfd 생성·절대 deadline·select·8-byte counter를 확인.

| 조건 | 관측 |
| --- | --- |
| BOOTTIME now+80ms 절대 만료, 초기 10ms select | not ready |
| 이후 1초 상한 select | ready, 경과 80.09ms |
| one-shot read | expiration count 1 |
| 10ms periodic, 65ms sleep 후 read | expiration count 6 |
| timer disarm 후 30ms select | not ready |

단일 실제 실행. 경과 시간 및 periodic count는 scheduler에 따라 달라진다. [timerfd_create(2)](https://man7.org/linux/man-pages/man2/timerfd_create.2.html): BOOTTIME은 suspend 경과를 포함하는 시계이며 BOOTTIME_ALARM과 달리 시스템 wake-from-suspend를 보장하지 않는다. readiness는 one-shot 작업 하나를 완료했다는 뜻이 아니라 만료 이벤트에 대한 관측이다.

```python
import os,time,select,sys
fd=os.timerfd_create(time.CLOCK_BOOTTIME,flags=os.TFD_NONBLOCK|os.TFD_CLOEXEC)
try:
    t=time.clock_gettime(time.CLOCK_BOOTTIME)
    os.timerfd_settime(fd,flags=os.TFD_TIMER_ABSTIME,initial=t+.08)
    print('early',bool(select.select([fd],[],[],.01)[0]))
    assert select.select([fd],[],[],1)[0]
    print('elapsed',round((time.clock_gettime(time.CLOCK_BOOTTIME)-t)*1000,2))
    assert int.from_bytes(os.read(fd,8),sys.byteorder)==1
    os.timerfd_settime(fd,initial=.01,interval=.01);time.sleep(.065)
    print('periodic',int.from_bytes(os.read(fd,8),sys.byteorder))
    os.timerfd_settime(fd,initial=0)
    assert not select.select([fd],[],[],.03)[0]
finally:os.close(fd)
```

## 적용 gate

CLIP-E01: 기존 #450의 event-driven 코드 및 실제 6-test suite 유지. child exit와 expiration 동시 readiness, stop signal 및 expired emission ordering, wakeup fd 복구, descriptor error, deadline이 이미 지났거나 timerfd 미지원인 조건을 제품 fixture에서 확인한다. 현재 루프는 deadline을 먼저 확인하고 만료 시 return하므로 timerfd read 없이 종료하는 one-shot 설계다. 이 패턴을 반복 timer에 그대로 사용하지 않는다.
CLIP-E02: suspend/resume 후 expired 기록을 UI/clipboard store에서 즉시 비공개 처리, lock/owner generation 변경. 실제 절전·잠금·Wayland clipboard 검증이 필요.
CLIP-E03: clipboard 기록·텍스트·파일 선택 및 #475 내부 copy buffer는 서로 다른 권한과 수명. 사용자 원문을 benchmark/log/AI context에 자동 노출하지 않는다.
CLIP-E04: 실제 helper CPU/PSS/context switches 및 전체 시스템 power를 별도 측정. 기존 #450의 1.2초 context-switch 관측과 이번 timerfd 시간은 서로 다른 실험이다.

실제 clipboard 원문, wl-paste, 실제 suspend, wait_clipboard 원본 실행 및 제품 battery 성능은 미검증.
