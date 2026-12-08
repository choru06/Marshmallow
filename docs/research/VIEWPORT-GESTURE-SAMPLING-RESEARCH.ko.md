# 공개 기술 연구 71 — 연속 페이지 스와이프의 입력 샘플링 간격

2026-12-07 · INPUT-P01/P04 / VIEW-01. [#512](https://github.com/choru06/Marshmallow/pull/512) head 57595d8d0278fb56edf4987a4676305278320e19의 [gesture.rs](https://github.com/choru06/Marshmallow/blob/57595d8d0278fb56edf4987a4676305278320e19/compositor/src/wm/gesture.rs) blob c93f28fb43e2175260ea46b36c6644e9a93f2cad. #485/#492/#512의 시간 기반 slide와 세 손가락 제스처, 최대 전체 페이지, overscroll debt 제거, 최근 120ms projection은 이미 구현 후보. #512 자체 JS reference가 323680개 사례를 보고했으므로 반복하지 않고 sample cadence 의존성만 연구했다.

## 독립 산술 시험

Python 3.13.5. source의 같은 방향 EMA 가중치 0.35/0.65, cap 4px/ms, flick threshold 0.65px/ms 및 최대 1-page projection의 수식을 검토. axis=horizontal, 폭 1000px, 이전 0/다음 4페이지, 이미 이동 -1370px, velocity 0 (이전 dt>100ms), 이후 동일한 40ms 동안 -40px 이동. 이벤트 간격만 변경했다. 손 떼는 시점은 마지막 이벤트 즉시.

| 이벤트 간격 | 최종 displacement | 최종 속도 px/ms | projection px | 정착 page |
| ---: | ---: | ---: | ---: | ---: |
| 4ms | -1410 | -0.999972415 | 119.996690 | 2 |
| 10ms | -1410 | -0.984993750 | 118.199250 | 2 |
| 20ms | -1410 | -0.877500000 | 105.300000 | 2 |
| 40ms | -1410 | -0.650000000 | 78.000000 | 1 |

동일 이동 및 elapsed time에서도 event cadence에 따라 velocity EMA 수렴량과 rounding 경계가 다를 수 있음을 확인했다. source 동작의 수식 일부를 재현한 독립 모델이며 Rust/실제 libinput 이벤트 또는 UX 결함을 입증하지 않는다. 40ms 간격을 현실 입력의 일반값으로 가정하지 않는다. u32 timestamp wrap 예 (2^32-8)→8의 wrapping delta도 실제 산술에서 16ms 확인.

```python
import math
for dt in (4,10,20,40):
    x=-1370.;v=0.;last=200
    for t in range(200+dt,241,dt):
        dx=-dt;x+=dx;s=max(-4,min(4,dx/(t-last)))
        v=s*.65 if v==0 or math.copysign(1,v)!=math.copysign(1,s) else v*.35+s*.65
        last=t
    projection=min(abs(v)*120,1000) if abs(v)>=.65 else 0
    print(dt,x,round(v,9),round(projection,6),math.floor((abs(x)+projection)/1000+.5))
print((8-(2**32-8))&0xffffffff)
```

## 적용 gate

[libinput gestures](https://wayland.freedesktop.org/libinput/doc/latest/gestures.html)에서 gesture lifetime 및 finger-count change 시 cancel/new sequence를 참고한다. 새 input 예측은 사용자 확정 논리와 구분. 기존 #512 방향 반전/정지/오래된 속도/수직 축/취소 처리 보존.

GEST-C01: 실제 input source timestamp 및 delta batch cadence, 60/120/144Hz 화면에서 동일 시간 경로의 settle 비교. 입력 이벤트 주기와 display rate를 동일시하지 않는다.
GEST-C02: 필요성이 실제로 확인되면 시간 상수 기반 EMA alpha=1-exp(-dt/tau) 또는 time-window regression 비교. 단순 상수 교체 전 기존 sensitivity/threshold, 방향 반전, stale 및 edge clamping 회귀, 사용자의 의도와 취소 보존. 이 문서에서 새 gain/tau를 확정하지 않는다.
GEST-C03: finger count 변경, 다른 device, lock/VT pause/hotplug, workspace/output 제거, input grab, popup/subsurface 및 reduced motion. 미완료 gesture를 자동 page action으로 확정하지 않는다.
GEST-C04: #467/#477/#485/#492/#512와 native #471/#491/#502 통합 후보에서 실제 Rust/Wayland/libinput/물리 터치패드. 이번에는 장치 또는 Rust 실행 환경 없음.
