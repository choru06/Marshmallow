# 공개 기술 연구 03 — 모션 정밀도·Wayland 렌더링·색 관리

2026-12-04 · R-MOT-02 / R-MAT-02 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [기존 연구](../archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md)
범위: 공개 AndroidX/Qt/Wayland 문서와 마시멜로 계획 비교, 독립 수학·픽셀 계산. REA, 실제 GPU/Qt 렌더링 미실행.

## 1. 이미 구현된 모션을 보존한다

[#11 MOTION-ROADMAP @02cd9aa](https://github.com/choru06/Marshmallow/blob/02cd9aaca17216a9e720521229b2dffc0d88a756/docs/MOTION-ROADMAP.ko.md)는 질량·강성·감쇠, 속도 전달, retarget, 유한 감쇠곡선, 재접촉, A/B 곡선 분석을 이미 진행한다. 별도 spring engine 구현을 추가하는 대신 수치 검증과 렌더 시간 측정 계약을 고도화한다.

[AndroidX SpringForce 공개 소스 @cbefe32](https://android.googlesource.com/platform/frameworks/support/+/cbefe32daa90ad3ffb32bc4286cca1ddf269cba5/dynamicanimation/dynamicanimation/src/main/java/androidx/dynamicanimation/animation/SpringForce.java)는 감쇠 영역별 해석해, 현재 변위/속도와 elapsed time(초로 변환), 정착 판정을 사용한다. 이는 독립 수학 모델의 비교 자료다. Android Java 소스를 복사하지 않는다. 기존 Kinetic의 유한 꼬리 taper/정확한 끝점과 일반 무한 감쇠계의 asymptotic 수렴은 구분해야 한다.

## 2. 실제 계산: frame-independent spring 및 retarget 연속성

부족감쇠 0<ζ<1에서, 목표 X, 현재 위치 x, 속도 v, 고유 각주파수 ω라 한다. y=x−X, a=ζω, b=ω sqrt(1−ζ²), q=(v+ay)/b로 정의한다. 변위는 exp(−at)(y cos(bt)+q sin(bt)), 속도는 그 시간 미분이다. 고정 목표와 같은 ω,ζ에서는 이 해를 여러 시간 단계로 쪼개 적용한 결과가 한 번에 적용한 결과와 부동소수점 오차 범위에서 같다.

Python float로 실행한 모델: 초기 x=0, v=240 logical px/s, target=100, ω=18 rad/s, ζ=0.7, t=0.5 s.

| 갱신 빈도 | 위치 (px) | 속도 (px/s) | 단일 해 대비 최대 수치 차이* |
| ---: | ---: | ---: | ---: |
| 60 Hz | 99.797348595 | 1.038761292 | 8.15e-14 |
| 90 Hz | 99.797348595 | 1.038761292 | 3.53e-14 |
| 120 Hz | 99.797348595 | 1.038761292 | 8.66e-14 |
| 144 Hz | 99.797348595 | 1.038761292 | 9.10e-14 |

* 위치·속도 각자의 절대 수치 오차 중 큰 값; 물리량 단위를 동일하게 해석하지 않는다.

0.15초에 목표를 100에서 0으로 바꿀 때 변경 직전 x=94.054959229, v=310.739619070. 새 목표에서 t=0 해는 위치 차이 0, 속도 차이 약 5.68e-14였다. 즉 목표가 반전되더라도 상태 x,v 인계는 속도를 즉시 반대로 꺾는 방식이 아니다. 화면 경계·논리 이동의 제약은 별도 적용해야 한다.

재현 코드(직접 실행한 계산의 간소화본):

```python
from math import sqrt,exp,cos,sin
def step(x,v,target,w,z,t):
    y=x-target; a=z*w; b=w*sqrt(1-z*z)
    q=(v+a*y)/b
    e=exp(-a*t); co=cos(b*t); si=sin(b*t)
    return (target+e*(y*co+q*si),
            e*(-a*(y*co+q*si)+b*(-y*si+q*co)))
for hz in (60,90,120,144):
    x,v=0.,240.
    for _ in range(hz//2):
        x,v=step(x,v,100,18,.7,1/hz)
    direct=step(0,240,100,18,.7,.5)
    print(hz,x,v,max(abs(x-direct[0]),abs(v-direct[1])))
x,v=step(0,240,100,18,.7,.15)
nx,nv=step(x,v,0,18,.7,0)
print(x,v,nx-x,nv-v)
```

이 모델은 0<ζ<1만 정의한다. ζ≈1의 수치 안정성, 임계/과감쇠, 장시간 절전, 바운드, NaN, motion accessibility는 생산 테스트에서 따로 검증한다. 모델에서 1e-13 오차가 관측됐다고 실제 Qt/Wayland 프레임의 위치·속도가 같다고 주장하지 않는다.

## 3. Qt render-thread Animator의 정확한 채택 범위

[Qt Animator](https://doc.qt.io/qt-6/qml-qtquick-animator.html)는 scene graph에서 렌더링 스레드로 실행 가능한 animation을 제공하나 실행 중 QML property를 업데이트하지 않고 종료 시 반영한다. non-threaded render loop의 이점도 없다. [FrameAnimation](https://doc.qt.io/qt-6/qml-qtquick-frameanimation.html)은 애니메이션 갱신과 동기화되는 콜백을 제공하지만 실제 화면 present 시각 측정과는 다르다.

**권고:** decoration-only opacity/scale은 Animator 실험 후보. 독의 손잡이, hit-test, 실제 drag 위치, blur mask, 재접촉 시작 상태, 앱 창 geometry처럼 중간 QML 값이 중요한 경로에는 무조건 치환 금지. 기존 NumberAnimation/kinetic 상태 및 입력 영역을 유지한다. render-thread animation이 CPU blocking을 해결하지 않으므로 JS parsing/IO/이미지 decoding은 작업 스레드와 비동기 transport로 분리한다. 선택적 Animator A/B는 UI thread와 render thread load, 실제 presentation, reduced-motion 취소, 렌더러 fallback을 같이 비교한다.

## 4. 분수 배율: texture budget과 실제 surface buffer 반올림 구분

[wp_fractional_scale_v1](https://wayland.app/protocols/fractional-scale-v1)은 scale/120 단위, wp_viewport logical destination, toplevel buffer의 half-away-from-zero 반올림을 설명한다. subsurface의 위치/크기 반올림은 명시하지 않는다. #11의 per-surface 비용 상한 ceil(w*ratio)*ceil(h*ratio)는 보수적 상한이며 protocol의 실제 크기 반올림과 목적이 다르다.

양수 정수 logical 크기에 numerator=120,150,180,240를 넣고 다음 식을 직접 계산했다.

```python
for w,h in [(601,401),(144,48),(321,201)]:
    for n in (120,150,180,240):
        rnd=lambda v:(v*n+60)//120
        cap=lambda v:(v*n+119)//120
        print(w,h,n,(rnd(w),rnd(h)),(cap(w),cap(h)),
              cap(w)*cap(h)-rnd(w)*rnd(h))
```

| 표면 | 배율 | protocol 반올림 모델 | ceil 비용 모델 | 픽셀 차이 |
| --- | ---: | --- | --- | ---: |
| 601×401 | 125% | 751×501 | 752×502 | 1,253 |
| 601×401 | 150% | 902×602 | 902×602 | 0 |
| 144×48 | 125% | 180×60 | 180×60 | 0 |
| 321×201 | 125% | 401×251 | 402×252 | 653 |
| 321×201 | 150% | 482×302 | 482×302 | 0 |

나머지 100%,200% 사례와 144×48의 모든 배율 차이는 0이었다. 실제 compositor/Qt buffer의 크기를 이 수치로 단정하지 않는다. 기존 1M 비용 상한을 protocol rounding으로 느슨하게 변경하지 않는다. UI의 논리 좌표/actual buffer dimensions/presentation transform을 서로 다른 값으로 관리하고 AI·RDP는 캡처의 실제 metadata를 사용한다. 125/150% 및 회전 시 실제 input region을 측정한다.

## 5. 실제 화면 표시 측정과 HDR

[wp_presentation](https://wayland.app/protocols/presentation-time)은 실제 표시된 update의 timestamp와 discarded(표시되지 않음) 및 output 정보를 제공한다. clock_id는 이 extension의 시계 기준이며 일반 Wayland input timestamp와 같다고 가정할 수 없다. frame callback, QML frameTime, swap, 실제 presentation은 각각 다른 값이다.

측정 스키마 제안:
- commitId, surfaceGeneration, output, refreshMode, logicalSize, actualBufferSize, dpr, renderer, timestampClock, presented/discarded, presentationTimeNs, refreshNs, sequence, feedback flags.
- 알려진 동일 clock domain만 latency 계산. 별도 입력-표시 지연 실험에는 동기화 또는 외부 장비가 필요하다.
- VRR 또는 refresh=0에서는 고정 refresh missed-vsync 지표를 임의 계산하지 않고 frame interval, discarded 비율을 기록. 고정 refresh에서만 명시적 sequence/interval 정의를 사용한다.
- Qt Wayland가 surface를 소유하므로 별도 client가 다른 앱의 surface feedback을 마음대로 요청할 수 없다. Qt/compositor가 지원하는 계측 경로부터 연구한다. 실제 피드백 접근이 없으면 미측정.

[Wayland color-management-v1](https://wayland.app/protocols/color-management-v1)은 이미지 설명과 색 변환 의도를 전달하는 계약이다. HDR은 단순히 밝기 slider로 해결되지 않는다. [DRM syncobj](https://wayland.app/protocols/linux-drm-syncobj-v1)는 buffer 접근/재사용의 동기화 timeline을 정의한다. 둘 다 Qt/드라이버/compositor가 소유하는 경계이므로 Quickshell 셰이더에서 직접 DMA-BUF 동기화를 재구현하지 않는다.

RDP #9에서 host HDR→SDR 보정, 출력 ICC/HDR, Qt surface color description, 썸네일 색 공간은 서로 다른 pipeline이다. UI 기본은 표준 sRGB와 가독성 유지. HDR capability가 실제 광고되더라도 특정 앱/영상/캡처에서 제대로 매핑되었는지 별도 검증. calibration 결과 없는 색상 일치나 밝기 보존은 주장하지 않는다.

## 6. 개발 실험 순서

| ID | 시험 |
| --- | --- |
| MOT-P01 | 기존 Kinetic 해와 독립 수학 reference를 동일 입력/단위에서 비교, endpoint/taper 차이를 명시 |
| MOT-P02 | retarget/re-grab/회전/숨김/IME의 position/velocity 및 terminal logical action exactly once |
| MOT-P03 | 장식 전용 Animator A/B, blocked UI와 실제 rendering thread 동작 차이 |
| MAT-P01 | 실제 physical buffer/DPR/입력 mask 비교, 기존 per-surface cap + aggregate budget |
| MAT-P02 | presentation feedback 가능성 확인, p50/p95/p99 및 discarded, software fallback |
| MAT-P03 | HDR/SDR/ICC 테스트 패턴과 RDP/3D 앱/썸네일 색 관리; 실제 출력과 도구 기록 |

수학 및 정수 연산의 모델 결과만 실행 검증했다. Qt 앱/셰이더/Wayland 프레임의 실측은 후속이다.
