# 공개 기술 연구 17 — 프레임 스케줄링·Jank·합성 지연

2026-12-04 · MOT-P03 / MAT-P02 / RES-P03 · [모션 정밀도 연구](RENDER-MOTION-PRECISION.ko.md)
범위: KWin v6.6.0 공개 소스 함수 검토, Android FrameTimeline/Qt/Wayland 공개 명세 비교, Python 합성 queue 모델 실행. 실제 compositor/디스플레이 성능 측정은 하지 않았다.

## 1. KWin의 실제 공개 소스

[KWin v6.6.0 src/core/renderloop.cpp](https://github.com/KDE/kwin/blob/v6.6.0/src/core/renderloop.cpp), GitHub blob f7c5a9f7f80f302fe468e19c2a9fc64ed48a202a를 직접 조회했다. GPL-2.0-or-later 코드의 설계를 연구하고 복사하거나 포팅하지 않는다.

| 함수/항목 | 관찰한 구조와 적용 가능성 |
| --- | --- |
| RenderLoopPrivate::scheduleRepaint | 출력 refresh 간격 및 이전 presentation과 render journal의 예측값/여유 시간을 바탕으로 다음 합성 시각 결정 |
| notifyFrameCompleted | pending frame 수 감소, 실제 presentation 통지 및 render span을 journal에 반영, 필요시 다음 repaint 재조정 |
| notifyFrameDropped | pending 감소, 지연 repaint 재요청 |
| RenderLoop::scheduleRepaint | pending frame 상한과 inhibit를 확인, 조건에 따라 지연; VRR/tearing 경로는 일반 vsync와 별도 |
| KWIN_LOG_PERFORMANCE_DATA | 지원 빌드에서 KWin의 성능 CSV 경로를 제공하는 진단 옵션; 실제 버전별 필드/동작을 확인해야 함 |

이는 KWin이 compositor로서 출력의 repaint·presentation을 소유한다는 근거다. 일반 QML shell이 이 render loop를 재구현하거나 global frame rate를 강제해서는 안 된다. 마시멜로는 자신이 소유한 surface의 갱신량과 애니메이션 품질, 실제 측정 경로를 제어한다.

## 2. Android/Qt/Wayland 대조

- [Android Perfetto FrameTimeline](https://android.googlesource.com/platform/external/perfetto/+/refs/heads/main/docs/data-sources/frametimeline.md): 앱/SurfaceFlinger의 예상 및 실제 timeline, app frame과 display frame의 관계, app/compositor deadline miss와 queue 지연을 구분한다. 부드러운 프레임 간격과 짧은 latency는 같은 지표가 아니다.
- [AOSP Choreographer.java](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/android16-release/core/java/android/view/Choreographer.java): vsync 이벤트 및 frame timeline에 연결된 app callback. Android의 timebase/SurfaceFlinger API를 Qt로 그대로 이식하지 않는다.
- [Qt Quick Scene Graph](https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph.html), [QML Profiling](https://doc.qt.io/qtcreator/creator-qml-performance-monitor.html): basic/threaded render loop, GUI preparation/sync/render 시점을 진단. QSG_INFO, qt.scenegraph.general, QSG_RENDER_TIMING 등 진단은 버전별 지원을 확인한다. Qt 콜백/렌더 완료와 실제 출력 present는 구분한다.
- [wp_presentation](https://wayland.app/protocols/presentation-time): commit feedback의 presented/discarded 및 clock_id, refresh. 일반 입력 시각과 같은 clock이라고 가정하지 않는다.

#11 [MOTION-ROADMAP @3092f42](https://github.com/choru06/Marshmallow/blob/3092f42ad64a901a3a7dc831f46c6699dfd0eaf8/docs/MOTION-ROADMAP.ko.md)는 이미 실제 Qt 콜백 간격, 제한된 Screen context, JSON 진단 및 tests/motion_report.py, 실제 4종 qsb shader 픽셀 CI를 진행하고 있다. **새 진단기를 병렬로 만들지 않고** existing report에 가능한 presentation evidence를 별도 버전/필드로 연결한다. Xvfb/Mesa 픽셀 검사는 물리 GPU/Wayland latency와 다르다.

## 3. 직접 실행한 queue 산술 실험

120 Hz 고정 출력, 10개의 가상 presentation update, 준비 시각 1,5,9,...,37ms. 각 출력 tick에서 1개 상태를 표시한다는 단순 모델. 실제 GPU, Wayland buffer queue, compositor, 논리 action 또는 입력 이벤트 모델이 아니다. FIFO는 모든 visual update를 순차 표시, latest는 같은 tick 이전 준비된 오래된 visual update를 supersede한다.

```python
from collections import deque
from statistics import median
updates=[(i,i*4.0+1) for i in range(10)]
for policy in ("fifo","latest"):
    q=deque();k=0;out=[];drop=0;maxq=0
    for tick in range(1,11):
        t=tick*1000/120
        while k<len(updates) and updates[k][1]<=t:
            q.append(updates[k]);k+=1
        maxq=max(maxq,len(q))
        if not q:continue
        if policy=="latest":
            drop+=len(q)-1;id,ready=q.pop();q.clear()
        else:id,ready=q.popleft()
        out.append((id,t-ready))
    print(policy,len(out),drop,maxq,median(v for i,v in out),max(v for i,v in out))
```

| 모델 | 표시 | superseded | 최대 큐 | 준비→표시 median ms | 최대 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| FIFO | 10 | 0 | 6 | 26.833 | 46.333 |
| latest | 5 | 5 | 3 | 3.333 | 4.667 |

FIFO 표시 ID 0–9, latest ID 1,3,6,8,9. 모델은 오래된 시각 상태가 누적될 때 latency가 커질 수 있음을 보여준다. latest가 실제 KWin/SurfaceFlinger의 정확한 구현이거나 모든 workload에 적합하다는 주장이 아니다. **pointer move/장식 위치 등 대체 가능한 시각 상태만 coalesce**한다. release, cancel, focus, IME commit, 저장, 앱 실행, 승인, notification dismiss 등 논리 이벤트는 소실/재정렬하면 안 된다. 기존 #11의 실제 제스처 상태 머신 및 exactly-once 완료를 유지한다.

## 4. 마시멜로 계측 및 운영 제안

| 구분 | 필드/책임 |
| --- | --- |
| GUI update | surface generation, visual revision, 시작/끝, 논리 이벤트의 별도 ID, input 종류 |
| Qt render | render loop/basic/threaded, sync, render duration, renderer, physical size 및 효과 활성 상태 |
| compositor/present | 실제 feedback 가능 시 commit/feedback ID, presented/discarded, output, timestamp clock, refresh/mode |
| aggregate | p50/p95/p99 interval 및 render duration, queue age, update/present/drop counts, missing feedback; 동일 clock에서만 latency |
| privacy | 화면 내용, 실제 입력 좌표 및 사용자 문서/앱 제목을 진단 로그에 기본 기록하지 않음 |

예상 timeline은 특정 output refresh와 요청 시각 기반 별도 estimate로 표시한다. VRR 및 refresh=0에서는 고정 Hz 기반 missed-vsync 비율을 함부로 산출하지 않는다. intentional idle/supersede, compositor discard 및 알 수 없는 피드백을 구분한다. 표시되지 않은 frame을 임의로 0ms로 집계하지 않는다.

MOT-F01: 기존 motion_report.py의 콜백 간격을 그대로 유지하면서 render/presentation evidence의 타입과 timebase를 분리하는 RFC.
MOT-F02: target KWin의 버전과 performance logging을 확인하고 별도 진단 세션에서 비교. Qt surface 외부 compositor 상태가 노출되지 않으면 unavailable.
MOT-F03: 60/120/144Hz, idle→active, 장식 효과 A/B, reduced motion, 여러 출력, VRR 및 화면 제거의 실제 측정.
MOT-F04: visual-only coalescing의 queue bound와 논리 완료 1회 테스트; 기존 #11의 release/re-grab/IME 상태 보존.
MOT-F05: 프레임 지연 시 재질 aggregate budget 조정 실험; 성능 측정 없이는 임계치나 quality downgrade를 기본값으로 확정하지 않는다.

이번에는 실제 upstream 소스 확인과 합성 queue 계산을 수행했다. KWin 실제 performance log 수집, 물리 GPU/Wayland frame 및 입력 지연, 마시멜로 코드 수정은 하지 않았다.
