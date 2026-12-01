# Plasma 알림과 제어 센터

패널이 없는 마시멜로 셸에서는 **시계 → 알림 센터**를 눌러 KDE의 알림 이력을 엽니다. 바탕화면의 작은 종을 직접 눌러도 같은 이력이 열립니다. 앱의 알림은 기존 `plasmashell`이 받고 보관합니다. 배너에서 **최소화**(아래 화살표)를 누르면 이력에 남고, 이력에서 그 항목의 **닫기**(×)를 누르면 지워집니다.

![패널 없는 실제 가로 화면, 회전 후 같은 알림, 제어 센터의 벨로 연 KDE 이력, 민트 중요 알림](../art/Notifications.png)

## 기존 패널에서 전환하기

기존 알림을 유지하려면 **마지막 패널을 제거하기 전에 데스크톱 알림 위젯부터 준비**하세요. 아래 명령은 배포 폴더 최상위에서, 실제 전환을 맡은 사용자가 해당 Plasma 세션 안에서 실행합니다. 준비 도구는 활성 데스크톱에 있는 KDE 알림 위젯을 재사용하고, 없으면 접혀 있는 기본 위젯 하나를 추가합니다. 성공하면 위젯 번호가 출력됩니다. [전환 도구](../native-notifications/desktop_history.py)

1. 패널을 둔 상태에서 `python3 native-notifications/desktop_history.py --prepare-transition`을 실행하고 위젯 번호를 확인하세요. 준비에 실패하면 기존 패널을 유지한 상태에서 오류를 확인하세요.
2. 전환하려는 기존 패널만 Plasma 편집 모드에서 제거하세요. 그동안 같은 Plasma·KWin 세션을 유지하세요. `qdbus6 org.kde.plasmashell /PlasmaShell org.kde.PlasmaShell.evaluateScript 'print(panels().length)'`로 패널 수가 0인지 확인할 수 있습니다.
3. `python3 native-notifications/desktop_history.py --ensure`를 실행하면 준비한 위젯 번호가 다시 나옵니다. 새 셸은 `./companion-shell/start.sh --run`으로 시작합니다. 셸이 시작될 때도 패널 없는 데스크톱의 알림 위젯을 준비합니다.
4. 오른쪽 위 시계를 누르고 **알림 센터**를 선택하세요. 명령줄에서 직접 열거나 닫으려면 `python3 native-notifications/desktop_history.py`를 실행하세요. 기존 사용자 단축키를 유지하며 키가 없는 위젯도 KDE의 기본 활성화 동작으로 열립니다. [셸 진입 처리](../companion-shell/notification-center/open_history.py)

별도 시험 프로필에서 패널에 도착한 ID 1을 최소화한 뒤 위 순서로 전환했습니다. 마지막 패널이 사라지는 동안 D-Bus 소유자와 PID가 유지됐고, 새 위젯에서 원래 제목·본문·메모 열기 버튼이 보였습니다. 준비 도구를 동시에 두 번 실행해도 위젯은 하나였습니다. 새 위젯의 접근성 버튼은 가로 (1507, 95), 세로 (915, 95)에서 각각 58×58이었습니다. 화면 위쪽 48픽셀의 시계 입력 영역과 겹치지 않았습니다. 기존 위젯을 크게 펼쳐 둔 사용자는 같은 자리에서 이력을 읽을 수 있습니다. KDE가 이미 펼친 위젯은 계속 펼쳐 둡니다.

## 실제 화면과 조작

2026년 12월 2일, Plasma·KWin 6.8.3, Qt 6.12.1, Wayland, 배율 100%에서 확인했습니다. 임시 HOME과 XDG 디렉터리, 전용 세션 D-Bus와 가상 KWin을 사용했습니다. 알림 위젯이 전혀 없는 새 프로필에서는 초기 알림 서비스 소유자가 없었습니다. 새 셸을 시작하자 기본 알림 위젯 한 개가 생겼고 패널 수는 0을 유지했습니다. 각 실행에서 `org.freedesktop.Notifications`의 소유 PID가 그 시험의 `plasmashell` PID와 일치했습니다. 시험 글꼴은 동봉한 나눔스퀘어라운드를 임시 KDE 일반 글꼴로 선택했습니다. 실제 Plasma 알림은 사용자가 선택한 KDE 글꼴을 따릅니다.

