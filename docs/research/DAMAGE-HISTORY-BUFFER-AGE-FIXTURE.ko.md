# 공개 기술 연구 66 — 버퍼별 Damage History와 부분 갱신 정합성

2026-12-07 · GPU-R02 / GPU-D04. [#444](https://github.com/choru06/Marshmallow/pull/444) head 0ec027081d26a44d929fe574a3bde9cedda22ec8의 [headless.rs](https://github.com/choru06/Marshmallow/blob/0ec027081d26a44d929fe574a3bde9cedda22ec8/compositor/src/backend/headless.rs#L120) blob 37a380357cf9162485541dedb933e7f5db2ffdbe. 현재 direct GLES 두 DMA-BUF는 보수적으로 age=0, 기존 offscreen target은 force_redraw면 0 아니면 1. 이 안전한 기본값을 그대로 유지하며 정확한 history가 증명될 때만 최적화한다.

## 독립 model 실제 실행

16×16 정수 pixel scene, 100 frames. 매 frame 2×2 rect의 값을 frame sequence로 변경. 2/3개 buffer round-robin, 초기 unknown buffer는 full redraw. 모든 frame마다 reference scene과 buffer 전체를 비교했다.

| buffer 수 | 정책 | 잘못된 frame 수 /100 | 픽셀 쓰기 수 |
| ---: | --- | ---: | ---: |
| 2 | full | 0 | 25600 |
| 2 | current damage only | 98 | 904 |
| 2 | last use 이후 모든 damage 합집합 | 0 | 1112 |
| 3 | full | 0 | 25600 |
| 3 | current damage only | 97 | 1156 |
| 3 | last use 이후 모든 damage 합집합 | 0 | 1568 |

history model은 2-buffer에서 full 대비 95.65625%의 pixel writes 감소, 3-buffer에서 93.875% 감소. 합성 변경 영역이 매우 작아서 가능한 산술이며 실제 GPU fill rate·frame latency·전력 개선율이 아니다. current-only는 쓰기 수는 적지만 잘못된 화면이다.

```python
W=H=16;N=W*H
for count in (2,3):
    for policy in ('full','current','history'):
        b=[[0]*N for _ in range(count)];last=[None]*count
        scene=[0]*N;hist=[];bad=area=0
        for f in range(100):
            x=f%15;y=(f//15)%15
            d={j*W+i for j in (y,y+1) for i in (x,x+1)}
            for i in d:scene[i]=f+1
            hist.append(d);idx=f%count
            if policy=='full' or last[idx] is None:r=set(range(N))
            elif policy=='current':r=d
            else:r=set().union(*hist[last[idx]+1:f+1])
            for i in r:b[idx][i]=scene[i]
            area+=len(r);bad+=b[idx]!=scene;last[idx]=f
        print(count,policy,bad,area)
        if policy!='current':assert bad==0
```

[Khronos EGL_EXT_buffer_age](https://registry.khronos.org/EGL/extensions/EXT/EGL_EXT_buffer_age.txt) 및 [EGL_KHR_partial_update](https://registry.khronos.org/EGL/extensions/KHR/EGL_KHR_partial_update.txt)의 buffer contents와 damage 개념은 참고 자료다. #444의 직접 bind한 DMA-BUF가 EGL swapchain이라는 뜻은 아니다. 해당 buffer slot의 generation 및 last-rendered scene을 추적해야 한다. render 이후 submit 실패, pending buffer, page flip completion, renderer invalidation, capture/encoder lease, lock epoch, output mode 변경을 model에 포함하지 않았다.

## 적용 gate

DMG-01: 실제 Smithay damage tracker가 요구하는 age 의미를 고정 버전에서 확인. 실제 successful rendered buffer identity/scene generation, submit/present 및 release를 구별. history가 불완전하면 full redraw. dirty event가 없어도 invalidated target은 초기화.
DMG-02: rect union 및 clipping, old/new moving bounds, translucent shadow/blur sampling neighborhood, occlusion/cursor/subsurface/viewport, fractional scale와 transform 포함. blur·refraction은 sampling dependency만큼 damage 확대.
DMG-03: 잠금 전 buffer 재사용 시 이전 사용자 화면을 노출하지 않도록 lock/renderer/output generation 변경 후 full redraw 및 actual presentation 확인. pending buffer 또는 encoder lease를 가진 buffer를 write하지 않는다.
DMG-04: 실제 #444/#460/#471 통합 renderer의 full/partial A/B pixel reference, scene changes/resize/mode/revoke, p95/p99 CPU/GPU stage, fill/bytes 및 실제 present. 독립 model은 제품 최적화 효과를 확정하지 않는다.

## 적용 (2026-12-11)

direct GLES 경로가 buffer age를 쓰도록 바뀌었다(`compositor/src/backend/buffer_age.rs`). damage tracker 호출마다 번호를 매기고 buffer별 마지막으로 그린 번호와의 차이를 age로 넘긴다. damage 없는 호출도 세므로 age는 과대 추정만 가능하다. tracker 교체, 그리기·제출 실패, clear 색 변경 때는 age 0. DMG-02·DMG-04의 실기기 pixel A/B와 성능 측정은 아직 하지 않았다.
