# 스와이프의 시간 일관성과 즉시 관성 취소

2026-12-09 · 기준 main `a71d92b0f9588771014f91f1316386182dcb86b1` · compositor GPL-3.0-or-later / Smithay 0.7 / Rust 1.80.1.

## 선정과 비교

기존 [샘플링 연구](VIEWPORT-GESTURE-SAMPLING-RESEARCH.ko.md)는 동일한 이동이 이벤트 간격에 따라 다른 페이지에 정착하는 수식을 재현했습니다. main의 `wm/gesture.rs`에 그 고정 EMA가 아직 존재합니다. #492, #512, #561의 연속 뷰포트 및 스트립, #1032의 취소와 입력 정책, #1192의 손상 기반 렌더링을 유지합니다. #1415의 검색 정렬, #1410의 Overview 응답 검증과는 다른 경로입니다.

| 공식 자료 | 적용할 원칙 및 한계 |
| --- | --- |
| [Windows Snap](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-snap-layout-menu) | 배치 선택과 확정을 분리. 정해진 영역은 자유 연속 이동과는 다른 모델. |
| [macOS/iPadOS Motion](https://developer.apple.com/design/human-interface-guidelines/motion), [focus](https://developer.apple.com/design/human-interface-guidelines/focus-and-selection/) | 움직임은 결과와 상태를 설명해야 하며 키보드 및 모션 감소를 보존. 공개 UI 지침은 WindowServer 내부 추정기의 명세가 아님. |
| [Android predictive back](https://developer.android.com/guide/navigation/custom-back/predictive-back-gesture) | 미리보기와 확정/취소의 분리. 앱의 지원 및 시스템 전환과 연결되며 데스크톱 자유 타일링의 규격은 아님. |
| [GNOME Overview](https://help.gnome.org/gnome-help/shell-workspaces-switch.html) | 일관된 작업 공간 탐색과 키보드 경로. 페이지 공간과 연속 창 스트립은 별개. |
| [KWin focus](https://docs.kde.org/trunk_kf6/en/kwin/kcontrol/windowbehaviour/index.html) | 사용자 초점 권한과 자유로운 정책. 설정 자유도 자체로 입력의 시간 일관성이 보장되지는 않음. |
| [COSMIC](https://system76.com/support/pop-basics), [cosmic-comp](https://github.com/pop-os/cosmic-comp) | 작업 공간별 타일링과 스택, Smithay 기반 구성. Marshmallow 고유의 배치 정책을 대체하지 않음. |
| [Hyprland](https://wiki.hypr.land/configuring/core/config-options/) | 스와이프 거리와 입력 설정 자유도. 동일 설정이라도 장치 입력 샘플 특성은 다를 수 있음. |
| [Niri](https://niri-wm.github.io/niri/Gestures.html), [redraw loop](https://niri-wm.github.io/niri/Development%3A-Redraw-Loop.html) | 연속 스트립을 직접 조작하며 프레임과 입력을 구분. Niri의 계수나 코드를 복사하지 않음. |
| [libinput gesture API](https://wayland.freedesktop.org/libinput/doc/latest/api/group__event__gesture.html) | begin/update/end 및 취소 경계 유지. finger count 변경은 새 시퀀스. |

이 자료는 공개 기능/계약 비교이며 실제 장치 간 UX 순위나 폐쇄 플랫폼 내부 구현을 입증하지 않습니다.

## 구현

20 ms에서 기존 가중치 0.65를 보존하고 retention = 0.35^(dt/20), alpha = 1-retention으로 바꿉니다. 일정 속도에 대한 연속 샘플의 retention 곱은 전체 시간의 retention과 같으므로 양의 dt(1~100 ms), 동일 방향, 비포화 상태의 일정 속도 입력에서 샘플 수와 무관합니다. 20 ms는 기존 응답을 보존하기 위해 선택한 설계 기준이지 실측 입력 장치 주기는 아닙니다. 긴 공백은 기존처럼 관성을 폐기합니다. 동일 timestamp는 속도를 만들지 않되 정지/반전 시 이전 관성을 즉시 제거합니다. 위치는 계속 실제 delta를 따릅니다.

입력 장치 ID, 축 잠금, overscroll debt 제거, 100 ms stale gate, 0.65 px/ms flick threshold, 최대 120 ms projection/한 화면, 취소, 기존 화면 경계 및 모션 감소 정책은 그대로입니다. 페이지와 자유 폭 스트립이 동일 필터를 공유합니다. `input.rs`의 장치/시퀀스 라우팅과 `shell.rs`의 현재 배치 재검증/정착은 변경하지 않습니다. 새 의존성/프로토콜/타이머/외부 코드 없음.

## 전후 재현과 검증 범위

동일 조건: 1000 논리 px 화면, 초기 -1370 px (200 ms 간격으로 관성 없음), 이후 -40 px/40 ms, 1~40 ms 간격, 즉시 release. V8 독립 산술 모델(원본과 후보 수식 전사, 실제 Rust 실행 아님).

| 간격 | 이전 속도(px/ms) | 후보 속도(px/ms) | 이전→후보 페이지 |
| ---: | ---: | ---: | ---: |
| 4 ms | -0.9999724 | -0.8775 | 2→2 |
| 10 ms | -0.9849938 | -0.8775 | 2→2 |
| 20 ms | -0.8775 | -0.8775 | 2→2 |
| 40 ms | -0.65 | -0.8775 | 1→2 |

양 방향·두 모드·8 간격·두 시간 원점의 64개 모델 비교에서 후보 정착 불일치 0 (기존 32). 동일 timestamp의 정지/반전 8개 모델에서 기존 ±312 px 관성이 남았으나 후보 0. 이 수치는 연산 모델이며 GPU/입력 지연의 실측치가 아닙니다. 동일 timestamp의 같은 방향 delta는 위치에만 반영하므로 일반적인 임의 가속/동일 시간 이벤트 병합까지 동등하다고 주장하지 않습니다.

Rust 회귀 3개를 기존 `wm::gesture::tests`에 추가: timestamp wrap, 양 방향, 두 모드, 불규칙 interval, 취소, 101 ms stale, 동일 timestamp 정지/반전/계속 이동. 기존 compositor CI의 기본 및 native-session 빌드, Rust 1.80.1 빌드, 전체 단위/headless 검사 대상에 포함됩니다. 로컬 컨테이너는 네트워크 및 cargo/rustc, Qt, 실제 Wayland/GPU/터치패드가 없어 컴파일 및 실기기 실행은 미확인입니다. 추가 측정 없이 UX 우월성 또는 CPU/GPU 개선율을 주장하지 않습니다.

병합 전: CI 성공, 실제 60/120/144 Hz 출력과 저/고 샘플률 터치패드에서 동일 논리 궤적 비교, 빠른/느린 제스처 및 reversals, 작업 공간 경계, 잠금/VT/hotplug/취소 및 reduced motion. 동일 장비에서 입력부터 presentation까지 p50/p95/p99와 오정착 비율, CPU 비용(새 powf 포함)을 전후 교차 측정. 실측으로 감도가 부적절하면 20 ms 기준을 재검토합니다.
