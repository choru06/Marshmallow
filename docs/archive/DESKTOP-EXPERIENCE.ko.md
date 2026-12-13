# 마시멜로 OS 경험 통합 계획

목표는 서로 다른 OS를 흉내 내는 테마가 아니라, 터치·키보드·마우스를 오가는 일관된 데스크톱이다. 기능을 추가할 때 [컴포지터 평가](../compositor/COMPOSITOR-EVALUATION.ko.md)의 동일 장비 기준을 유지한다. 아래는 제품 목표이지 구현 완료 목록이 아니다.

| 참고 경험 (공개 문서) | 마시멜로의 설계 목표 | 검증 조건 |
| --- | --- | --- |
| [Windows Snap Assist](https://support.microsoft.com/en-us/windows/experience/snap-your-windows) · [FancyZones](https://learn.microsoft.com/en-us/windows/powertoys/fancyzones) | 반·사분면에서 확장 가능한 영역 배치, 빈 영역에 다음 앱 제안, 원래 자유 창 복원 | 홀수 크기·패널 제외 영역·앱 최소 크기·출력 변경, 포커스/원래 크기 보존 |
| [macOS 창 배치](https://support.apple.com/en-gb/guide/mac-help/mchl9674d0b0/26/mac/26) | 크기 유지 위치 정렬, 끊김 없는 창 전환, 사용자가 선택한 모션 감소 | 9개 정렬 위치, 스냅과 분리, 고정 창·잠금·grab에서 변경 없음 |
| [GNOME 키보드 탐색](https://help.gnome.org/gnome-help/shell-keyboard-shortcuts.html) | 창·검색·작업 공간 Overview의 일관된 접근, 키보드만으로 완료 | 취소 시 이전 포커스 복원, 숨겨진 창 처리, 키보드·터치 동등 접근 |
| [ChromeOS 데스크](https://support.google.com/chromebook/answer/9594869/set-up-and-manage-multiple-desktops-with-desks?hl=en) | 이름 있는 작업 공간 및 작업 단위 그룹화, 안전한 복원 | 비정상 종료·앱 누락·출력 제거에도 복원 실패가 다른 세션/데이터에 영향 없음 |
| [iPadOS Stage Manager](https://support.apple.com/en-ie/105075) | 태블릿 모드, 세로/가로의 적응형 작업 공간과 외부 화면 | 회전·터치 좌표 일치, 펜/IME/팝업 충돌 없음, 손가락으로 복구 가능 |
| [Niri](https://github.com/niri-wm/niri) | 선택형 가로 스크롤 타일링, 자유 창과 타일링의 명시적 전환 | 같은 앱 크기 제약 및 포커스 정책, 빠른 제스처 취소, 모션 감소 |
| [KWin 창 동작](https://docs.kde.org/trunk_kf6/en/kwin/kcontrol/windowbehaviour/index.html) | 개별 창 배치 및 키보드 중심 정책의 사용자 선택 | 설정 유효성 검사, 잘못된 규칙의 안전한 복구, 기존 설정 호환 |

## 통합 순서

1. **기반 안정성**: 실제 DRM/KMS·libinput·멀티 출력·회전·분수 배율·잠금·절전·IME·XWayland·포털. 별도 PR의 개발 완료와 main 통합 및 실기기 검증은 분리한다.
2. **창 배치 엔진**: 자유 창, 고정 스냅, 자동 타일링, 연속 스트립을 서로 다른 모드로 구분하고 복원 위치·포커스·입력 grab 정책은 공유한다. 이번 변경의 크기 유지 정렬은 자유 창에만 적용된다.
3. **셸 연결**: 동일한 창 액션을 키보드·터치·도크·Overview에서 사용하게 한다. 특권 제어는 별도의 신뢰 경계로 검증하고 미지원 동작은 노출하지 않는다. MIT 셸/데몬과 GPL 컴포지터 사이에는 기존 프로토콜/IPC 경계 유지.
4. **실측과 출시**: 기능 수 대신 동일 장비에서 p95/p99 프레임 시간, 창 전환 p95, PSS, idle CPU, 전력과 오류/복구율을 비교한다. 각 실험의 장치·해상도·주사율·앱·버전을 기록하고 미측정과 실패를 구분한다.

## 이번 기능의 수동 검증 (중첩 Wayland)

- 두 일반 창을 띄워 현재 창에만 Super+Ctrl+C를 적용한다. 창 크기와 다른 창 순서는 그대로이며, 포인터를 움직이지 않고 클릭해도 새 화면의 입력 대상과 일치해야 한다.
- 사용 가능 영역이 다른 화면에서 아홉 위치를 각각 검증한다. 기존 스냅 단축키 및 복원 위치에는 영향이 없어야 한다.
- 크기가 영역을 초과하는 창, 화면 회전 이후 크기, 레이어 포커스, 팝업 grab, 잠금, 단축키 억제를 확인한다. 기존 크기 조절 후 마지막 커밋이 위치를 되돌리지 않아야 한다.
- 성능 수치는 빌드/실측 없이 추정하지 않는다. 현재 단일 출력 0단계이며, 물리 장치 검증을 완료한 것으로 간주하지 않는다.
