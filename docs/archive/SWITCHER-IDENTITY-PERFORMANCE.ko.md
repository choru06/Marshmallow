# 독립 셸 창 전환: 안정적인 MRU와 선형 준비 비용

기준: `8c1df618aee53ad01af8330087ff28e29db6db86` · 관련 진행 중 PR #1191, #1192(컴포지터 프레임/입력), #1195(런처 ID), #823/#798(별도 Overview). 이번 변경은 해당 파일을 수정하지 않는다.

## 근거와 선택

- [Windows Snap](https://support.microsoft.com/en-gb/windows/experience/snap-your-windows): 작업 묶음의 복귀를 지원한다. 단일 창 전환의 정체성은 별도로 유지해야 한다.
- [macOS Mission Control](https://support.apple.com/guide/mac-help/view-open-windows-spaces-mission-control-mh35798/mac)과 [Spaces](https://support.apple.com/guide/mac-help/work-in-multiple-spaces-mh14112/mac): 여러 작업 공간을 탐색하되, 전환 시 사용자 선택의 문맥이 중요하다.
- [iPadOS](https://support.apple.com/en-us/125309) / [Android](https://developer.android.com/develop/ui/views/layout/support-multi-window-mode): 터치·다중 창의 선택 영역과 창 구분을 보존한다.
- [GNOME](https://help.gnome.org/gnome-help/multitasking-app-switching.html.ko), [KDE](https://docs.kde.org/stable_kf6/en/kwin/kcontrol/kwintabbox/), [Niri](https://niri-wm.github.io/niri/Overview.html): 작업 공간 범위와 최근 창 이동이 별도 정책이다. 이번에는 기존 전역 MRU와 고정된 카드 순서를 유지한다.

독립 셸의 실제 코드에서 카드 준비 시 MRU 비교 정렬과 창마다 작업 공간을 선형 검색하는 경로를 확인했다. 또한 관측 가능한 appId 교체에도 이전 ID의 최근 순위가 남았다. 기존 데몬은 중복 ID를 거부하지만 셸에서도 모호한 선택을 거부한다. 같은 ID와 같은 appId가 관측 사이 재사용되는 경우는 현재 계약으로 구분할 수 없다. 프로토콜 변경 없이 보이는 증거만 활용한다.

## 구현

정렬 대신 ID 인덱스에서 MRU 순서로 꺼낸 뒤 미관측 순서를 보존한다. 작업 공간 이름도 한 번 인덱싱한다. MRU에 compact identity를 유지하고 관측된 교체를 제거하며, 선택·제거·활성화에서 중복을 거부한다. 기존 화면, 터치 크기, 모션, 접근성 표기 및 세션 epoch 경계를 유지한다. 신규 외부 코드/의존성 없음(MIT 기존 파일).

## 검증

동일 입력에 대해 기존 정렬 및 이름 검색과 후보 결과(창 ID/이름 순서)를 비교했다. V8 격리 실행에서 새 JS 회귀 3개는 기준 코드에 필요한 계약이 없어 실패하고 후보에서 통과했다. 아래는 해당 격리 실행의 21개 교차 표본(표본당 20회, Date.now ms 해상도)이며 전체 QML이나 실제 GPU/입력 지연이 아니다. 작은 값은 시계 해상도의 영향을 받는다.

측정 결과 (단위: 20회 묶음의 ms):

```json
[
  {
    "n": 10,
    "baselineWorkspaceComparisons": 55,
    "candidateWorkspaceIndexWrites": 10,
    "candidateLookups": 10,
    "baseline": {
      "p50": 0,
      "p95": 1
    },
    "candidate": {
      "p50": 0,
      "p95": 1
    }
  },
  {
    "n": 100,
    "baselineWorkspaceComparisons": 5050,
    "candidateWorkspaceIndexWrites": 100,
    "candidateLookups": 100,
    "baseline": {
      "p50": 5,
      "p95": 8
    },
    "candidate": {
      "p50": 1,
      "p95": 2
    }
  },
  {
    "n": 1000,
    "baselineWorkspaceComparisons": 500500,
    "candidateWorkspaceIndexWrites": 1000,
    "candidateLookups": 1000,
    "baseline": {
      "p50": 289,
      "p95": 302
    },
    "candidate": {
      "p50": 11,
      "p95": 12
    }
  }
]
```

기존 Node 테스트 및 Qt fixture에 회귀 사례를 추가했다. 로컬 저장소 clone 및 Rust/Qt 런타임은 사용할 수 없으므로 전체 Node suite, Qt fixture, Wayland 실세션, GPU/전력, 프로토콜 적합성은 CI 및 실기기 검증 대상이다. 실제 체감 지연 개선 수치는 주장하지 않는다.

추가 자체 리뷰: main과 후보의 실제 QML `noteActive()` 함수 본문을 동일한 세 개의 관측 목록에 실행했다. 앱 A 활성화 → 앱 B 활성화 → A의 ID가 다른 appId로 교체되는 시나리오에서 main은 [b,a], 후보는 [b]로 남았다. 전체 `test_native_switcher_layout.js`의 14개 테스트 함수도 실제 후보 JS 소스와 V8 격리 실행에서 통과했다(간이 assertion harness; Node/Qt 실행으로 간주하지 않음).
