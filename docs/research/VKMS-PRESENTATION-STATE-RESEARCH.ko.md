# 공개 기술 연구 51 — VKMS 비동기 presentation과 잠금 epoch 경계

2026-12-07 · COMP-S06 / MOT-F03 / REC-P03. [#424](https://github.com/choru06/Marshmallow/pull/424) head b62475d8fe1937eea8c1fc2fac6c74c20e1b4227, [#401](https://github.com/choru06/Marshmallow/pull/401) head 3b7f888d991d05b239569b14bee02cd9cc1fc47f. 본 연구는 두 PR의 실제 공개 소스/설명과 독립 상태 모델을 검증하며 Rust 실행은 하지 않았다.

## 현재 경계

[#424 drm_probe.rs](https://github.com/choru06/Marshmallow/blob/b62475d8fe1937eea8c1fc2fac6c74c20e1b4227/compositor/src/drm_probe.rs#L618) blob 5a6d2f6d82997d3eb3eb3f4e08c1f26df8043d60. pending 상태면 present가 WouldBlock, poisoned이면 재사용 거부. next=1-front에 복사 후 NONBLOCK|PAGE_FLIP_EVENT 제출, 3초 deadline. completion은 CRTC, pending, sequence progression 및 monotonic timestamp 조건, plane framebuffer를 검증한 다음 front 교체. 실패는 poisoned 상태를 표시. #424의 본문은 lock epoch와 제출별 presentation feedback 보관/폐기를 설명한다. #401은 잠금/커서/DnD frame callback, 실제 렌더된 surface feedback 등 6개 기존 PR을 통합한 별도 후보다. 서로 겹치는 render.rs의 동작을 최신 통합 후보에서 보존해야 한다.

[DRM KMS](https://docs.kernel.org/gpu/drm-kms.html), [Wayland presentation-time](https://wayland.app/protocols/presentation-time): frame callback은 그리기 pace 힌트, presentation feedback은 실제 표시 결과. 성공한 atomic submit, client frame callback, 실제 page flip completion 및 lock confirmed를 구분한다. 가상 VKMS에서 물리 출력의 HW_CLOCK/HW_COMPLETION을 보장하지 않는다.

## 독립 상태 공간 모델 실제 실행

8단계, 7종 사건, 각 depth에서 동일 상태를 deduplicate하여 모든 도달 상태를 전개했다. 2,380개 상태 전이, 마지막 depth 163개 서로 다른 상태. Python 3.13.5. 다섯 불변식을 모든 전이에서 assertion했다. 실제 Rust 알고리즘을 복제한 것이 아니라 필요한 독립 계약의 축약이다.

```python
# front, pending, dirty, poisoned, lock_epoch, submitted_epoch, confirmed
seen={(0,None,True,False,0,None,False)};transitions=0
for step in range(8):
    nxt=set()
    for f,p,d,z,e,se,l in seen:
        for event in ('dirty','submit','complete','timeout','lock','unlock','badcompletion'):
            F,P,D,Z,E,S,L=f,p,d,z,e,se,l
            if event=='dirty':D=True
            elif event=='submit' and p is None and d and not z:P=1-f;D=False;S=e
            elif event=='complete' and p is not None and not z:
                F=p;P=None;L=l or (se==e and e%2==1);S=None
            elif event in ('timeout','badcompletion') and p is not None:Z=True
            elif event=='lock' and e%2==0:E+=1;D=True;L=False
            elif event=='unlock' and e%2==1:E+=1;D=True;L=False
            assert P is None or P!=F
            assert not L or E%2==1
            if z:assert Z
            if event=='submit' and p is not None:assert (F,P)==(f,p)
            if event=='complete' and p is not None and se!=e:assert L==l
            nxt.add((F,P,D,Z,E,S,L));transitions+=1
    seen=nxt
print(transitions,len(seen))
```

| 불변식 | 결과 |
| --- | --- |
| pending buffer와 front 구분 | 통과 |
| 잠금 확정은 활성 epoch에만 | 통과 |
| poisoned 상태 자동 해제 금지 | 통과 |
| busy 중 새 submit이 buffer identity를 바꾸지 않음 | 통과 |
| 이전 epoch completion이 새 잠금을 확정하지 않음 | 통과 |

모델은 real time, u32 wrapping sequence/CRTC/FB, kernel ioctl 및 event ordering, actual lock surface visibility, thread race, output hotplug, session pause, feedback object lifetime 및 cleanup을 모델링하지 않는다. 2380은 독립 model transition이지 테스트 케이스 2380개 또는 Rust coverage가 아니다.

## 실기기 및 통합 gate

- VKMS-R01: #401/#424/#432의 겹치는 render/state/lock/backend를 통합 후 동일 head의 실제 cargo test와 MSRV, headless Wayland client 및 VKMS 시험. 현재 #401/#424/#432 build-test/msrv success를 확인했지만 서로 다른 head이며 전체 CI 성공이 아니다.
- VKMS-R02: 지연/중복/다른 CRTC/오래된 sequence, 32bit wrap, timestamp clock, EAGAIN, watchdog, submit 실패, 종료 및 feedback exactly-once discard. timeout 이후 실제 커널이 buffer를 읽는 상황의 cleanup을 검증하고 강제 재사용 금지.
- VKMS-R03: lock 요청→submit→unlock/재lock→old completion, lock client 사망, cursor/DnD/recording, 외부 출력/VT 전환. 실제 안전한 장면 확인 없이는 locked를 확정하지 않는다. 실제 잠금 및 물리 하드웨어는 별도.
- VKMS-R04: output별 pending/clock/scene generation과 multi-output completion, hotplug 시 상태 제거 및 이전 event 폐기. headless synthetic present, VKMS vblank, 물리 display present는 다른 evidence type으로 기록.

현재 환경에 cargo와 /dev/dri가 없어서 실제 Rust 및 VKMS를 검증하지 못했다. #424의 수정 자체가 결함이라고 주장하지 않으며 새 상태 머신 구현을 중복 추가하지 않는다.
