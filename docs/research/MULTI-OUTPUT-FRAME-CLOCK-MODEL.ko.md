# 공개 기술 연구 58 — 다중 출력 프레임 클록 및 renderer 경합

2026-12-07 · GPU-R04 / MOT-F03. [#392](https://github.com/choru06/Marshmallow/pull/392) head 00cc693613b6bf8c19ef4cf9a536f53f6b79bfc8의 [frame_clock.rs](https://github.com/choru06/Marshmallow/blob/00cc693613b6bf8c19ef4cf9a536f53f6b79bfc8/compositor/src/backend/frame_clock.rs), blob eafcc5161dfad20af65804d0c65157a79eb7445e. 현재 구현은 출력 mHz에 대한 ceil ns interval, 실제 frame start 기반 최소 간격 및 catch-up burst 방지. headless 단일 출력 구현을 다중 물리 출력/VRR 검증으로 해석하지 않는다.

## 실제 산술/독립 scheduler 실행

Python 3.13.5. 정확한 Fraction으로 mHz interval을 계산하고 ceil의 순수 반올림 오차만 1시간 이상적 정속 프레임 수에 곱했다.

| rate mHz | ceil ns | 이상적 1시간 반올림 지연 ns |
| ---: | ---: | ---: |
| 59940 | 16683351 | 212184 |
| 60000 | 16666667 | 72000 |
| 144000 | 6944445 | 288000 |
| 240000 | 4166667 | 288000 |

실제 timer latency/렌더 지연 누적은 이 수치와 별개. 기존 actual-start pacing은 고정 phase를 유지하는 모델이 아니다.

독립 ideal phase 60Hz/144Hz 두 출력에 1초 내 요청, 동일 단일 서버에서 earliest deadline 우선, tie는 output index, backlog를 묶어 service start에서 오래된 슬롯을 생략. 모든 작업의 service time은 가정값이며 GPU 실행이 아니다.

| 1회 cost | 60Hz starts / skipped | 144Hz starts / skipped | 최대 시작 지연 60/144 ms |
| ---: | --- | --- | --- |
| 2ms | 60 / 0 | 144 / 0 | 0.611112 / 2.0 |
| 5ms | 60 / 0 | 138 / 6 | 5.555556 / 6.666666 |

시작 1초 이내만 집계(마지막 완료는 1초를 넘을 수 있음). 지연은 coalesced slot의 nominal deadline 기준. 60+144=204 starts/s, 5ms 모델은 102% utilization이어서 모두 독립 rate로 처리 불가능하다. 이 결과는 기존 Rust FrameClock 알고리즘/DRM vblank를 재현하거나 성능을 예측하지 않는다.

```python
from fractions import Fraction
from heapq import heappop,heappush
for r in (59940,60000,144000,240000):
    n=(10**12+r-1)//r
    print(r,n,float(Fraction(n*r-10**12,r)*r*3600/1000))
for cost in (2_000_000,5_000_000):
    rates=[60000,144000];h=[(0,i,0) for i in range(2)]
    now=0;stats=[[],[]];skip=[0,0]
    while h:
        d,i,k=heappop(h)
        if d>=10**9:break
        start=max(now,d)
        if start>=10**9:break
        j=max(k,start*rates[i]//10**12);skip[i]+=j-k
        deadline=(j*10**12+rates[i]-1)//rates[i]
        stats[i].append(start-deadline);now=start+cost
        heappush(h,(((j+1)*10**12+rates[i]-1)//rates[i],i,j+1))
    print(cost,list(map(len,stats)),skip,[max(s)/1e6 for s in stats])
```

## 다음 구현 gate

OUT-C01: per-output generation, frame clock, dirty region, pending commit/fence 및 vblank feedback을 각각 관리. 전역 60Hz timer로 모든 출력 pacing 금지. DRM event 기준 및 headless demand clock 분리.
OUT-C02: shared GPU contention, high/low rate fairness와 skipped/coalesced frame count, render/submit/present timestamp 분리. callback과 presentation feedback은 실제 surface/output association으로 전달. [Wayland presentation-time](https://wayland.app/protocols/presentation-time).
OUT-C03: hotplug, mode/scale/rotation 및 suspend로 clock reset, old generation completion discard, pending buffer를 조기 재사용하지 않음. VRR은 별도 capability.
OUT-C04: 실제 60+144Hz, 59.94+120Hz, 화면 하나 정지/다른 하나 동영상, drag/capture 동시 실행에서 frame p95/p99, missed deadlines, 전력 측정. 현재 #392의 Rust 실행 및 실제 장치는 미검증.
