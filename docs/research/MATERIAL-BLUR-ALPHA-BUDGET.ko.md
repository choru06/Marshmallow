# 공개 기술 연구 18 — 재질 그래픽: Gaussian Blur·알파 합성·GPU 예산

2026-12-04 · MAT-01 / MAT-P01 / MOT-F05 · [기존 그래픽 연구](RENDER-MOTION-PRECISION.ko.md)
환경: Linux 6.18.64, Python 3.13.5, NumPy 2.3.5, SciPy 1.17.0. 직접 CPU 계산 및 공개 소스 비교. Qt/GPU/Wayland 렌더 실측은 아님.

## 1. 기존 마시멜로 재질이 소유하는 것

[#11 surface-glass.frag @3092f42](https://github.com/choru06/Marshmallow/blob/3092f42ad64a901a3a7dc831f46c6699dfd0eaf8/companion-shell/shaders/surface-glass.frag)에는 rounded-box SDF, 얇은 rim/bevel, 방향성 반사·강조 및 premultiplied RGBA 출력이 이미 있다. sampler가 없으므로 실제 데스크톱 배경을 굴절시키는 shader가 아니다. [glass.frag](https://github.com/choru06/Marshmallow/blob/3092f42ad64a901a3a7dc831f46c6699dfd0eaf8/companion-shell/shaders/glass.frag)는 명시적으로 제공된 로컬 배경 texture에서 RGB 3-tap을 샘플하고 displacement 18px 제한을 둔다. #11의 실제 셸 광택과 스튜디오 local lens를 구분한다. #12의 native blur capability, 기존 cache 및 fallback도 유지한다.

| 공개 근거 | 관찰 및 적용 |
| --- | --- |
| [Skia SkBlurEngine.h @d2b9e48](https://skia.googlesource.com/skia/+/d2b9e48baf1697760afc1dc8ea3ad40110b8cacc/src/core/SkBlurEngine.h) | backend에 따라 blur 알고리즘/최대 sigma가 다르고 downsample 가능; 무조건 Skia를 신규 의존성으로 도입하지 않음 |
| [Skia SkBlurEngine.cpp @b9fdde6](https://skia.googlesource.com/skia.git/+/b9fdde6eacfe5595ce2843dd5dbde6ecf804e992/src/core/SkBlurEngine.cpp) | Gaussian 근사 3-box 및 horizontal/vertical 처리. 공개 구현을 비교 기준으로만 사용 |
| [Qt ShaderEffectSource](https://doc.qt.io/qt-6/qml-qtquick-shadereffectsource.html) | 자체 item의 offscreen texture, textureSize/live/scheduleUpdate; offscreen render·MSAA·recursive에 메모리/비용 추가 |
| [Qt ShaderEffect](https://doc.qt.io/qt-6/qml-qtquick-shadereffect.html) | premultiplied source texture/alpha 출력 계약, qsb, software fallback |
| [Wayland background effect](https://wayland.app/protocols/ext-background-effect-v1) | compositor가 실제 배경 효과의 적용을 소유. 다른 앱의 배경 pixels를 임의 texture로 제공하는 API 아님 |

## 2. 실제 실행: separable Gaussian

sigma=4, radius=12, 25-tap 정규화된 1D kernel. 2D kernel은 outer product로 구성. 고정 seed의 192×256 float64 단일 채널, scipy.ndimage의 reflect boundary. 각각 한 번 결과 확인 후 9회 실행, CPU wall time 측정. 동일 kernel과 boundary이므로 수학적으로 같은 결과를 계산한다.

```python
import numpy as np,time,statistics
from scipy.ndimage import convolve1d,convolve
r=12;sigma=4.;k=np.exp(-np.arange(-r,r+1,dtype=np.float64)**2/(2*sigma*sigma));k/=k.sum()
a=np.random.default_rng(42).random((192,256));K=np.outer(k,k)
direct=lambda:convolve(a,K,mode="reflect")
sep=lambda:convolve1d(convolve1d(a,k,axis=0,mode="reflect"),k,axis=1,mode="reflect")
x,y=direct(),sep()
print(np.max(abs(x-y)),np.sqrt(np.mean((x-y)**2)))
for name,fn in [("direct",direct),("separable",sep)]:
    times=[]
    for _ in range(9):
        t=time.perf_counter();fn();times.append((time.perf_counter()-t)*1000)
    print(name,statistics.median(times),max(times))
```

| 방법 | 이론 sample/출력 pixel | median ms | 최대 ms |
| --- | ---: | ---: | ---: |
| 직접 2D | 625 | 29.816 | 32.945 |
| 분리 1D 2-pass | 50 | 0.914 | 1.006 |

최대 절대 오차 1.776e-15, RMSE 3.674e-16. 이번 CPU run에서 median 약 32.6배 단축. 이론 sample 수는 12.5배 감소한다. SciPy 구현 최적화·CPU cache 등에 따른 차이가 섞인 결과이며 GPU speedup이 아니다. 2-pass는 intermediate render target과 동기화/대역폭을 추가한다. downsample 및 box 근사는 동일 출력이 아니므로 이미지 품질 시험을 따로 실시한다.

600×400 logical surface, 동일 25-tap을 물리 픽셀마다 적용한다는 비용 모델:

| DPR | pixels | 2D samples | separable samples | RGBA8 2개 tight buffers MiB |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 240000 | 150000000 | 12000000 | 1.831 |
| 1.25 | 375000 | 234375000 | 18750000 | 2.861 |
| 1.5 | 540000 | 337500000 | 27000000 | 4.120 |
| 2 | 960000 | 600000000 | 48000000 | 7.324 |

실제 texture fetch 수, GPU memory, FPS를 측정한 것이 아니다. 두 버퍼 외 source/target, alignment, MSAA, HDR, native compositor blur는 포함하지 않는다. 논리 반경을 유지하려면 DPR에 맞춰 sigma/지원 영역도 달라질 수 있다. 기존 #11의 1M per-surface cap은 유지한다.

## 3. 알파 처리 실험

두 개의 색 sample을 동일 가중치로 섞는다: 투명 red (1,0,0,alpha=0), 불투명 blue (0,0,1,alpha=1). RGB와 alpha를 따로 평균하고 나중에 premultiply하는 잘못된 경로와 premultiplied sample을 평균하는 경로를 NumPy로 직접 계산했다. 최종 alpha=0.5, 흰 배경에 over.

| 방법 | 결과 RGB |
| --- | --- |
| premultiplied filter | (0.5, 0.5, 1.0) |
| straight RGB 평균 뒤 premultiply | (0.75, 0.5, 0.75) |

첫 번째가 이 입력에서 올바른 premultiplied compositing 결과다. 숨은 red 색이 테두리에 비치는 문제를 예방하는 fixture로 사용 가능하다. 위 계산은 동일 숫자 색공간에서의 알파 연산이며 실제 sRGB/linear/HDR 변환은 포함하지 않는다. 이미 premultiplied된 texture를 다시 alpha 곱하지 않는다. shader 출력과 global opacity의 적용은 Qt 규칙에 따라 한 번만 확인한다. #11 surface-glass는 이미 color*alpha를 출력하므로 그대로 유지하며 로컬 lens texture의 실제 alpha/opacity 경계를 검사한다.

## 4. 구현 우선순위 및 gate

MAT-B01: 기존 qsb 4종의 픽셀 회귀에 transparent RGB, checkerboard, high contrast edge, fractional DPR, reduced motion/software/no-native-blur fixture 추가.
MAT-B02: 자신의 명시적 로컬 texture에만 2-pass/downsample A/B. 기존 native blur를 우회하거나 desktop capture를 하지 않는다.
MAT-B03: texture invalidation key (size/DPR/palette/source revision/renderer generation), live=false + 변경 시 갱신, invisible/zero-size에서 resource release.
MAT-B04: 기존 SDF outline·hit-test·native blur region의 동일 geometry 확인. radius를 바꿔도 입력 영역이 어긋나지 않아야 한다. DPR별 antialiasing과 실제 qsb pixel output은 별도 검증.
MAT-B05: 효과 동시 표시의 per-output aggregate budget 및 품질 단계. 비용 모델과 실제 present/frame p95/p99/GPU memory를 함께 기록한다.

현 단계에서는 CPU blur/alpha 모델과 공개 소스만 검증했다. GPU renderer나 compositor를 교체하지 않고 기존 Qt/QSB/Wayland 경로의 품질과 성능을 증분 개선한다.
