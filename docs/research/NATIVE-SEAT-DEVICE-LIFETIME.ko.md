# 공개 기술 연구 67 — 독립 libseat 세션 및 장치 FD 소유권

2026-12-07 · LEASE-04 / REC-S04. 신규 [#471](https://github.com/choru06/Marshmallow/pull/471) head a7cea6b7fad7f3db10fc1f61d5e625c901dc9c25, #460 기반. [native_session.rs](https://github.com/choru06/Marshmallow/blob/a7cea6b7fad7f3db10fc1f61d5e625c901dc9c25/compositor/src/native_session.rs) blob 584de04e00a200580ec88f0332cb7592b7ad9bda. 이전 연구 60의 native VT 단계가 실제 구현 후보로 등장했다. native-session opt-in feature, 명시된 DRM primary/evdev 장치만 libseat를 통해 열고 기존 직접 GLES/atomic KMS를 사용한다. 자동 장치 탐색/hotplug/multi-output/GBM/VT resume은 아직 구현되지 않았다.

## 코드 정적 경계

SeatDevice::open은 canonical path 및 primary node와 active session 확인, libseat FD를 얻고 try_clone_to_owned로 KMS File에 전달, O_NONBLOCK 설정. Drop은 broker 원본 FD를 session.close로 반환한다. register의 PauseSession은 backend.pause_native와 fail_kms, 입력 event는 active session 및 backend not failed에서만 전달한다. 주석에 따르면 Smithay 0.7이 pause callback보다 먼저 acknowledge하므로 자동 resume하지 않는 설계. upstream 동작을 실제 실행 확인하지 않았으며 현재 보수적인 종료 계약을 유지한다.

## 실제 독립 FD 시험

Linux 6.18.64, Python 3.13.5. libseat library lookup=None, libinput.so.10과 libdrm.so.2 발견, /dev/dri 및 /dev/input 없음. 실제 seat 열기나 input 접근은 하지 않았다. 익명 pipe의 read FD를 dup해 open file description과 descriptor flags를 검증했다.

| 조작 | 원래 FD | 복제 FD |
| --- | --- | --- |
| 초기 O_NONBLOCK | false | false |
| 복제 FD에서 O_NONBLOCK 설정 | true | true |
| 복제 FD의 inheritable만 true | CLOEXEC true | CLOEXEC false |
| 원본 close 이후 | 닫힘 | 실제 X 읽기 성공 |

```python
import os,fcntl,ctypes.util
r,w=os.pipe();d=os.dup(r)
try:
    print('before',bool(fcntl.fcntl(r,fcntl.F_GETFL)&os.O_NONBLOCK),
          bool(fcntl.fcntl(d,fcntl.F_GETFL)&os.O_NONBLOCK))
    fcntl.fcntl(d,fcntl.F_SETFL,fcntl.fcntl(d,fcntl.F_GETFL)|os.O_NONBLOCK)
    assert fcntl.fcntl(r,fcntl.F_GETFL)&os.O_NONBLOCK
    os.set_inheritable(d,True)
    assert not os.get_inheritable(r) and os.get_inheritable(d)
    os.set_inheritable(d,False)
    os.close(r);r=None;os.write(w,b'X');assert os.read(d,1)==b'X'
finally:
    for fd in (r,w,d):
        if fd is not None:os.close(fd)
print({x:ctypes.util.find_library(x) for x in ('seat','input','drm')})
```

[dup(2)](https://man7.org/linux/man-pages/man2/dup.2.html): 복제 FD는 open file description의 status flags를 공유하며 descriptor flags는 별개다. pipe의 원본 close가 복제 FD를 닫지 않는 결과를 실제 DRM broker revoke와 동일시하지 않는다. DRM master/lease 권한 및 libseat의 backend-specific revocation은 별도이며 FD가 열려 있다는 사실만으로 권한 유효성을 판단하지 않는다. [libinput API](https://wayland.freedesktop.org/libinput/doc/latest/api/group__base.html)의 suspend/resume는 context/device lifecycle과 별개로 검증해야 한다.

## 다음 gate

SEAT-N01: native feature stable/MSRV --locked build 및 default build, actual libseat notifier 순서, broker/device close exactly-once 및 KMS File duplicate drop order. pending page flip/fence/capture cleanup, pause 후 새 commit/disable 금지.
SEAT-N02: 실제 dedicated seat/VT의 명시 device/connector에 한정한 opt-in test. active output 거부, permission denial, session pause/revoke, input event gate 및 pressed keys/buttons/touch/grab cleanup. 사용자 실제 주 세션 takeover 금지.
SEAT-N03: resume은 신규 generation/권한 재확인/장치 재open/renderer·KMS 상태 재구축 및 lock-safe redraw가 증명되기 전에는 미지원. udev/hotplug, multi-output, device loss 및 old event discard 추가.
SEAT-N04: 실제 input/seat/GPU 없는 환경은 unavailable. 다른 장치 직접 open, 강제 master, root 실행으로 우회하지 않는다. #460 lease와 #471 native session은 각각 권한 owner와 cleanup 계약을 유지한다.

이번 연구는 원본 정적 분석 및 실제 Linux FD의 독립 시험이다. cargo/libseat/evdev/DRM 및 실제 VT 전환은 미검증.
