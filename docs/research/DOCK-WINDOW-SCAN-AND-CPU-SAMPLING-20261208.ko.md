# 창 탐색 및 컴포지터 CPU 측정 신뢰도 (2026-12-08)

## 선정과 기존 작업
- 기준 main: `107b22b27edbfdd2148f65e78e91bd4d0d52ebfa`. 기존 #787 스마트 배치, #858 앱별 창 관리, #840 작업 공간 탐색, #861 명령 팔레트, #797 창 전환 시각화와 겹치지 않도록 기존 셸 정책을 유지한다.
- #401은 실제 scene callback 정합성, #535/#542는 다중 출력과 dirty-driven frame pacing을 이미 제안한다. 본 PR에서 별도 프레임 스케줄러를 만들지 않는다.
- 현재 compositor는 nested GLES/headless Pixman 중심이다. DRM/VRR, 물리 멀티 GPU, 실제 input-to-photon 검증을 이 PR의 성과로 주장하지 않는다.

## 설계 참고 (공개 명세/문서, 코드 복제 없음)
- [Windows DWM/DirectComposition](https://learn.microsoft.com/en-us/windows/win32/directcomp/architecture-and-components): 합성 엔진과 앱 업데이트의 분리. 범용 앱 호환성을 유지하되 불필요한 UI 탐색 비용을 제거한다.
- [Apple Core Animation](https://developer.apple.com/library/archive/documentation/Cocoa/Conceptual/CoreAnimation_guide/CoreAnimationBasics/CoreAnimationBasics.html): model/presentation/render 상태 분리. 기존 선택 모델과 시각 표현을 유지한다.
- [iPadOS 멀티태스킹](https://developer.apple.com/design/human-interface-guidelines/multitasking): 터치/키보드/포인터 선택의 일관성. 앱 바 동작 정책을 변경하지 않는다.
- [Android frame pacing](https://source.android.com/docs/core/graphics/frame-pacing): 일정한 표시 cadence와 측정의 중요성.
- [GNOME Mutter](https://blogs.gnome.org/shell-dev/2023/03/30/ensuring-steady-frame-rates-with-gpu-intensive-clients/): GPU 부하와 합성 deadline을 분리하여 평가한다.
- [KWin API](https://develop.kde.org/docs/plasma/kwin/api/): 사용자 정의와 명시적 창/작업 공간 상태. Plasma 전용 기능은 추가하지 않는다.
- [COSMIC](https://system76.com/cosmic): Rust 기반 통합 데스크톱, 일관된 셸. 기존 Smithay/Quickshell 구조를 유지한다.
- [Hyprland](https://wiki.hypr.land/0.57.0/configuring/core/config-options/): damage tracking, VRR 및 frame scheduling은 서로 다른 정책이다.
- [Niri redraw loop](https://github.com/niri-wm/niri/wiki/Development:-Redraw-Loop): 출력별 scheduling과 idle/damage 구분. #542와 중복하지 않는다.
- [Wayland core](https://wayland.app/protocols/wayland) / [presentation-time](https://wayland.app/protocols/presentation-time): frame callback과 실제 presentation은 동일하지 않다.

## 변경
독립 셸은 앱 ID를 한 번만 읽어 전체/로컬 첫 창 및 활성 창의 후속 창을 찾는다. 앱별 count, 순환/랩어라운드, 로컬 우선, 활성 단일 창 최소화 capability, 반환 객체 정체성을 보존한다. 별도 배열, 타이머, IPC, 외부 의존성 없음.
CPU benchmark는 각 PID의 stat 읽기 직후 monotonic timestamp를 기록하고 해당 PID의 실제 간격으로 CPU 사용률을 계산한다. 전체 elapsedSeconds와 schema 1 및 기존 필드를 유지하고 각 row에 cpuIntervalSeconds를 추가한다. totalCpuPercent는 서로 다른 인접 측정 구간의 평균 합이며 동시 스냅샷은 아니다. PSS 순차 I/O 및 PID 재사용 검사는 유지한다.

## 검증 기록
- Node v22.16.0, 로컬에서 main의 두 함수와 변경 함수의 동일 조건 추출 실행: 4096개 창의 appId 접근 8192→4096 (RED 실패, GREEN 통과), 5000개 결정적 입력 × 16 앱/출력 조합의 선택/액션/객체 일치.
- 같은 데이터와 9회 교차 측정 중앙값(마이크로초/호출): 64개 0.791→0.442, 256개 3.092→1.738, 1024개 12.937→6.759, 4096개 48.111→26.501. 추출 함수의 Node microbenchmark이지 QML/UI 지연이나 GPU 성능이 아니다. 기기/엔진/부하에 따라 달라진다.
- Python: 비대칭 샘플링 및 timestamp 순서 RED 2 실패 → GREEN 2 통과. 실제 /proc bash 프로세스 1초 smoke (CPU interval 1.001683s, 전체 1.003s) 성공. 이 smoke는 컴포지터 프로세스 측정이 아니다.
- 재현: `git show 107b22b27edbfdd2148f65e78e91bd4d0d52ebfa:companion-shell/standalone/StandaloneLogic.js > /tmp/mm-baseline.js`, `node tests/benchmark_dock_window_scan.js /tmp/mm-baseline.js`, `node --test tests/test_dock_window_scan.js tests/test_standalone_logic.js`, `python3 -B tests/test_compositor_benchmark.py`.
- 전체 Qt Quick/Wayland, Rust, 실기기 GPU, 프레임 latency, 실제 경쟁 OS 동일 조건은 미검증. 로컬 clone DNS 실패 및 Rust/Qt runner 부재. CI 결과 및 실제 세션 검증 전 Draft. Wayland wire protocol 변경 없음.

## 통합 검증
위 수치는 원본 PR의 비교입니다. 현재 main에는 Dock 단일 탐색과 PID별 샘플 간격 계산이 적용돼 있습니다. 현재 측정기는 첫 stat 읽기 전후의 중간 시각을 sampledAtNs에 저장하고 cpuElapsedSeconds로 PID별 CPU 사용률을 계산합니다. 현재 main과 원본 PR의 Dock 처리 시간은 재검증에서 비슷했습니다. 다른 출력에서 선택한 활성 창은 현재 Dock 정책에 따라 최소화하지 않습니다.
