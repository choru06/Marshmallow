# 공개 기술 연구 26 — 펜·터치 입력 예측 및 좌표/압력 계약

2026-12-04 · MOT-01 / IME-C03 / CR-06 · [프레임 연구](FRAME-SCHEDULING-AND-JANK.ko.md)
환경: Linux 6.18.64, Python 3.13.5. 공개 입력 API 및 합성 입력 계산을 검증했다. 실제 펜/태블릿/입력 latency 측정은 아니다.

## 공개 기술과 소유권

- [AOSP InputTransport.cpp @d430717d81](https://android.googlesource.com/platform/frameworks/native/+/d430717d81/libs/input/InputTransport.cpp)의 resampling은 touch sample을 보간/외삽하고 prediction horizon을 제한한다. [Android stylus motion prediction](https://developer.android.com/develop/ui/compose/touch-input/stylus-input/advanced-stylus-features)은 예측된 point를 시각화에 사용하고 실제 sample로 교체하는 방식이다. Android의 내부 pipeline을 Linux에 그대로 적용하지 않는다.
- [Wayland tablet-v2](https://wayland.app/protocols/tablet-v2)는 proximity/down/up, motion, pressure(0–65535), tilt, tool type, frame 단위 이벤트를 정의한다. pressure>0만으로 tip down을 추정하지 않는다.
- [libinput tablet support](https://wayland.freedesktop.org/libinput/doc/latest/tablet-support.html)는 pressure offset 및 장치/버전별 pressure range 등의 경계를 설명한다. [QTabletEvent](https://doc.qt.io/qt-6/qtabletevent.html)는 pressure/tilt/rotation 및 logical position을 제공한다. QML/Qt가 제공하는 좌표에 DPR을 무조건 재적용하지 않는다.
- #11 최신 [MOTION-ROADMAP](https://github.com/choru06/Marshmallow/blob/3092f42ad64a901a3a7dc831f46c6699dfd0eaf8/docs/MOTION-ROADMAP.ko.md)의 기존 다중 접촉/gesture state 및 5040개 geometry 조합 연구를 유지한다. 시스템 전역 입력 감청/주입이나 Blender의 brush 설정 변경은 하지 않는다.

## 실제 실행한 prediction 모델

120Hz sample, 4ms 후의 위치를 예측한다. 23개 sample(1–23), 1차원 logical px, t 단위 ms. 이전 두 점으로 velocity를 계산하고 단순 extrapolation과 최대 2px displacement 제한을 비교했다.

| 경로 | 마지막 sample만 mean/max px | 선형 prediction mean/max px | 2px 제한 prediction mean/max px |
| --- | --- | --- | --- |
| 일정 속도 | 2.8000 / 2.8000 | 0 / 0 | 0.8000 / 0.8000 |
| 50ms에 급반전 | 2.8000 / 2.8000 | 0.2435 / 5.6000 | 0.9739 / 4.8000 |
| sine 경로 | 2.5655 / 3.9844 | 0.7715 / 1.2231 | 1.2807 / 1.9844 |

```python
import math,statistics
for name,f in [('linear',lambda t:0.7*t),
               ('reverse',lambda t:0.7*t if t<=50 else 70-0.7*t),
               ('sine',lambda t:20*math.sin(t/20))]:
    errors=[[],[],[]]
    for i in range(1,24):
        t=i*1000/120;dt=1000/120;h=4
        now=f(t);last=f(t-dt);target=f(t+h);v=(now-last)/dt
        for a,x in zip(errors,[now,now+v*h,now+max(-2,min(2,v*h))]):
            a.append(abs(x-target))
    print(name,[(round(statistics.mean(a),4),round(max(a),4)) for a in errors])
```

선형 예측은 일정 속도에서 정확하지만 급반전의 최악 오차가 예측 없는 방식보다 커졌다. 2px 제한도 이를 완전히 없애지 못한다. 따라서 예측은 선택적 **visual-only ghost/장식**에 한정하고 실제 포인터, gesture threshold, release/commit, hit-test, brush data, AI click을 결정하지 않는다. 실제 sample이 오면 예측점을 교체한다. tool ID 변경/proximity out/취소/새 세션/방향 변화 및 stale timestamp에서 예측을 리셋한다. 합성 평균을 실제 latency 개선율로 사용하지 않는다.

## 압력과 회전

0–65535 정수 값을 p로 정규화, 테스트용 5–95% 범위를 y=clamp((p−0.05)/0.9,0,1)로 매핑. 실제 도구에 재설정하지 않고 세 가지 curve를 계산했다.

| raw | 선형 y | y² (낮은 압력 완만) | sqrt(y) (낮은 압력 민감) |
| ---: | ---: | ---: | ---: |
| 0 | 0 | 0 | 0 |
| 3277 | 0.0000 | 0.0000 | 0.0021 |
| 16384 | 0.2222 | 0.0494 | 0.4714 |
| 32768 | 0.5000 | 0.2500 | 0.7071 |
| 49151 | 0.7778 | 0.6049 | 0.8819 |
| 62258 | 1.0000 | 1.0000 | 1.0000 |
| 65535 | 1.0000 | 1.0000 | 1.0000 |

표시 반올림으로 3277의 y가 0처럼 보이지만 실제 양의 미소값이다. 이 수치는 장치 보정값을 제안하거나 필압 분해능을 보장하는 것이 아니다. 시스템 profile과 앱 brush curve의 이중 변환을 피하고 per-device 지원 API를 먼저 확인한다.

정규화 좌표 (u,v)에 0/90/180/270도 clockwise map을 각각 (u,v)/(1−v,u)/(1−u,1−v)/(v,1−u)로 정의해 6개 corner/interior point와 역변환을 직접 계산했다. 최대 수치 오차 2.776e−17. 이는 자체 좌표계 convention의 모델일 뿐 Wayland wl_output transform이나 libinput device calibration의 방향을 대체하지 않는다. 실제 output origin/scale/transform/viewport 및 좌표계 방향을 adapter별로 검증한다.

## 다음 구현 gate

INPUT-P01: 실제 #11/Qt gesture path의 시각 예측 A/B, 급반전/정지/re-grab/멀티터치/배율/세션 취소, logical action 동일.
INPUT-P02: libinput/Qt/Wayland 실제 tool·tip/proximity/tilt/pressure/eraser 및 palm rejection, 각 이벤트 timebase 및 frame grouping.
INPUT-P03: 회전·음수 origin·fractional DPR·external output·RDP의 실제 capture/input mapping. 기존 app과 compositor의 좌표를 존중.
INPUT-P04: 물리 장비로 입력→실제 presentation 지연 및 overshoot 측정. predicted points와 observed points의 차이를 기록하되 사용자 원본 입력 경로/문서 내용은 기본 수집하지 않는다.
INPUT-P05: Blender/Krita/Qt 앱별 pressure profile 지원을 확인하고 사용자 opt-in 설정/원복. 지원하지 않는 controller에 강제 권한 부여 금지.

실행한 것은 23×3 sample의 합성 예측, 7개 pressure mapping 및 24개 좌표 왕복 계산이다. 실제 input stack 및 하드웨어는 미검증.