| 시험 | 화면에서 확인한 결과 |
| --- | --- |
| 딸기우유 일반 알림 | 기본 토스트 시험의 발신자가 ‘다운로드를 마쳤습니다’ 한 건을 보냈습니다. 같은 ID 1을 유지한 채 1600×1000에서 1000×1600으로 회전했습니다. 명시적 오른쪽 위 배치에서 왼쪽 위 좌표는 (1200, 36)과 (600, 36), 크기는 모두 364×196, 위와 오른쪽 여백은 각각 36 논리 픽셀이었습니다. 위 이미지에는 새 셸 시계와 겹치지 않도록 위치를 **왼쪽 위**로 선택한 별도 실행을 담았습니다. 이 실행은 KDE에 시험 발신자의 데스크톱 항목을 등록했으며, 토스트는 두 방향 모두 (36, 36)에서 364×183이었습니다. |
| 일반 알림 동작 | 최소화·닫기의 접근성 영역은 각각 54×54, ‘폴더 열기’는 91×50이었습니다. 세로에서 실제 접근성 동작을 누르자 발신자가 `ActionInvoked(1, "show-folder")`를 받았습니다. 닫기는 `NotificationClosed(1, 2)`를 보냈습니다. 닫은 뒤 두 방향 모두 프레임과 그림자가 있던 396×228 영역이 발신 전과 픽셀 단위로 같았습니다. |
| 민트와 중요 알림 | 별도 프로필에서 같은 파일 알림을 민트로 표시한 뒤, 같은 ID의 긴급도를 일반(1)에서 중요(2)로 갱신했습니다. 일반 알림의 본문색은 딸기우유 `#493239`에서 민트 `#30473C`, 동작 버튼의 면색은 `#FFF0F0`에서 `#EEF8F1`로 바뀌었습니다. 중요 배너의 왼쪽에는 민트 색상표의 중립 강조색 `#734A15`가 4픽셀 폭으로 나타났습니다. |
| 최소화한 알림의 이력 | 기존 트레이를 둔 가로·세로 각각의 새 세션에서 ‘마시멜로 메모’ 한 건을 보냈습니다. 최소화한 뒤 트레이의 알림을 열자 제목·본문·‘메모 열기’가 남았습니다. Esc로 이력을 닫았다가 다시 열어도 같은 항목이 보였습니다. 동작 버튼의 왼쪽에서 2픽셀 안쪽을 가상 터치하자 `ActionInvoked(1, "open")`을 받았습니다. 이력의 ×를 터치하자 `NotificationClosed(1, 2)`가 전달되고 항목이 사라졌습니다. |
| 패널 없는 기본 이력 | 세로 출력에서 새 셸의 ‘알림 센터 열기’를 눌러 KDE가 그린 364×472 이력을 확인했습니다. ‘폴더 열기’의 영역은 91×50이었고 등록된 시험 발신자에게 동작 키가 도착했습니다. 27줄 메모를 사용한 별도 시험에서는 스크롤로 맨 아래 동작 버튼이 285픽셀 올라와 보였고 다시 올리자 원위치로 돌아갔습니다. |
| 기존 트레이와의 비교 | 짧은 상태 패널을 사용하는 경우 트레이 이력 외곽은 472×472, 메모 행은 432×141, ‘메모 열기’는 95×50, 복원·닫기는 각각 54×54였습니다. 높이 32인 패널의 종은 22×24로 48×48 목표보다 작았습니다. |

알림에 `resident=true`, 시간 제한 0을 지정해 한 건으로 동작 실행과 닫기를 차례로 시험했습니다. 이력과 토스트 시험은 독립 세션입니다. 시험 발신자는 앱의 동작 키 수신을 기록했습니다.

### 패널 너비에 따른 배치

