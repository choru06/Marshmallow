# Marshmallow · 마시멜로

KDE Plasma 6에서 쓰는 터치 중심의 데스크톱 테마입니다. 딸기우유색 종이 위에 코코아색 글자를 얹고, 버튼을 누르면 그림자가 짧아졌다가 부드럽게 돌아옵니다. 가로에서는 두 창을 좌우로, 세로에서는 위아래로 펼쳐 쓸 수 있습니다.

![딸기우유 테마의 실제 Plasma 바탕 화면과 Dolphin 창](art/Workspace.png)

[세로 화면](art/Native-Portrait.png) · [앱 서랍](art/Touch-Apps.png) · [스타일 가이드](docs/DESIGN.ko.md) · [눌러보는 견본](docs/스타일-가이드.html) · [검증 환경](VERIFICATION.md)

## 시작하기

Linux와 Python 3, KDE Plasma 6가 필요합니다. 압축을 풀고 이 파일이 있는 폴더에서 실행합니다. 첫 줄에서 설치 대상을 읽어본 뒤, 다음 줄로 현재 사용자 계정에 테마 파일을 추가할 수 있습니다.

```sh
python3 manage.py install
python3 manage.py install --apply
```

**시스템 설정 → 색상 및 테마 → 전역 테마**에서 **마시멜로 · 딸기우유**를 선택합니다. 크림·라벤더·민트와 각 색상의 밤 테마도 같은 위치에 있습니다. 어두운 창 장식과 색상 스킴을 함께 쓰려면 밤 전역 테마를 고르세요. [다크 모드](docs/DARK.ko.md) 이전 벽지가 고정된 화면은 바탕화면 설정에서 해당 색상의 마시멜로 배경을 선택하세요. 아이콘은 **Marshmallow Paper**, 창 장식은 **Marshmallow Touch**입니다.

독은 두 방식 중 하나를 고를 수 있습니다.

- **Plasma 기본 패널을 쓰려면** 편집 모드의 **패널 추가 → 마시멜로 · 두 개의 섬**을 선택하세요. 오른쪽 위에는 시계와 트레이, 아래 가운데에는 앱 실행과 창 전환을 위한 독이 생깁니다. 이전 패널이 같은 자리에 있으면 편집 모드에서 원하는 위치로 옮길 수 있습니다.
- **터치용 앱 서랍과 제어 센터를 쓰려면** 아래 셸을 실행하세요. 압축을 푼 폴더를 계속 사용합니다. 폴더 속 앱과 글꼴을 직접 읽기 때문에 다른 곳으로 옮길 때는 셸을 종료한 뒤 다시 실행합니다.

```sh
sh companion-shell/start.sh --check
sh companion-shell/start.sh --run
```

터치 셸에는 Plasma **Wayland**, **Quickshell**(`qs`), Python 3, systemd의 `busctl`이 필요합니다. 열린 터미널에서 **Ctrl+C**로 끝낼 수 있습니다. 기본 설치와 터치 셸 실행은 별개이며, 설치 도구가 데스크톱을 다시 시작하거나 자동 시작 항목을 만들지 않습니다. [셸 실행·설정](companion-shell/README.ko.md)

### 터치 셸을 계속 사용하려면

사용자 폴더에 터치 셸을 설치하고 KDE 로그인 때 시작하려면 아래 명령을 실행합니다. `--desktop-font`는 나눔스퀘어라운드를 시스템 글꼴 목록에, `--gtk3`는 네 가지 GTK 3 스타일을 테마 목록에 추가합니다. 필요한 옵션만 선택할 수 있습니다.

```sh
python3 touch_session.py install --autostart --desktop-font --gtk3 --apply
```

## 태블릿에서

독과 패널은 손가락을 따라 움직이고, 손을 놓을 때 제스처를 완료합니다. 짧게 끌었다 놓으면 돌아오며, 세로 스크롤과 가로 스와이프를 구분합니다. **[태블릿 제스처 안내](docs/TABLET-GESTURES.ko.md)**에서 전체 조작과 취소 방법을 볼 수 있습니다.

