# Overview 직접 터치 조작 품질
## 기준과 선정
기준 main: `a08aff8c89a49d6f3b32bedcd9af5fde776737ac`. 자체 컴포지터의 Overview는 이미 실시간 창 카드, 작업 공간 이동, 검색, 닫기 확인과 단축키를 제공한다. 기존 AGENTS.md의 주요 터치 목표 48×48 논리 px과 달리 창 관리 버튼은 32×32였다. #535/#542(다중 출력·페이싱), #556/#561(스트립과 제스처), #922(숨겨진 창 터치 취소)는 열린 PR이므로 여기에서 재구현하지 않는다.

공개 동작·설계 자료 비교(실기기 측정 또는 경쟁 제품 소스 분석이 아님):
- [Windows Snap](https://support.microsoft.com/en-us/windows/experience/snap-your-windows)과 [touch targeting](https://learn.microsoft.com/en-us/windows/apps/develop/input/guidelines-for-targeting): 안내형 배치, 40×40 기준. 스냅 추천만으로 조작 정확성을 보장하지는 않는다.
- [macOS Mission Control](https://support.apple.com/guide/mac-help/view-open-windows-spaces-mission-control-mh35798/mac), [iPadOS windows](https://developer.apple.com/design/human-interface-guidelines/windows), [Apple accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility): 창/공간 개요와 44pt 기본 터치 크기. 포인터 중심의 작은 컨트롤을 터치에 그대로 적용하지 않는다.
- [Android accessibility](https://developer.android.com/guide/topics/ui/accessibility/views/apps-views): 48dp 터치 영역. 모바일의 전용 앱 모델과 달리 마시멜로는 임의 크기의 데스크톱 창을 유지한다.
- [GNOME pointer/touch](https://developer.gnome.org/hig/guidelines/pointer-touch.html): 입력 장치와 능력 차이를 고려한 목표 크기. [KDE KWin effects](https://develop.kde.org/docs/plasma/kwineffect/): 컴포지터 내 상호작용 표면과 확장성. [COSMIC](https://system76.com/support/pop-basics/): 작업 공간 개요와 선택적 자동 타일링. [Hyprland gestures](https://wiki.hypr.land/configuring/core/binds/gestures/): 1:1 제스처. [Niri gestures](https://niri-wm.github.io/niri/Gestures.html): 공간 탐색의 직접 조작. 이들 장점은 버튼의 크기·입력 소유권·실제 창 수명에 대한 일관된 계약을 대체하지 않는다.

## 설계
공유 card_controls를 48×48, 간격 8, 안쪽 여백 4 논리 px로 수정한다. 넓이가 112 미만 또는 높이가 88 미만이면 두 버튼을 생략한다. 버튼의 마지막 행은 제목 영역에 진입하지 않으며 경계는 half-open이다. 작은 카드에서 닫기 확인 없이 실행하지 않는 기존 정책과 최소화 키보드 경로는 유지한다. 표시 버튼과 hit-test가 하나의 사각형을 사용하고, 아이콘은 실제 사각형 중심에 배치한다. 새 의존성과 외부 구현 코드는 없다.

## 검증
- 기존 32²=1024 대비 48²=2304 논리 px²: 2.25배(125% 증가). 기하학적 면적 지표이며 실제 터치 성공률이나 성능 벤치마크가 아니다.
- 동일 기하 모델(정수 좌표, 401×169×3=203307 케이스): 112..512 너비, 88..256 높이, 음수/영점/양수 원점에서 제목·간격·포함 불변식 통과. 격리 JS 모델이고 Rust 실행이 아니다.
- Rust 회귀: 실제 card_controls 크기와 경계, overflow 입력, 실제 headless backend 입력 dispatcher를 거친 최소화/복원 및 guest wl_touch 비전달 검사 추가. 기존 고정 좌표 smoke 검사는 유지한다.
- 컨테이너는 GitHub DNS 및 rustc/cargo가 없어 clone, Rust RED/GREEN, MSRV, 실제 Wayland 및 GPU/입력 지연 측정을 실행하지 못했다. CI에서 `cargo test --locked --manifest-path compositor/Cargo.toml` 및 MSRV 빌드 필요. 실기기에서 가로·세로·소수 배율, 터치 오류율, 모션/키보드/한글 확인 필요. PR은 검증 미완료 Draft.
- 코드 출처: 저장소 기존 GPL-3.0-or-later 코드 수정, 공개 동작 문서만 참고. Smithay 유래 파일의 기존 고지 유지.
