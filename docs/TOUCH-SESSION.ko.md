# 터치 셸 사용자 설치

Plasma Wayland 세션에서 사용할 터치 셸을 현재 계정의 데이터 폴더에 설치합니다. 설치가 끝나면 압축을 푼 배포 폴더를 옮겨도 됩니다. 기본 검사와 셸 실행에는 Quickshell의 `qs`, Python 3, `busctl`이 필요합니다.

## 설치하고 실행하기

배포 폴더에서 첫 번째 줄로 설치 범위를 살펴보고, 두 번째 줄로 적용합니다.

```sh
python3 touch_session.py install --autostart --desktop-font --gtk3
python3 touch_session.py install --autostart --desktop-font --gtk3 --apply
```

셸만 설치하려면 옵션 세 개를 생략합니다. 나중에 같은 배포 폴더에서 원하는 옵션을 붙여 다시 실행하면 해당 항목을 추가합니다. 이전에 설치한 옵션은 유지합니다.

| 선택 옵션 | 설치되는 항목 |
| --- | --- |
| `--autostart` | KDE 로그인 시 설치된 셸의 `start.sh --run`을 실행하는 사용자 자동 시작 항목 |
| `--desktop-font` | 나눔스퀘어라운드 보통·굵게와 라이선스. 사용자 글꼴 목록에 표시하는 데 사용할 수 있습니다. |
| `--gtk3` | 딸기우유·크림·라벤더·민트의 GTK 3 테마. 선택할 테마 이름은 `Marshmallow-Strawberry`, `Marshmallow-Cream`, `Marshmallow-Lavender`, `Marshmallow-Mint`입니다. |

설치 도구는 복사한 위치와 실행 명령을 표시합니다. 현재 세션에서 바로 열려면 다음 명령을 실행합니다.

```sh
"${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/companion-shell/start.sh" --run
```

기본 파일 점검에는 같은 명령에 `--run` 대신 `--check`를 사용합니다. KDE 셸이나 로그인 세션을 재시작할 필요가 없습니다. 시스템 글꼴, GTK 3 색상 테마, Plasma 전역 테마는 각각 사용자 설정에서 선택합니다.

이 설치에는 앱 아이콘 생성기·앱 실험실·날씨 위젯과 공용 날씨 장면 코드가 포함됩니다. Qt Widgets·GTK 3의 앱별 생성 스타일에는 `--gtk3` 전역 테마 설치 옵션이 필요하지 않습니다. 실제 Plasma 바탕화면·잠금화면 목록에 **마시멜로 날씨·움직이는 배경**을 등록하려면 배포 폴더에서 `python3 manage.py install --apply`도 실행한 뒤 해당 배경 유형을 선택합니다. [날씨 배경 설치와 선택](WEATHER.ko.md)

## 저장 위치

- 셸과 실행에 쓰이는 앱 스타일, 글꼴, 라이선스, 제거 도구를 `$XDG_DATA_HOME/marshmallow-touch/0.1.0/`에 모읍니다. 기본 데이터 폴더는 `~/.local/share`입니다.
- 로그인 항목은 `$XDG_CONFIG_HOME/autostart/org.marshmallow.touch.desktop`입니다. 기본 설정 폴더는 `~/.config`입니다.
- 데스크톱에 등록할 글꼴은 `$XDG_DATA_HOME/fonts/MarshmallowRounded/`, GTK 3 테마는 `$XDG_DATA_HOME/themes/Marshmallow-*/`에 설치합니다.
- 셸이 사용 중 저장한 취향은 `$XDG_CONFIG_HOME/marshmallow-touch.json`에 있습니다. 이 데이터와 기존 Plasma·GTK·브라우저 설정은 설치 대상에서 제외합니다.
- 앱 실험실의 적용 아이콘·앱별 프로필은 `$XDG_DATA_HOME/marshmallow/app-lab/`, 미리보기·생성 스타일은 `$XDG_CACHE_HOME/marshmallow/app-lab/`에 있습니다. 개인 데이터이므로 셸 제거 시 보존합니다. 앱별 원복은 실험실 화면에서 할 수 있습니다.

## 제거와 베타 업데이트

현재 실행 중인 셸은 종료한 뒤 설치된 제거 도구를 실행합니다. 첫 명령은 미리보기이고 두 번째 명령이 설치 기록에 있는 항목을 제거합니다.

```sh
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/touch_session.py" remove
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/touch_session.py" remove --apply
```

베타 배포본이 갱신되면 기존 버전을 먼저 제거하고, 새 배포 폴더에서 원하는 옵션을 골라 다시 설치합니다. 셸의 취향 설정은 다음 설치에서도 사용할 수 있습니다. 기존 설치가 선택한 글꼴·GTK 테마를 계속 사용할 예정이라면 새 버전도 같은 옵션을 붙여 설치합니다.

같은 이름의 기존 파일이 있으면 해당 경로를 표시하고 중단합니다. 이미 설치한 파일에 수정이나 추가가 생긴 경우에도 보존합니다. 이동하기 전에는 소유 파일과 데이터가 일치하는지 검사합니다. 변경 도중 중단되었으면 같은 데이터·설정 경로에서 `--apply`로 다시 실행하여 설치 기록을 복구할 수 있습니다. 개별 파일을 옮긴 상태에서 복구가 중단되면 출력한 경로의 사용자 파일을 먼저 보관합니다.