| 하고 싶은 일 | 조작 |
| --- | --- |
| 앱 열기 | 아래 중앙 손잡이를 누르거나 위로 밀면 독이 올라옵니다. 독을 위로 밀거나 맨 왼쪽 버튼을 눌러 앱 보관함을 엽니다. 앱 목록을 좌우로 밀어 분류를 바꿉니다. 앱을 길게 누르거나 **⋯**를 누르면 열기·고정 메뉴가 나타납니다. |
| 두 창 함께 쓰기 | 열린 창에서 **두 창 나란히**를 선택하고 창 두 개를 고릅니다. 지원 환경에서는 자리 교환, 비율 변경, 원래 위치로 복원할 수 있습니다. [두 창 배치](companion-shell/pairing/INTEGRATION.md) |
| 기기와 모양 조절 | 오른쪽 위 시계를 눌러 제어 센터를 엽니다. 최대화 창은 일자 상단바 아래 32px에서 시작합니다. F11 전체화면에서는 아래 중앙에서 독을 꺼낼 수 있습니다. Wi-Fi·블루투스·방해 금지·음소거를 켜고 끄고, 음량과 밝기를 막대로 바꿉니다. **모양과 움직임**에서 색상, 화면 모서리, 서체, 움직임 줄이기와 표면 재질을 바꿀 수 있습니다. |
| 창 사이 이동 | 왼쪽 위 앱 이름을 아래로 밀거나 독의 **열린 창**을 누릅니다. 열린 창 목록이나 KWin의 한눈에 보기에서 전환합니다. 고급 창 배치는 시스템의 타일 편집기를 엽니다. |
| 패널과 알림 조작 | 패널 손잡이를 바깥 방향으로 밀어 닫고, 하위 화면의 제목을 오른쪽으로 밀어 돌아갑니다. 셸 알림 팝업은 옆으로 밀어 보관하고 이력에서는 옆으로 밀어 지웁니다. 누르고 있는 동안 알림이 자동으로 사라지지 않습니다. |
| 색과 모양 고르기 | 딸기우유·크림·라벤더·민트 중 하나를 선택합니다. 전역 테마는 Plasma를, 제어 센터의 색상은 터치 셸을 바꿉니다. |

기본 서체는 끝이 살짝 둥근 **나눔스퀘어라운드**입니다. 터치 셸 안에서 SUIT와 시스템 서체도 고를 수 있습니다. 독과 창의 크기는 논리 픽셀 기준이라 화면 배율을 따릅니다. [한글 작은 글씨 비교](typography/rounded/README.ko.md) · [서체 세 가지 비교](typography/README.ko.md)

## 디저트 모션 스튜디오

**제어 센터 → 모양과 움직임 → 디저트 모션 스튜디오**에서 움직임을 조합합니다. 마시멜로 기본 리듬과 Apple·Material·One UI·Fluent에서 영감을 받은 리듬에 **마시멜로·푸딩·젤리·캐러멜·마카롱·소르베·수플레·모찌**의 질감을 더할 수 있습니다. 40개 조합에 속도, 탄성, 감쇠, 늘어남, 눌림, 이동 거리와 영역별 시간을 조절하고 나만의 레시피 4개를 저장합니다.

패널·버튼·독 견본에서 바로 비교하고 같은 설정을 셸 전반에 적용합니다. 움직임 줄이기와 애니메이션 끄기는 선택한 레시피보다 우선합니다. [조합·조절·구현 안내](docs/MOTION-RECIPES.ko.md)

![네 가지 리듬과 디저트를 실제 QML 견본에서 비교](art/Motion-Recipes.gif)

[스튜디오 화면](art/Motion-Studio.png) · [8가지 디저트](art/Motion-Desserts.png) · [세부 조절](art/Motion-Tuning.png) · [320px 화면](art/Motion-Studio-Compact.png)

격리된 설정으로 실행한 실제 QML 미리보기입니다. GIF는 비교를 위해 반복되며, 셸의 미리보기는 직접 재생할 때만 움직입니다.

## 앱 안쪽까지

