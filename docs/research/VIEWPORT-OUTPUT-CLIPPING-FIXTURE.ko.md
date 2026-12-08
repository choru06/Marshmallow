# 공개 기술 연구 59 — 페이지형 타일링의 출력 경계와 분수 배율

2026-12-07 · WIN-E05 / INPUT-P03. [#464](https://github.com/choru06/Marshmallow/pull/464) head 42fdcb390614f8985e0f2c1edf8332bf87fc5988, [wm/geometry.rs](https://github.com/choru06/Marshmallow/blob/42fdcb390614f8985e0f2c1edf8332bf87fc5988/compositor/src/wm/geometry.rs) blob 0a25ad6d6d3f78c457415feb7e8515bbda7fca87. viewport_plan은 최대 16창, 2개/페이지 후 1개/페이지 대체, 모든 size hint 검증 및 stable order, focus 페이지를 0으로 배치. #464 자체 연구가 이미 502928개 JS geometry 사례를 보고했다. 동일 시험을 반복하지 않고 명시적으로 남은 popup/subsurface와 multi-output 문제를 독립 산술로 검토한다. #464는 즉시 페이지 전환이며 연속 스크롤 엔진이 아니다.

## 실험 A: 물리 edge rounding

논리 width 3..200, 모든 내부 분할 지점, 배율 125/150/175% (150/180/210 over 120). local nonnegative half-up rounding convention을 사용. 독립적으로 양쪽 width를 반올림하여 더한 값과 전체 width를 한 번 반올림한 값 비교.

| 차이 (독립 폭 합 - 전체 폭) | 사례 |
| ---: | ---: |
| -1 px | 2499 |
| 0 | 44599 |
| +1 px | 12599 |
| 총 | 59697 |

예: width=3, split=1, 175% → 2+4=6, 전체 5. width=6, split=1, 125% → 1+6=7, 전체 8. 공동 edge를 한 번 변환하고 인접 rect의 폭을 edge 차분으로 얻으면 해당 모델에서 gap/overlap을 없앨 수 있다. 이는 compositor의 actual sampling/filter/viewport protocol 구현과 같다는 뜻이 아니다. 실제 fractional-scale [규약](https://wayland.app/protocols/fractional-scale-v1), output transform/negative origin을 별도로 고려.

```python
from fractions import Fraction
r=lambda x:(2*x.numerator+x.denominator)//(2*x.denominator)
counts={-1:0,0:0,1:0};examples={}
for w in range(3,201):
    for x in range(1,w):
        for s in (150,180,210):
            q=Fraction(s,120)
            diff=r(x*q)+r((w-x)*q)-r(w*q)
            counts[diff]+=1;examples.setdefault(diff,(w,x,s,r(x*q),r((w-x)*q),r(w*q)))
print(counts,examples)
```

## 실험 B: 숨겨진 페이지와 다른 출력

합성 논리 A=(0,0,1000,800), B=(1000,0,1200,800), parked page rect=(1000,0,500,800), popup=(950,40,200,160). 정수 사각형 교집합 계산:

- parked와 B: 400000 logical px².
- popup과 A: 8000 logical px², B: 24000 logical px².

```python
def inter(a,b):
    x=max(a[0],b[0]);y=max(a[1],b[1])
    r=min(a[0]+a[2],b[0]+b[2]);d=min(a[1]+a[3],b[1]+b[3])
    return max(0,r-x)*max(0,d-y)
A=(0,0,1000,800);B=(1000,0,1200,800)
print(inter((1000,0,500,800),B),inter((950,40,200,160),B),inter((950,40,200,160),A))
```

다중 출력에서는 단순히 화면 밖 위치를 주는 것만으로 숨겨지지 않음을 보이는 합성 사례다. #464는 이미 offscreen flag로 main surface 렌더/hit-test를 제외하므로 현재 결함을 재현한 것이 아니다. 페이지의 숨김을 geometry가 아닌 visibility policy로 처리하고 popup/subsurface/cursor/grab/idle inhibit/recording/presentation 등 같은 scene eligibility에 연결한다. [xdg-shell](https://wayland.app/protocols/xdg-shell)의 window geometry와 surface buffer size, configure/ack, popup positioning은 별개. 활성 popup은 사용자 정책에 맞는 출력과 constraint region에서 처리하고 다른 페이지로 무조건 새어나오지 않게 한다.

## 다음 gate

VIEW-01: focus/minimize/restore/reorder/size hint 변경, impossible plan에서 기존 floating geometry 복원. 기존 #448/#464 회귀 보존.
VIEW-02: page별 popup/subsurface/large buffer, pointer/keyboard focus, grab 및 screen capture의 일관된 visibility. actual Wayland client 필요.
VIEW-03: mixed DPI/rotation/negative origin 및 multi-output 경계의 shared edges, output 이동/제거, workspace별 page index. 이번은 독립 geometry 산술이며 Rust/GPU/Wayland 검증 아님.
