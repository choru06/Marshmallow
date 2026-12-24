# Marshmallow 노트북 설치 안내

현재 사용 중인 Linux 데스크톱을 유지하면서 별도 Wayland 세션으로 시험할 수 있습니다.
기본 로그인 세션과 그래픽 드라이버, MUX, 덮개를 닫을 때의 전원 정책은 바꾸지 않습니다.
관리자 권한은 시스템 패키지 설치와 선택적인 로그인 메뉴 등록에만 사용합니다.

## 1. 설치 전 준비

배포 파일과 같은 디렉터리에서 체크섬을 확인한 뒤 **Linux 쪽 홈 디렉터리**에 풉니다.
명령의 `<버전>`은 내려받은 파일 이름에 있는 8자리 커밋 번호로 바꾸세요.

```sh
sha256sum -c Marshmallow-Laptop-<버전>.tar.gz.sha256
tar -xzf Marshmallow-Laptop-<버전>.tar.gz
cd Marshmallow-Laptop-<버전>
```

### CachyOS 및 Arch Linux

Python 3, Quickshell의 `qs`, systemd의 `busctl`과 Wayland 그래픽 환경이 필요합니다.
아래는 [CachyOS 패키지 관리 안내](https://wiki.cachyos.org/cachyos_basic/faq/)를 따르는
설치 예시입니다. [Quickshell](https://archlinux.org/packages/extra/x86_64/quickshell/)과
[PySide6](https://archlinux.org/packages/extra/x86_64/pyside6/)는 셸과 계산기 시험에 사용합니다.
[seatd 패키지](https://archlinux.org/packages/extra/x86_64/seatd/files/)에는 libseat가 들어 있습니다.
logind로 접속하는 환경에서 seatd 서비스를 별도로 켤 필요는 없습니다.

```sh
sudo pacman -S --needed python quickshell pyside6 seatd libinput libxkbcommon pixman mesa wayland dbus
```

소리·밝기·재생 키에는 `wpctl`(WirePlumber), `brightnessctl`, `playerctl`을 사용합니다.
설치 시 발견되는 프로그램에만 해당 키를 연결합니다. 기존 오디오 서비스는 그대로 유지하세요.
한글 입력에는 [fcitx5-hangul](https://archlinux.org/packages/extra/x86_64/fcitx5-hangul/)을
설치하고 fcitx5 설정에 한글 입력기를 추가하세요. 이미 다른 입력기를 쓰면 그 설정을 먼저 확인하세요.
[X11 호환 프로그램](https://archlinux.org/packages/extra/x86_64/xwayland-satellite/)과
[화면 공유 포털](https://archlinux.org/packages/extra/x86_64/xdg-desktop-portal-wlr/)은 선택 사항입니다.

```sh
sudo pacman -S --needed brightnessctl playerctl fcitx5 fcitx5-hangul fcitx5-qt fcitx5-gtk
sudo pacman -S --needed swaylock swayidle
sudo pacman -S --needed xwayland-satellite xdg-desktop-portal-wlr xdg-desktop-portal-gtk grim slurp
```

일반 로그인은 기본 잠금에 `swaylock`을 사용하고, `swayidle`이 있으면 절전 전과 복귀 후에
잠금 상태를 확인합니다. 별도의 절전 잠금 서비스가 이미 있다면 로그인 환경에서
`MARSHMALLOW_SLEEP_GUARD=0`으로 중복 감시를 끌 수 있습니다. 자리 비움 자동 잠금은
처음에는 꺼져 있으므로 제어 센터에서 시간을 선택하세요. 터치로 암호를 입력하려면
마시멜로 잠금 화면을 선택한 뒤 잠금이 확인되면 **화면 자판**을 누르세요.
자체 잠금 화면은 Quickshell의 세션 잠금·PAM 지원이 필요합니다.

### 다른 배포판

동봉한 실행 파일은 x86-64 Linux, glibc 2.39 환경에서 빌드했습니다.
다른 CPU, 이전 glibc 또는 라이브러리 호환성 문제가 있는 경우 같은 압축 파일에서 직접 빌드하세요.
Python 3.9 이상, Rust 1.80.1 이상, C 링커, Cargo와 해당 배포판의 개발 패키지 및
Quickshell이 필요합니다. 원본 빌드에는 Cargo 의존성 다운로드가 필요할 수 있습니다.

```sh
python3 -B laptop.py check --build
python3 -B companion-shell/standalone/install_compositor.py check --native --json
python3 -B laptop.py install --build
```

Arch·Fedora·Debian 계열별 패키지 힌트는 배포판과 활성 저장소에 따라 다를 수 있습니다.
빌드 중간 파일은 임시 폴더에서 정리합니다. 메모리나 임시 공간이 작으면
`TMPDIR="$HOME/.cache" CARGO_BUILD_JOBS=3 python3 -B laptop.py install --build`로 빌드하세요.

## 2. 일반 사용자로 점검하고 설치

사전 빌드 사용 시 압축을 푼 폴더에서 아래 순서로 실행합니다.
각 단계가 성공한 뒤 다음으로 넘어가세요. 소스 빌드로 설치했다면 설치를 반복하지 말고
설치된 폴더에서 `smoke`와 `nested`를 실행하면 됩니다.

```sh
python3 -B laptop.py check
python3 -B laptop.py smoke
python3 -B laptop.py install
python3 -B laptop.py nested
```

- `check`는 도구, 실행 파일, 설정, DRM 장치, 현재 좌석과 시작 복구 도우미를 확인합니다.
  디스플레이를 점유하지 않습니다. 좌석이 없는 환경에서는 `check --nested-only`와
  `install --nested-only`로 창 안에서만 시험하세요.
- `smoke`는 일회용 홈과 별도 D-Bus에서 가상 모니터 두 대와 실제 셸·데몬·계산기를 실행합니다.
  이 명령에는 PySide6와 dbus-daemon이 필요합니다.
- `install`은 아래 사용자 전용 폴더에 두 실행 파일, 셸, 앱, 복구 도구를 한 번에 설치합니다.
  작업 관리자를 포함한 내장 앱은 사용자 앱 메뉴에 등록하며 같은 이름의 기존 항목과 기본 앱 지정은 유지합니다.
  설치·업데이트 결과에 등록한 앱, 보존한 항목과 앱별 누락 의존성을 표시합니다. 패키지는 설치하지 않습니다.
  `check`가 알린 앱별 의존성을 설치해야 해당 앱을 실행할 수 있습니다.
  메뉴의 Python은 `-E -s`로 실행하므로 `PYTHONPATH`와 사용자 전용 패키지 경로를 사용하지 않습니다.
  업데이트에 사용한 Python에서 공통 Qt 런타임을 확인할 수 없으면 기존 메뉴 항목을 유지합니다.
  이미 내장 앱이 열리지 않는다면 PySide6가 설치된 가상 환경의 Python으로
  `/path/to/venv/bin/python -E -s -B -c 'from PySide6 import QtQuick, QtQuickControls2'`를 확인한 뒤
  새 배포 폴더에서 `/path/to/venv/bin/python -B laptop.py update`로 설치기가 관리하는 항목을 갱신하세요.
  메뉴 등록을 원하지 않으면 `install --no-apps`를 사용하세요. 이 선택은 설치 기록에 남아 이후 업데이트에도
  적용되며 `update --no-apps`는 설치기가 등록하고 수정되지 않은 항목만 제거합니다. 다시 켜려면 `update --apps`를 사용합니다.
  `~/.config/marshmallow/compositor.toml`과 포털 설정은 없을 때만 만듭니다.
  기존 설정이 있다면 아래 단축키와 다를 수 있습니다.
- `nested`는 기존 데스크톱 안에 창으로 열며 컴포지터의 자동 시작 목록은 실행하지 않습니다.
  호스트가 Super 키를 가로채면 열린 창의 닫기 버튼을 사용하세요.

| 동작 | 기본 키 |
| --- | --- |
| 앱 목록 | Super 단독 또는 Super+A |
| 창 목록, 제어 센터, 알림 | Super+W, Super+C, Super+N |
| 파일 관리자, 잠금 요청 | Super+E, Super+L |
| Overview, 창 전환 | Super+Tab, Alt+Tab |
| 최대화, 전체 화면 | Super+위, Super+F |
| 관리 세션 로그아웃 확인 | Super+Shift+E (Esc로 취소) |
| 셸이 멈췄을 때만 비상 종료 | Super+Ctrl+Alt+Escape (즉시 종료) |

로그아웃 확인은 **취소**에서 시작합니다. Tab으로 **로그아웃**을 선택한 뒤 Enter로 확정하세요.
15초 동안 확정하지 않으면 취소됩니다. 비상 종료는 저장하지 않은 작업을 잃을 수 있습니다.
사용자 설정에 직접 지정한 `quit`도 즉시 종료입니다. [확인 키와 비상 키 구분](COMPOSITOR.ko.md)을 참고하세요.

### 설치한 컴포지터의 성능 측정

설치 후 **Marshmallow 안에서 연 터미널**에서 실행하세요. 현재 Wayland 세션의
컴포지터가 내 계정의 설치본과 일치하는지 확인하고, 시작할 때 누적 프레임 통계를
`stats reset`으로 초기화합니다. 같은 세션에서 다른 성능 측정을 동시에 실행하지 마세요.

```sh
cd "$HOME/.local/share/marshmallow-laptop/marshmallow-standalone/0.1.0"
python3 -B laptop.py benchmark --duration 15 > "$HOME/marshmallow-idle.json"
python3 -B laptop.py benchmark --duration 15 > "$HOME/marshmallow-active.json"
```

첫 측정에서는 화면을 그대로 두고 두 번째 측정 중에는 앱 목록을 열고 닫거나
창을 이동해 보세요. 측정 시간은 1~300초입니다. 버전 간에는 전원 상태, 배율,
주사율과 동작을 맞추고 창 모드와 직접 로그인한 세션은 따로 비교하세요.

- `totalCpuPercent`는 코어 하나를 100%로 계산합니다. `totalPssEndKiB`는 공유 메모리를
  사용 비율로 나눈 종료 시점 메모리입니다. 둘 다 컴포지터 프로세스만 측정합니다.
- `compositorFrames.outputs`에는 화면별 프레임 통계가 들어갑니다. 정지 화면처럼
  프레임 간격 표본이 30개 미만이면 백분위 값은 `null`일 수 있습니다.

## 3. Flow Z13 등 하이브리드 그래픽 노트북

처음에는 내장 화면만 연결하세요. 실제 배선은 GPU 모드와 포트에 따라 달라집니다.
자동 선택은 현재 좌석에서 렌더 노드와 연결된 내장 패널을 갖춘 GPU를 먼저 찾고,
그다음 연결된 외부 출력과 부팅 GPU를 고려합니다. 카드 번호는 고정하지 않습니다.
한 세션에서 여러 GPU의 출력을 합치는 기능은 아직 없습니다. `check`에서 내장 패널과
외부 모니터가 각기 다른 카드에 표시되면 해당 외부 화면은 사용할 수 없을 수 있습니다.

작업을 저장하고 기존 그래픽 세션에서 로그아웃합니다. 로컬 TTY에 직접 로그인한 뒤
아래 명령을 실행하세요. 원격 접속이나 데스크톱 터미널에서는 `native`를 실행하지 않습니다.

```sh
cd "$HOME/.local/share/marshmallow-laptop/marshmallow-standalone/0.1.0"
python3 -B laptop.py check
python3 -B laptop.py native
```

1. 내장 화면에서 한글 조합·터치·펜·터치패드와 밝기·볼륨 키를 확인합니다.
2. 잠금과 비밀번호 해제를 먼저 시험합니다. 절전 복귀 시 자동 잠금은 보장되지 않습니다.
   확인 전 자리를 비울 때는 기존에 검증한 세션을 쓰세요.
3. 작업을 저장한 상태에서 절전 복귀, 외부 화면 분리와 재연결, 덮개 전환을 확인합니다.
4. 브라우저 화면 공유, 자주 쓰는 X11 앱과 3D 앱을 확인합니다.

화면이 뜨지 않으면 다른 TTY로 전환해 사용자 세션 로그를 확인하세요.
안전 모드는 설정·자동 시작·XWayland를 건너뛰고 화면 한 대와 소프트웨어 커서를 사용합니다.
GPU 드라이버나 좌석 오류는 안전 모드로도 남을 수 있습니다.
업데이트한 뒤부터 시작하지 못한다면 아래 [업데이트 전 설치본으로 되돌리기](#업데이트-전-설치본으로-되돌리기)를 따르세요.

```sh
cd "$HOME/.local/share/marshmallow-laptop/marshmallow-standalone/0.1.0"
sh companion-shell/standalone/marshmallow-session.sh --recovery-status
tail -80 "${XDG_STATE_HOME:-$HOME/.local/state}/marshmallow/compositor.log"
python3 -B laptop.py safe
```

문제를 알릴 때는 공유용 진단 보고서를 만드세요. 그래픽 세션 없이 TTY에서도 실행할 수 있습니다.

```sh
python3 -B laptop.py report --output marshmallow-report.md
# 또는: sh companion-shell/standalone/marshmallow-session.sh --report --output marshmallow-report.md
```

보고서는 맨 위에 **사용 불가 이유와 복구 방법**을 요약하고, 버전·운영체제·커널·GPU 드라이버,
세션 종류(값 대신 설정 여부), `--native --check` 결과, 시작 복구 기록, 세션 진단, 설치 복구 상태,
컴포지터 로그 끝부분을 한국어 제목과 JSON 블록으로 담습니다. 홈 폴더와 다른 사용자 경로, 사용자·호스트
이름, 창·앱 제목, Wi-Fi·네트워크 이름, MAC·IP 주소, 이메일, 토큰·비밀번호·쿠키 같은 비밀값은
가리고 몇 건을 가렸는지 맨 위에 적습니다. 메모·파일 내용, 창 목록, 클립보드는 수집하지 않습니다.
읽기 전용이며 아무것도 업로드하지 않습니다. `--output` 파일은 본인만 읽을 수 있게(0600) 새로 만들고
기존 파일은 덮어쓰지 않습니다. 로그 문장에 그대로 섞인 이름은 놓칠 수 있으니 공유 전에 직접 읽어 보세요.

## 4. 선택적인 로그인 메뉴

TTY 확인 후에만 사용하세요. 로그인 화면의 세션 선택에 **Marshmallow (Laptop Beta)** 항목을
추가하려면 시스템 파일 두 개가 필요합니다. 이 항목은 다른 사용자에게도 표시되며 각 사용자에게
자체 설치본이 필요합니다. 기본 로그인 세션은 바꾸지 않으므로 기존 데스크톱은 로그인 화면에서
계속 고를 수 있습니다. 먼저 일반 사용자로 상태를 확인합니다. 아무것도 쓰지 않습니다.

```sh
python3 -B laptop.py session-entry
python3 -B laptop.py session-entry --json
```

- 두 시스템 파일(`/usr/local/bin/marshmallow-laptop-session`,
  `/usr/share/wayland-sessions/marshmallow-laptop.desktop`)이 **없음**, 배포본과 **같음**,
  **권한만 다름**, **다름**(직접 고쳤거나 이전 버전, 심볼릭 링크 포함) 중 어디에 해당하는지 표시합니다.
- 로그인 항목의 `Exec`가 가리키는 실행 파일이 실제로 있고 실행 가능한지, 이 계정에 설치본이 있는지 확인합니다.
  새 계정은 먼저 `laptop.py install`로 자기 설치본을 만들어야 이 항목으로 로그인할 수 있습니다.
- `/usr/share/wayland-sessions`와 `/usr/share/xsessions`의 다른 세션 목록을 보여 줍니다.
  기존 데스크톱으로 돌아갈 때 로그인 화면에서 고를 항목입니다. 하나도 없으면 경고합니다.
- systemd의 `display-manager.service` 링크(없으면 `/etc/X11/default-display-manager`)로
  GDM·SDDM·LightDM·greetd 등을 감지합니다. greetd는 greeter 설정에 따라 세션 목록이 달라
  확인 필요로 표시하고, XDM·LXDM처럼 Wayland 세션 파일을 읽지 않는 관리자는 메뉴에 나타나지 않을 수 있다고 알립니다.
- `check`와 같은 실행 도구 점검으로 첫 로그인 전 빠진 필수·선택 패키지와 배포판별 설치 명령을 함께 요약합니다.

등록이나 갱신에 필요한 정확한 명령은 `--plan`으로 출력만 하고, `--apply`로 실행합니다.
`--apply`는 직접 파일을 쓰지 않고 `pkexec` 관리자 인증에 정해진 두 파일의 설치(`install -D -m ... -T`)나
제거(`rm -f`)만 파일마다 한 번씩 맡깁니다. 끝나면 두 파일을 다시 읽어 배포본과 바이트 단위로 같은지 확인합니다.
`pkexec`이 없으면 `sudo` 명령만 보여 주고 아무것도 바꾸지 않은 채 실패합니다.

```sh
python3 -B laptop.py session-entry --plan
python3 -B laptop.py session-entry --apply
python3 -B laptop.py session-entry --remove --plan
python3 -B laptop.py session-entry --remove --apply
```

- 같은 경로에 배포본과 내용이 다른 파일이 있으면 설치·제거 모두 건너뛰고 아무것도 바꾸지 않습니다.
  내용을 확인한 뒤에만 `--replace`를 함께 사용하세요. 디렉터리 같은 일반 파일이 아닌 대상은 `--replace`로도 바꾸지 않습니다.
- 내용이 같고 권한만 다르면 `--replace` 없이 권한을 바로잡습니다.
- 인증을 취소하면 그 뒤 단계는 실행하지 않고 이미 바뀐 파일을 알려 줍니다.

수동으로 등록할 때는 배포 폴더에서 아래 명령을 사용하세요. 같은 이름의 기존 파일이 있으면 덮어쓰지 마세요.

```sh
sudo install -Dm755 companion-shell/standalone/marshmallow-laptop-session /usr/local/bin/marshmallow-laptop-session
sudo install -Dm644 companion-shell/standalone/marshmallow-laptop.desktop /usr/share/wayland-sessions/marshmallow-laptop.desktop
```

## 5. 업데이트와 제거

마시멜로 셸과 앱을 닫고 기존 데스크톱에서 실행합니다. 업데이트는 새 배포 폴더에서
`python3 -B laptop.py update` 또는 `python3 -B laptop.py update --build`를 사용합니다.
중단된 설치는 `python3 -B laptop.py recover`로 복구할 수 있습니다.

`update`는 점검을 마친 뒤 설치본을 바꾸기 직전에 지금 설치본을 복원 지점
(`~/.local/share/marshmallow-laptop/marshmallow-standalone/.0.1.0.rollback-checkpoint`)에 보관합니다.
복원 지점은 하나뿐이며 매번 업데이트 직전 설치본으로 바뀝니다. 새 복사본을 검증한 뒤에만
기존 복원 지점과 한 번에 맞바꾸므로 도중에 멈춰도 검증된 복원 지점 하나는 남습니다.
설치본 크기만큼 디스크 공간이 더 필요합니다.

- 설치본이 설치 기록과 다르거나 기존 복원 지점을 검증할 수 없으면 아무것도 바꾸지 않고 멈춥니다.
  `status`로 바뀐 파일을 확인하세요. 복원 지점 없이 진행하려면 `update --no-checkpoint`를 사용합니다.
- 복원 지점이 지금 설치본과 같으면 그대로 둡니다. 처음 설치할 때는 만들지 않습니다.
- `~/.config/marshmallow-touch.json`이 있으면 기존 [설정 스냅샷](STANDALONE.ko.md#수동-설정-스냅샷-및-선택적-복원-os-08-3단계) 도구로 셸 설정도
  함께 보관합니다. Quickshell이 실행 중이거나 스냅샷이 32개로 찼으면 안내만 남기고 업데이트는 계속합니다.
  `compositor.toml`은 업데이트가 바꾸지 않으며 안전 모드는 이 파일을 쓰지 않습니다.

### 업데이트 전 설치본으로 되돌리기

업데이트 뒤 세션이 시작되지 않으면 그래픽 세션을 열지 말고 다른 TTY(예: Ctrl+Alt+F3)에 로그인합니다.
먼저 미리보기로 바뀔 파일과 확인 토큰을 보고, 그 토큰으로 적용합니다. 미리보기는 아무것도 쓰지 않습니다.

```sh
cd "$HOME/.local/share/marshmallow-laptop/marshmallow-standalone/0.1.0"
python3 -B laptop.py rollback --details
python3 -B laptop.py rollback --rollback-token 미리보기의_토큰 --apply
```

- 설치된 번들은 자기 자신을 교체할 수 없습니다. 설치 폴더에서 실행하면 복원 지점에 보관된
  이전 버전의 복구 도구로 실행합니다. 이전 도구가 새 설치 기록을 읽지 못하면 아무것도 바꾸지 않으니
  받은 배포 폴더에서 같은 명령을 실행하세요.
- 마시멜로 셸과 내장 앱이 실행 중이면 멈춥니다. 설치본만 되돌리고 복원 지점은 남깁니다.
  앱 메뉴 등록, `compositor.toml`, 셸 설정은 바꾸지 않습니다.
- 셸 설정은 `settings_snapshots.py list`로 업데이트 전 스냅샷을 찾은 뒤 `preview`와
  `restore ... --apply`로 모양·접근성·그래픽 묶음을 되돌립니다.
- 안전 모드 대기 기록은 `sh companion-shell/standalone/marshmallow-session.sh --reset-recovery`로 지웁니다.
- 되돌린 버전은 설치 경로에서 지워집니다. 다시 업데이트하려면 받은 배포 폴더를 보관하세요.

로그인 메뉴를 등록했다면 `python3 -B laptop.py session-entry --remove --apply`로 먼저 제거하세요.
배포본과 같은 파일만 지우며 내용이 다르면 멈춥니다.
아래 사용자 설치 제거 명령은 시스템 파일, 사용자가 편집한 파일과 개인 설정을 보존합니다.

```sh
python3 -B laptop.py status
python3 -B laptop.py remove
```

## 6. 개인 파일 예약 백업 (선택)

외장 디스크 등에 문서·사진 폴더를 매일 또는 매주 스냅샷으로 보관하려면 배포 폴더에서
일반 사용자로 아래처럼 설정합니다. 디스크가 분리되어 있으면 백업하지 않고 "대상 연결 누락"으로
기록하며, 복원은 항상 다른 폴더로만 하고 원본과의 차이를 JSON으로 보여 줍니다.
`install-timer`는 유닛 파일만 쓰므로 출력에 나온 systemctl 명령은 직접 실행하세요.
자세한 동작과 제한은 [독립 세션 문서](STANDALONE.ko.md#개인-파일-예약-백업과-다른-위치-복원-60번)를 참고하세요.

```sh
python3 -B companion-shell/standalone/file_backup.py configure --source "$HOME/Documents" \
    --target "/run/media/$USER/BACKUP" --schedule weekly --keep 8
python3 -B companion-shell/standalone/file_backup.py run
python3 -B companion-shell/standalone/file_backup.py status
python3 -B companion-shell/standalone/file_backup.py install-timer
```