| 화면 | 적용 범위 |
| --- | --- |
| Plasma·KDE 앱 | 색상 스킴, 독과 팝업, 원본 앱·폴더 아이콘, 시스템이 그리는 창 장식 |
| Qt Widgets | 선택형 실행기로 버튼·입력·탭·메뉴·선택색과 아래쪽 그림자 적용. Dolphin을 실제 창으로 검증했습니다. [Qt 앱](apps/README.ko.md) |
| GTK 3 | 선택형 실행기로 네 팔레트와 GTK 컨트롤을 적용합니다. [GTK 3 앱](apps/gtk3/README.ko.md) |
| Firefox·Chromium | 탭·도구 모음·주소창의 색을 맞추는 정적 테마 8종입니다. [브라우저별 사용법](apps/browser/README.ko.md) |
| 자체 화면을 그리는 앱 | 웹 콘텐츠, Electron·GTK 4/libadwaita, 클라이언트 쪽 제목 표시줄, 원격·샌드박스 앱은 각 앱이 허용하는 스타일 범위를 따릅니다. |

터치 셸의 앱 테마 옵션을 켜면 지원 목록의 로컬 Qt 앱을 앱 서랍에서 선택한 색으로 실행합니다. 앱마다 이미 실행 중인 창으로 요청을 전달하는 방식이 다릅니다. [앱 서랍의 실행 조건](companion-shell/app-launch/integration.md)

## 잠금 화면·창 전환·알림

- **잠금 화면**의 배경 플러그인에서 마시멜로를 선택합니다. 암호 입력과 지문 인증 등은 기기의 KDE 잠금 화면이 담당합니다.
- **시스템 설정 → 창 관리 → 작업 전환기**에서 마시멜로를 선택하면 Alt+Tab에서 여러 창의 실시간 미리보기가 한꺼번에 표시됩니다.
- **제어 센터 → 알림 센터**에서 Plasma의 실제 이력을 엽니다. 네이티브 알림 배너와 이력 팝업에는 Plasma의 공통 표면을 사용합니다. [알림 동작](docs/NOTIFICATION-CENTER.ko.md) · [잠금 배경과 작업 전환기](docs/SYSTEM-SURFACES.ko.md)

## 직접 바꾸기

[디자인 가이드](docs/DESIGN.ko.md)에는 모서리·정렬 기준, 터치 크기, 네 가지 색과 한글 서체, 눌림·복귀 시간, 실제 화면에서 확인할 장면을 담았습니다. [공통 치수](source/design.json), [팔레트](source/palettes.json), [아이콘 원본](source/build_icons.py), [벽지 원본](art/Strawberry-Landscape.svg)을 편집할 수 있습니다.

```sh
python3 source/build_design.py
python3 source/build_theme.py
python3 tests/verify.py
```

선택형 스타일은 각 폴더의 생성기로 다시 만듭니다. 글꼴·아이콘 원본 라이선스와 편집 범위는 [제삼자 자료](THIRD_PARTY.md)와 [라이선스](LICENSE)에 있습니다. [기여 안내](CONTRIBUTING.md)

## 제거하기

1. 다른 전역 테마·아이콘·창 장식·배경을 선택합니다. 선택형 셸을 실행 중이면 종료합니다.
2. 추가한 네이티브 패널을 지우려면 편집 모드에서 각각의 패널 설정을 열어 **패널 삭제**를 선택합니다.
3. 아래 명령으로 설치 기록을 확인하고 리소스를 제거합니다.

```sh
python3 manage.py remove
python3 manage.py remove --apply
python3 touch_session.py remove --apply
```

같은 이름의 기존 파일이 있으면 설치를 멈춥니다. 설치 뒤 사용자가 직접 수정하거나 더한 파일이 있으면 제거를 멈추고 해당 경로를 보여줍니다. 선택형 셸 환경설정은 `$XDG_CONFIG_HOME/marshmallow-touch.json`(기본 `~/.config/marshmallow-touch.json`)에 저장합니다. 보관할 필요가 없을 때 이 파일과 압축을 푼 폴더를 지울 수 있습니다.

## 호환성

검증 환경은 Plasma 6.8.3·Qt 6.12.1·Wayland입니다. 네이티브 패널, KWin, Quickshell과 앱은 분리된 가상 세션에서 실행했습니다. 실제 태블릿의 손가락·회전 센서·가상 키보드와 다른 Plasma 6 버전의 결과는 별도 확인이 필요합니다. Aurorae v2 또는 선택형 기능의 의존성 유무는 배포판마다 다릅니다. [전체 검증](VERIFICATION.md) · [KDE 테마 규격](https://develop.kde.org/docs/plasma/theme/theme-details/) · [Plasma 패널 스크립팅](https://develop.kde.org/docs/plasma/scripting/api/)
