# 터치 셸 사용자 설치

현재 계정의 데이터 폴더에 터치 셸을 설치합니다. 개발 기준은 아래 [독립 셸 설치](#독립-셸-설치-실험)이며, Plasma Wayland 세션용 기본 설치는 아직 동작하지만 곧 제거할 예정입니다. 설치가 끝나면 압축을 푼 배포 폴더를 옮겨도 됩니다. 기본 검사와 셸 실행에는 Quickshell의 `qs`, Python 3.9 이상, `busctl`이 필요합니다.

## 독립 셸 설치 (실험)

Plasma 로그인과 별도로 사용하려면 독립 모드의 사용자 설치를 선택합니다. 기존 터치 셸의
설치 기록·파일은 그대로 둡니다. 실행 가능한 Rust 데몬을 빌드하거나, 배포본에
`companion-shell/bin/marshmallow-daemon`이 포함되어 있어야 합니다.

```sh
cargo build --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
python3 touch_session.py install --standalone
python3 touch_session.py install --standalone --apply
```

독립 번들은 `$XDG_DATA_HOME/marshmallow-standalone/0.1.0/`에 설치되며
기존 `marshmallow-touch`와 별도의 설치·복구 기록을 사용합니다.
KWin Meta 키, KDE 자동 시작, 공유 GTK 테마 및 글꼴을 수정하지 않습니다.
독립 모드에서는 `--autostart`, `--desktop-font`, `--gtk3`를 함께 지정할 수 없습니다.
번들 내부에 이미 들어 있는 공용 QML/테마/날씨 자산과 기존 호환 코드는 그대로 유지합니다.

실행 중인 지원 Wayland compositor에서 다음 명령으로 독립 셸을 실행합니다.

```sh
bundle="${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-standalone/0.1.0"
MARSHMALLOW_DAEMON="$bundle/companion-shell/bin/marshmallow-daemon" \
    sh "$bundle/companion-shell/standalone/start.sh" --run
```

새 배포본에서 아래와 같이 설치 상태, 갱신 및 제거를 관리합니다. 독립 번들 안의
제거 도구는 동일한 XDG 데이터 경로에서 실행하면 독립 모드를 자동 선택합니다.
데몬이 없는 배포본으로는 설치하거나 갱신할 수 없습니다.

```sh
python3 touch_session.py status --standalone
python3 touch_session.py update --standalone --details
python3 touch_session.py update --standalone --apply
python3 touch_session.py remove --standalone
python3 touch_session.py remove --standalone --apply
python3 touch_session.py recover --standalone --apply
```

업데이트 전 독립 셸을 직접 종료하고, 완료 후 해당 compositor 안에서 다시 실행합니다.
다른 세션 환경에서 잘못 재시작하지 않도록 독립 모드는 `--restart`를 지원하지 않습니다.
설치 경로와 기록만 분리하며 앱의 사용자 데이터나 설정이 자동으로 격리되지는 않습니다.
로그인 프로필 생성과 compositor별 제약은 [독립 세션 프로필](SESSION-PROFILES.ko.md)과
[독립 셸 문서](STANDALONE.ko.md)를 참고하세요. 로그인 매니저 등록·시스템 패키지 설치는 자동 수행하지 않습니다.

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

`--doctor`는 필수 명령·현재 Wayland/KDE 세션·선택 기능을 모두 점검하고, 빠진 항목별 조치를 표시합니다. `qs`나 `busctl`이 없어도 Python 3만 있으면 사용할 수 있습니다. 보고서에는 개인 경로나 환경변수 값을 담지 않습니다. 설치된 셸 폴더에서 `python3 -B doctor.py --json`으로 같은 결과를 JSON으로 볼 수도 있습니다.

## 저장 위치

- 셸과 실행에 쓰이는 앱 스타일, 글꼴, 라이선스, 제거 도구를 `$XDG_DATA_HOME/marshmallow-touch/0.1.0/`에 모읍니다. 기본 데이터 폴더는 `~/.local/share`입니다.
- 로그인 항목은 `$XDG_CONFIG_HOME/autostart/org.marshmallow.touch.desktop`입니다. 기본 설정 폴더는 `~/.config`입니다.
- 데스크톱에 등록할 글꼴은 `$XDG_DATA_HOME/fonts/MarshmallowRounded/`, GTK 3 테마는 `$XDG_DATA_HOME/themes/Marshmallow-*/`에 설치합니다.
- 셸이 사용 중 저장한 취향은 `$XDG_CONFIG_HOME/marshmallow-touch.json`에 있습니다. 이 데이터와 기존 Plasma·GTK·브라우저 설정은 설치 대상에서 제외합니다.
- 앱 실험실의 적용 아이콘·앱별 프로필은 `$XDG_DATA_HOME/marshmallow/app-lab/`, 미리보기·생성 스타일은 `$XDG_CACHE_HOME/marshmallow/app-lab/`에 있습니다. 개인 데이터이므로 셸 제거 시 보존합니다. 앱별 원복은 실험실 화면에서 할 수 있습니다.

## 제거와 베타 업데이트

같은 `0.1.0` 베타의 새 배포본으로 갱신할 때는 실행 중인 셸을 종료한 뒤 **새 배포 폴더**에서 다음 명령을 실행합니다. 기존 자동 시작·사용자 글꼴·GTK 3 옵션과 개인 설정을 유지하며, 소스 내용이나 권한이 바뀐 설치 항목만 교체합니다.

```sh
python3 touch_session.py status
python3 touch_session.py update --details
python3 touch_session.py update --apply
```

`status`는 설치 여부·항목·파일 검증·업데이트 필요 여부를 읽기 전용으로 보여줍니다. `update`만 실행하면 교체 범위만 표시하고, `--apply`를 붙여야 갱신합니다. 두 명령의 `--details`는 추가·수정·제거·권한 변경 경로를 표시합니다. 같은 배포본으로 다시 실행하면 파일을 다시 쓰지 않습니다. 업데이트에서 설치 옵션을 추가하거나 해제하지 않습니다. 옵션 추가는 갱신 후 `install`에 원하는 옵션을 붙여 실행하세요. [상세 사용법과 복구](UPDATES.ko.md)

설치 파일 자체만 확인하려면 설치된 도구를 사용할 수 있습니다. 원래 배포 폴더가 없어도 GTK 테마를 포함한 모든 설치 항목을 기록과 비교합니다.

```sh
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/touch_session.py" status
```

설치된 도구의 `status`는 새 배포본과 비교하지 않았다는 안내를 표시합니다. 새 배포본과 비교하거나 업데이트할 때는 새 배포 폴더의 도구를 사용하세요. 설치된 번들을 원본으로 하는 `update`는 적용 전에 중단합니다.

현재 실행 중인 셸은 종료한 뒤 설치된 제거 도구를 실행합니다. 첫 명령은 미리보기이고 두 번째 명령이 설치 기록에 있는 항목을 제거합니다.

```sh
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/touch_session.py" remove
python3 "${XDG_DATA_HOME:-$HOME/.local/share}/marshmallow-touch/0.1.0/touch_session.py" remove --apply
```

같은 이름의 기존 파일이 있으면 해당 경로를 표시하고 중단합니다. 이미 설치한 파일에 수정이나 추가가 생긴 경우에도 보존합니다. 시스템 설정에서 자동 시작 항목을 끄거나 지운 경우처럼 선택 항목(자동 시작·사용자 글꼴·GTK 3 테마)만 바뀌었다면 `status`가 그 항목을 표시하고, `update`·`remove`는 그 파일을 건드리지 않은 채 설치 기록에서 빼고 나머지를 계속 처리합니다. 지운 선택 항목은 `install --autostart --apply`처럼 해당 옵션으로 다시 설치합니다. 설치 기록과 다른 경로는 추가·수정·제거·권한으로 구분해 최대 8개와 남은 개수를 표시합니다. 개인 수정본을 별도로 보관한 뒤 설치 파일을 원래 상태로 복원하세요.

### 중단된 작업 복구

제거 중단으로 설치된 도구까지 이동되면 위 제거 명령의 파일을 찾을 수 없을 수 있습니다. 이때는 같은 버전의 배포본을 새로 받아 압축을 푼 폴더에서 복구합니다.

```sh
python3 touch_session.py recover
python3 touch_session.py recover --apply
```

`recover`는 읽기 전용 미리보기입니다. `recover --apply`는 적용 전 중단된 작업을 이전 설치 상태로 되돌리거나, 이미 적용이 완료된 작업의 남은 임시 파일을 정리합니다. 복구 뒤 새 설치·업데이트·제거를 실행하지 않습니다. 상태를 확인한 뒤 원하는 작업을 별도로 실행하세요.

설치할 때 `--data-home`·`--config-home`을 지정했다면 같은 값을 붙여 실행합니다. 설정 경로가 다르면 기록된 `--config-home` 값을 안내합니다. 복구 중 사용자 파일과 충돌하면 해당 파일과 복구 기록을 보존하므로, 출력한 경로의 사용자 파일을 먼저 별도로 보관하세요. [복구 상태별 설명](UPDATES.ko.md#중단된-작업만-복구하기)

## 독립 번들의 Plasma 전용 모듈 제외

`python3 touch_session.py install --standalone --apply` 및 독립 번들 업데이트에서는 Plasma 알림 센터 어댑터와 `native-notifications`, KDE TaskManager/KWin 창 상태 어댑터, Plasma 배경화면용 날씨 복제본을 제외합니다. 일반 Plasma 설치의 구성은 변경하지 않습니다. 독립 모드의 공용 실행기 및 doctor는 해당 파일을 요구하지 않으며, 공통 `WindowStateLogic.js`, 네이티브 알림 센터, KWin 창 페어링과 `companion-shell/weather/`의 공통 날씨 원본은 계속 포함합니다. 독립 설치 원본에 `data/plasma/`가 없어도 설치·갱신할 수 있습니다. 제외된 소스만 변경된 경우 독립 번들의 업데이트 대상이 되지 않습니다. 기존 독립 번들은 새 배포본에서 `update --standalone --apply`로 전환하며 설치 기록에 따라 일반 트랜잭션으로 교체됩니다. 기존 설치 파일의 사용자 수정본을 덮어쓰지 않습니다. 독립 KWin 지원은 유지되며, 이 변경은 Qt/Quickshell·공통 자원이나 Rust KWin 어댑터 전체를 제거하지 않습니다.
