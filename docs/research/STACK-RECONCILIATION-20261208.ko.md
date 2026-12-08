# 창 관리 임계 경로 — 최소 z-order 재조정 (2026-12-08)

기준: main `9d857882a6855d74394680e8fd0b918cbae4f66a` (통합 #925). #927 프레임 복구, #922 터치 취소, #924 크기 제약, #935 셸 큐 순서 등은 변경하지 않는다. 별도 운영체제 기능을 복제하지 않고 클릭·앱 전환·스냅·배치가 동일한 Stack/Space 계약을 사용하도록 비용을 줄인다.

## 근거

- [Windows Snap Assist](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-snap-layout-menu): 연속 배치의 효율, 앱의 최소 크기와 실제 배치 계약이 필요.
- [iPadOS 창 모드](https://support.apple.com/en-us/125309): 터치 앱 전환·창 조절. 입력 방식이 달라도 창 선택의 정합성이 중요.
- [GNOME 포커스 탈취 방지](https://blogs.gnome.org/shell-dev/2024/09/20/understanding-gnome-shells-focus-stealing-prevention/) 및 [KWin 동작 설정](https://docs.kde.org/trunk_kf6/en/kwin/kcontrol/windowbehaviour/index.html): 사용자 의도와 앱 요청의 구분. 이번 변경은 활성화 권한이나 포커스 정책 자체를 바꾸지 않는다.
- [COSMIC 단축키](https://support.system76.com/support/pop-cosmic-keyboard-shortcuts), [Hyprland dispatchers](https://wiki.hypr.land/0.54.0/configuring/dispatchers/), [Niri recent windows](https://niri-wm.github.io/niri/Configuration%3A-Recent-Windows.html): 그룹, 방향, 최근 창 순서 등 다양한 작업 흐름. 물리 z-order와 선택 정책을 분리하고 기존 순환 계약을 유지한다.
- [Smithay 0.7 Space 소스](https://docs.rs/smithay/0.7.0/src/smithay/desktop/space/mod.rs.html): raise_element는 선형 위치 탐색, 제거, push, z-index 정렬을 수행한다. false는 활성화 상태를 변경하지 않는다. elements()는 back-to-front 순서다. 외부 코드 복사 없이 공개 API와 독자 알고리즘을 사용했다.

## 비용과 불변식

기존 sync_space는 순서가 이미 같은 경우에도 N번 raise하고 전체 Window 핸들을 복제한다. 새 경로는 동일 순서에서 비교 후 즉시 반환하고 redraw 요구는 유지한다. 동일한 고유 창 집합 및 단일 z-index일 때 현재 순서의 부분수열인 목표 순서의 최장 접두부는 그대로 두고, 나머지만 목표 순으로 raise한다. 그 접두부보다 더 많은 창을 남길 수 없다(raise하지 않은 창들의 상대 순서는 불변이며 raise된 창은 그 뒤로 이동). 집합 불일치 또는 복수 z-index에서는 원래 전체 재생으로 돌아간다. 창 순환은 기존의 인접 슬롯 교환을 순회 중 실행해 슬롯 Vec 할당을 없앤다. 최소화/다른 작업 공간 슬롯은 불변이다.

## 동일 입력에서의 연산 횟수 (시간 측정 아님)

| 창 수 | 기존 모든 sync | 변경: 동일 순서 | 변경: 단일 승격 또는 역순환 | 변경: 정순환 |
|---:|---:|---:|---:|---:|
| 4 | 4 | 0 | 1 | 3 |
| 16 | 16 | 0 | 1 | 15 |
| 64 | 64 | 0 | 1 | 63 |
| 256 | 256 | 0 | 1 | 255 |

JavaScript 독립 모델에서 같은 초기 순서/목표 순서로 기존 전체 raise와 최소 접미부를 비교: 0–8개 창의 순열 46,234개, 멤버십 불일치 포함 154개, 슬롯 마스크·순환 방향 2,046개에서 동등성을 검사했다. 이것은 Rust 컴파일/Smithay 실행/실기기 지연 벤치마크를 대체하지 않는다. Rust 단위 테스트에는 0–7 순열, 멤버십 불일치, 동작별 연산 횟수, 숨김/타 작업 공간 포함 마스크를 추가했고 실제 xdg-shell 테스트에는 Space/Stack 순서와 포커스, geometry 및 숨김 불변식을 추가했다.

## 검증 및 남은 범위

- 이 작업 환경의 git clone은 DNS 실패, rustc/cargo는 사용 불가. Rust red/green, 전체 테스트, MSRV, CI 완료는 확인하지 못했다.
- 기존 compositor 워크플로의 cargo build/test 및 MSRV 검사를 사용한다. main의 push compositor CI는 조회 당시 pending이었다.
- 동일 장치에서 4/16/64/256개의 실제 창을 열고 100회 이상 클릭 승격·Alt+Tab/역순환·스냅을 반복해 p50/p95/p99 이벤트 처리 시간, frame/presentation 지연과 CPU 사용률을 전후 비교하는 후속 실측이 필요하다. nested 결과와 GPU/DRM 실기기 결과는 구분한다.
- 프로토콜 변경 없음. Wayland 입력/포커스 정책, 사용자 지정 workspace, 창 복원, lock과 layer 우선순위는 기존 코드 유지. 실제 프로토콜 테스트 결과를 확인하기 전에는 병합하지 않는다.
- macOS/Android 실제 장치 및 전체 경쟁 환경의 런타임 비교는 미실행. 기존 제품의 전체 우월성이나 FPS 향상을 주장하지 않는다.
