# 공개 기술 연구 72 — 블러 샘플링 범위와 부분 갱신의 픽셀 정합성

2026-12-07 · DMG-02 / MAT-B03. [연구 66](DAMAGE-HISTORY-BUFFER-AGE-FIXTURE.ko.md)에서 buffer history를 검증한 후 실제 수치 필터의 sampling dependency를 추가한다. 현재 #444의 age=0 기본값은 유지하며 실제 자체 compositor에 blur를 구현했다는 의미가 아니다. #478의 미사용 재질 Canvas lazy creation과 #501의 CAM16 계산 최적화는 별도 후보로 중복 수정하지 않는다.

## 실제 SciPy finite Gaussian filter

Linux 6.18.64, Python 3.13.5, NumPy/SciPy. 128×128 float64 단일 channel, 이전 scene=0, 새 scene의 8×8 rect=1. sigma=3, radius=9, constant zero boundary. 전체 filter를 reference로 계산한 뒤 current dirty rect만 덮는 경우와 확장된 output dirty region + input halo를 적용하는 경우 비교.

| 방법 | 갱신 output 영역 | reference와 다른 pixels (epsilon 1e-12) | 최대 절대 오차 |
| --- | ---: | ---: | ---: |
| 전체 filter | 16384 | 0 | 0 |
| 원래 8×8만 갱신 | 64 | 612 | 0.35190111807331226 |
| radius 확장 26×26 + 44×44 input halo | 676 | 0 | 0 |

reference의 nonzero pixels 676. halo 모델은 reference와 bitwise 동일했다. output dirty area는 이 합성 사례에서 전체의 4.1259765625%; 실제 convolution 연산량/VRAM/frame time 절감률은 아니다. output damage를 radius만큼 확장한 뒤 그 영역을 다시 계산하려면 source samples에 또 radius만큼의 halo가 필요하다. 단일 finite linear filter의 내부 rect에 한정.

```python
import numpy as np
from scipy.ndimage import gaussian_filter
old=np.zeros((128,128),dtype=np.float64);new=old.copy();new[40:48,60:68]=1
def filt(x):return gaussian_filter(x,sigma=3,radius=9,mode='constant')
ref=filt(new);prev=filt(old)
bad=prev.copy();bad[40:48,60:68]=ref[40:48,60:68]
partial=prev.copy()
local=filt(new[22:66,42:86])
partial[31:57,51:77]=local[9:35,9:35]
print(np.count_nonzero(ref),np.count_nonzero(np.abs(bad-ref)>1e-12),
      np.max(np.abs(bad-ref)),np.count_nonzero(np.abs(partial-ref)>1e-12))
assert np.array_equal(partial,ref)
```

[Skia image filter bounds](https://skia.googlesource.com/skia/+/d2b9e48baf1697760afc1dc8ea3ad40110b8cacc/src/core/SkImageFilter_Base.h) 및 [Skia blur filter](https://skia.googlesource.com/skia/+/e5fda8472b21/src/effects/imagefilters/SkBlurImageFilter.cpp)는 공개 참고로 input/output bounds 및 sigma 기반 outset을 구분한다. 코드를 복제하지 않는다. 실제 Gaussian sampling이 무한 지지 영역을 갖는 이상 모델과 달리 이 시험은 명시적 radius=9의 유한 kernel이다. 실제 shader의 downsample, bilinear taps, edge mode, coordinate transform 및 clipping은 별도.

## 적용 gate

BLUR-D01: 효과별 dependency extent(blur, displacement/refraction, shadow old/new geometry)와 output damage를 명시. 배경 변경→해당 foreground effect 재합성. 여러 효과의 dependency graph에서 union 및 transform 적용, 모르면 full redraw. 단순 visible window dirty만 사용 금지.
BLUR-D02: GPU shader 실제 sampling radius/LOD/filter/alpha premultiplication/linear vs encoded color 및 DPR/scale/rotation에서 pixel reference. 실제 장면 경계, translucent overlap, rounded clip, popup 및 다중 출력.
BLUR-D03: cache key에 renderer/output/scene generation, color space, lock epoch 및 surface identity. 이전 잠금 전 backdrop/cache를 새 잠금 화면에서 재사용하지 않음. capture/recording 및 pending buffer lease와 분리.
BLUR-D04: #444/#483/#471/#502 통합에서 full vs partial의 실제 readback reference와 frame time/PSS/GPU bytes. 현재 SciPy CPU의 단일 합성 필터 정합성만 검증했다.