패널이 0개일 때 **알림 아이콘 근처**는 시험한 왼쪽 위 위젯에서도 가로·세로 토스트를 화면 안에 놓았습니다. 기존 32픽셀 패널을 유지한다면 **시스템 설정 → 알림 → 팝업 → 위치 → 선택… → 오른쪽 위 칸**을 고르면 됩니다. KDE의 **알림 아이콘 근처** 배치는 가로 패널의 폭이 토스트보다 작으면 그 패널의 가운데에 토스트를 놓습니다. 현재 템플릿의 짧은 상태 패널로 재현한 메모 알림은 가로 x=1312, 세로 x=712에서 시작했고 너비는 364였습니다. 양쪽 모두 오른쪽 76픽셀이 잘렸습니다. 닫기는 화면 너비보다 22픽셀 더 오른쪽에서 시작했습니다. KDE의 **팝업 위치**를 오른쪽 위로 선택하면 `plasmanotifyrc`의 `[Notifications]` 그룹에 `PopupPosition=TopRight`가 설정되고 두 방향의 버튼이 모두 화면 안에 들어왔습니다. 트레이 이력 창은 두 배치에서 화면 안에 열렸습니다. [Plasma 6.8.3 알림 배치 코드](https://invent.kde.org/plasma/plasma-workspace/-/blob/v6.8.3/applets/notifications/global/Globals.qml#L137)

## 테마가 그리는 부분

| 부분 | 색·모양의 출처 |
| --- | --- |
| 토스트·중요 배너·이력 창의 외곽 | 세 표면이 모두 일반 Plasma 스타일 자산인 `dialogs/background`를 사용합니다. 활성 스타일의 9분할 프레임, 마스크, 그림자와 KDE 색상표의 View 배경을 읽습니다. 마시멜로의 콘텐츠 여백은 20, 외곽과 마스크의 기준 반경은 16 논리 픽셀입니다. [설치되는 공용 프레임](../data/plasma/desktoptheme/org.marshmallow.soft/dialogs/background.svg) · [KDE 창의 기본 프레임](https://invent.kde.org/plasma/libplasma/-/blob/v6.8.3/src/plasmaquick/plasmawindow.h#L82) |
| 모서리·그림자 | 최종 딸기우유 토스트는 위쪽 두 꼭짓점에서 벽지가 그대로 보이고 아래쪽 두 꼭짓점에 그림자가 남았습니다. 두 축으로 15픽셀 들어가면 면색이 보였습니다. 가로·세로 모두 중앙 수직선에서 배경 대비 RGB 한 채널이라도 2/255 이상 변한 범위는 위 0, 아래 15픽셀이었습니다. 1/255까지 포함하면 아래 16픽셀입니다. 딸기우유 토스트의 주요 합성 면색은 `#FFF7F8`와 `#FFF7F7`이었습니다. [기하 원본](../source/design.json) · [팔레트](../source/palettes.json) |
| 앱 동작·중요도·이력 행 | ‘폴더 열기’ 등은 `widgets/button`을 쓰는 Plasma 컨트롤입니다. 중요도 선과 시간 표시줄의 크기, 본문 줄 수, 헤더 배치, 동작 순서, 목록 스크롤은 KDE가 정합니다. 이력의 평상시 행은 외곽 안에 배치되고, 키보드로 선택한 행에는 공용 `widgets/listitem` 포커스가 그려집니다. 각 행에 독립적인 16픽셀 마스크를 적용하는 구조는 없습니다. [배너 구현](https://invent.kde.org/plasma/plasma-workspace/-/blob/v6.8.3/applets/notifications/delegates/DelegatePopup.qml#L55) · [이력 포커스](https://invent.kde.org/plasma/plasma-workspace/-/blob/v6.8.3/applets/notifications/FullRepresentation.qml#L339) |

시험 중 KSvg가 임시 데이터 디렉터리에 설치한 `translucent/dialogs/background.svg`를 실제로 열었습니다. 설치된 알림 애플릿의 QML 자원 27개를 KDE 6.8.3 태그와 대조했습니다. 알림 전용 배경 SVG 경로가 없어 이 패키지는 공용 프레임과 버튼을 그대로 사용합니다. Plasma 스타일의 알림 아이콘 자산과 팝업의 배경은 용도가 다릅니다. [KDE 스타일 요소 규격](https://develop.kde.org/docs/plasma/theme/theme-elements/)

## 제어 센터의 접근성과 문구

800×1280 가상 출력에서 동반 셸의 오른쪽 위 **제어 센터**를 터치해 열었습니다. 날짜, 음량, 기기 설정과 **모양과 움직임**이 있는 화면입니다. 실제 Qt 접근성 트리와 키 입력, 전용 PipeWire 가상 출력을 사용했습니다. [제어 센터](../companion-shell/Controls.qml)

- Tab은 닫기 → 알림 센터 열기 → 독 열기 → 기기 설정 → 모양과 움직임 → 음량 내리기·올리기·음소거 → 디스플레이·네트워크·오디오·블루투스 순서로 이동한 뒤 닫기로 돌아왔습니다. ‘알림 센터 열기’와 ‘독 열기’는 각각 204×50이었습니다. 두 설정 탭은 각각 204×50이고 가로 간격은 8픽셀입니다. 기기 설정 바로가기 네 개도 두 열에서 폭 204, 높이 61, 간격 8로 맞았습니다.
- 음량 버튼 두 개는 각각 48×50이며 읽기 이름이 ‘음량 5% 낮추기’와 ‘음량 5% 높이기’였습니다. 가상 출력에서 45% → 50% → 45%가 됐습니다. 음소거하면 읽기 이름이 ‘음소거 해제’로 바뀌었고 해제 뒤 45%로 돌아왔습니다.
- 두 탭은 AT-SPI에 선택 상태와 `Set Focus` 동작을 노출했습니다. 직접 누르는 `Press` 동작은 노출되지 않았습니다. 포커스를 준 뒤 Space를 누르면 ‘모양과 움직임’이 선택됐고 Esc로 화면이 닫혔습니다. 보조기술에서 탭을 한 동작으로 선택할 수 있도록 셸 담당자에게 접근성 선택 동작 연결을 권합니다.
- ‘네트워크’는 토글로 오해할 수 있어 읽기 이름을 **네트워크 설정 열기**로 쓰면 목적이 분명합니다. 스크린 리더가 전달하는 실제 음성, 물리 태블릿의 터치 정확도는 별도 확인 대상입니다. [패키지 한국어 검수 기록](한국어-문구.md)

## 다시 확인하기

패키지 루트에서 실행합니다. Linux의 Plasma 6, 가상 출력이 있는 KWin, KScreen, Spectacle, AT-SPI, Python 3의 dbus·PyGObject·Pycairo 바인딩이 필요합니다. 셸 경로 시험에는 Quickshell도 필요합니다. 아래 `/경로/작업폴더`를 시험 결과를 둘 기존 디렉터리로 바꾸세요. 각 명령은 새 임시 프로필을 만듭니다.

```sh
evidence_dir=$(mktemp -d /경로/작업폴더/notifications.XXXXXXXX)
python3 tests/notifications/native_toast.py "$evidence_dir/toast"
python3 tests/notifications/check_render.py "$evidence_dir"/toast/run-*
python3 tests/notifications/native_toast.py "$evidence_dir/mint" --palette Mint --critical
python3 tests/notifications/check_render.py "$evidence_dir"/mint/run-* --palette Mint
python3 tests/notifications/native_toast.py "$evidence_dir/shell" --layout shell --position TopLeft
```

기본 시험은 패널 0개와 데스크톱 알림 위젯 1개에서 서비스 소유자, 버튼의 화면 내 배치, 동작·닫기 신호와 배경 복원을 검사합니다. `--layout shell`은 위젯이 없는 프로필에서 실제 동반 셸을 시작해 기본 서비스를 준비하고 시계 → 알림 센터 → 이력의 앱 동작을 확인합니다. `shell-result.json`과 `shell-history.png`가 그 결과입니다. 기존 컴팩트 패널의 잘림을 비교하려면 `--layout panels --position CloseToWidget`을 사용합니다. [가상 KWin 시험](../tests/notifications/native_toast.py) · [화면 색·모서리·그림자 검사](../tests/notifications/check_render.py)

두 시험 알림과 메뉴 경로는 agy의 Gemini 4 Neon High에서 실제 문구를 검수했습니다. [한국어 문구 기록](한국어-문구.md)
