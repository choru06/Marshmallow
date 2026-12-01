# Claude에서 이어서 작업하기

현재 기준 버전은 Marshmallow 0.1.0, 기본은 딸기우유입니다. 이 폴더가 로컬 Git 저장소이며 시작점은 `v0.1.0`입니다. 한국어로 작업하고 공개 배포는 사용자가 결정합니다.

## 먼저 볼 파일

- [디자인 가이드](docs/DESIGN.ko.md)와 [오프라인 견본](docs/스타일-가이드.html). 독은 하나의 캡슐 안에 같은 폭의 앱·홈·열린 창을 넣습니다. 중첩 표면의 모서리는 여백만큼 반경을 달리해 중심을 맞춥니다. 그림자는 아래 방향으로 옅게, 포인터를 누른 동안만 작은 당김을 적용합니다.
- [터치 셸](companion-shell/ScreenShell.qml)과 [창 상태](companion-shell/window-state/). 오른쪽 위 시계와 화면 폭 상단바는 32px입니다. 독은 하단 중앙에서 호출합니다. 전체화면에서는 상단바·독의 실제 입력 영역을 제외한 터치가 앱에 도달해야 합니다.
- [공통 치수](source/design.json), [낮 팔레트](source/palettes.json), [밤 팔레트](source/dark-palettes.json), [문구 검수](docs/한국어-문구.md). 공개 한국어 문구 변경 시 사용자가 요청한 agy Neon으로 검수합니다. 타사 앱의 창 제목과 아이콘은 앱이 제공한 원본을 따릅니다.
- [작업 전환기·잠금 화면](docs/SYSTEM-SURFACES.ko.md), [패널 없는 알림](docs/NOTIFICATION-CENTER.ko.md), [분할 화면](companion-shell/pairing/INTEGRATION.md). 잠금 화면은 KDE 인증을 유지하고 시계 주변의 국소 그라데이션을 쓰지 않습니다.

## 마지막으로 보고된 증상

최대화 창에서 아래 중앙으로 마우스를 내밀어 독을 꺼내면 창 높이가 줄었다 돌아온다는 제보가 있었습니다. 상단 32px 작업 영역을 화면마다 고정하고 표시용 상단바·독에서는 공간을 예약하지 않도록 분리했습니다. 창의 활성 상태는 상단바의 모양을 고르는 데 사용합니다. [수정과 검증](docs/상단바-창-상태.md)

회귀 확인은 가상 KWin에 일반 창과 최대화 창을 함께 열고, 포인터로 아래 중앙에 진입·이탈하는 동안 최대화 창의 y와 높이가 일정한지 측정합니다. 독·앱 서랍에 키보드 포커스를 주고 돌아오는 경우, 두 출력 간 이동, F11 전체화면, 세로 화면에서도 반복합니다. 실기기에서는 배율과 하단 터치 감도도 확인합니다.

## 검증과 설치

```sh
python3 tests/verify.py
python3 tests/test_system_surfaces.py
python3 companion-shell/pairing/tests/virtual_kwin.py
sh companion-shell/start.sh --check
```

설치한 사본은 현재 계정의 `~/.local/share/marshmallow-touch/0.1.0` 아래에 있습니다. 소스에서 작업한 뒤 [설치·제거 안내](docs/TOUCH-SESSION.ko.md)를 따라 검증본을 반영합니다. 설치된 파일을 직접 편집하면 제거 도구가 사용자 수정으로 판단해 중단합니다. 마시멜로 적용 전부터 있던 한글 입력기와 이전 패널의 설정은 개인 백업에 있으며, 개인 복원 도구와 안내는 저장소 옆 outputs 폴더에 있습니다.

검증은 Plasma 6.8.3, Qt 6.12.1, Quickshell 0.3.2를 기준으로 했습니다. 물리 태블릿의 자동 회전 센서, 멀티터치, 한글 가상 키보드, 다른 GPU의 투명 효과는 실기기에서 확인이 남았습니다. 데스크톱에서 Quickshell은 빌드 시점의 Qt 6.12.0과 설치된 Qt 6.12.1의 패치 버전 차이를 알렸습니다.
