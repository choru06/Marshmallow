# 독립 로그인 세션 실험 프로필

이 도구는 컴포지터별로 별도의 실험 디렉터리를 생성한다. 기존 사용자 설정, Plasma 세션,
display manager, systemd 서비스를 수정하지 않는다. 새 프로필의 XDG_CONFIG_HOME은
프로필 안의 config 디렉터리다. 앱의 설정도 해당 디렉터리를 사용하므로 기존 설정과
다르게 보일 수 있다. 홈 디렉터리/데이터를 완전히 격리하는 샌드박스는 아니다.

Rust 데몬을 빌드하거나 설치한 뒤, 저장소 또는 설치본 루트에서 (실제 절대 경로로 변경):

    python3 -B companion-shell/standalone/session_profile.py marshmallow --output "$HOME/mm-test-marshmallow"
    python3 -B companion-shell/standalone/session_profile.py kwin --output "$HOME/mm-test-kwin"
    python3 -B companion-shell/standalone/session_profile.py wayfire --output "$HOME/mm-test-wayfire"
    python3 -B companion-shell/standalone/session_profile.py labwc --output "$HOME/mm-test-labwc"
    python3 -B companion-shell/standalone/session_profile.py hyprland --output "$HOME/mm-test-hyprland"
    python3 -B companion-shell/standalone/session_profile.py niri --output "$HOME/mm-test-niri"

출력 경로와 저장소 경로는 공백/특수 문자가 없는 canonical ASCII 절대 경로를 사용한다.
기존 디렉터리는 덮어쓰지 않는다. Hyprland 0.54 이전에는 --hyprland-format conf를 지정한다.
Wayfire 플러그인 이름과 버전, Labwc --session 옵션, Niri CLI, KWin 제한 프로토콜은
설치된 버전에서 확인해야 한다. 생성 테스트는 실행/파싱 성공을 보증하지 않는다.

## 독립 세션 D-Bus 실험

기본 정책인 `--session-bus inherit`은 기존 로그인 bus 주소를 재사용하며, 주소가 없으면
dbus-run-session을 시작한다. 기존 호환성을 유지하기 위한 경로이며 세션 격리를 보장하지 않는다.

Plasma 등 기존 데스크톱의 세션 bus와 이름 소유권을 분리해 시험하려면 새 프로필을 생성한다.

    python3 -B companion-shell/standalone/session_profile.py niri --session-bus private --output "$HOME/mm-test-niri-private"

모든 컴포지터에서 `private` 정책을 선택할 수 있다. 상속된 세션 버스 주소와
`DBUS_STARTER_ADDRESS`, `DBUS_STARTER_BUS_TYPE` 등을 제거한 뒤
`dbus-run-session`으로 새 버스에서 supervisor를 실행한다. dbus-run-session이 없으면
기존 bus로 자동 복귀하지 않고 시작 전 거절한다. 새 bus는 이 실행 수명에 연결된다.
Niri private 모드는 `--session`을 넘기지 않아 Niri의 사용자 systemd 환경 전역 import를
피한다. 기본 inherit 모드의 Niri는 기존 `--session` 실행을 유지한다.
선택 정책은 profile.json의 sessionBus에 기록된다.

`marshmallow` 프로필에서 로그인 스크립트가 새 버스를 만든 경우에만
(`private` 또는 기존 주소가 없는 `inherit`) 셸 시작 전에 해당 버스의 앱 실행 환경에
컴포지터가 정한 `WAYLAND_DISPLAY`를 전달한다. 버스가 컴포지터보다 먼저 시작돼
D-Bus로 실행한 앱이 어느 Wayland 소켓에 연결할지 모를 수 있기 때문이다.
앱 메뉴에서 직접 여는 앱에도 필요하므로 `--startup-apps`를 지정하지 않아도 전달한다.
이 단계는 자동 시작을 켜거나 상속한 버스·사용자 systemd 환경을 바꾸지 않는다.

참고: https://dbus.freedesktop.org/doc/dbus-run-session.1.html
https://github.com/niri-wm/niri/wiki/Getting-Started

private bus는 전체 데스크톱 샌드박스가 아니다. XDG_RUNTIME_DIR, 홈, system bus, 사용자
systemd 및 PipeWire 등은 공유될 수 있다. compositor/앱의 전역 설정 변경까지 차단하지 않으며,
Niri의 세션 통합 기능과 포털/화면 공유, Fcitx5, systemd activation 서비스는 별도 검증이 필요하다.
기존 프로필을 자동 수정하지 않으므로 새 디렉터리를 만들어 시험한다.

로그인 시 Rust 데몬은 명시적인 MARSHMALLOW_DAEMON, 설치본 companion-shell/bin,
소스 빌드 경로, PATH 순으로 선택한다. 명시 경로가 유효하지 않으면 다른 데몬으로
자동 복귀하지 않는다. 절대 실행 파일 경로로 해석되어야 한다.

## 실행/복구

1. 생성된 profile.json, login.sh, shell.sh, compositor 설정을 읽고 검토한다.
2. 사용 중인 GUI를 저장하고 로그아웃한다. 새 TTY에서 일반 사용자로 login.sh를 실행한다.
   기존 GUI 내부나 root에서는 거절한다. 테스트 장비에서만 진행한다.
3. 로그인 화면 항목은 생성된 marshmallow-*.desktop을 관리자가 검토한 뒤
   배포판의 Wayland sessions 디렉터리에 등록할 수 있다. 자동 설치는 하지 않는다.
   사용자 전용 경로가 로그인 매니저에서 접근 가능한지 확인한다.
4. 복구용 TTY를 확보한다. KWin 및 최신 Labwc는 session child 종료 시 compositor도
   종료한다. 다른 후보는 기본 compositor 종료 동작을 검토한 뒤 사용한다.
   이 단계에서 Marshmallow 자체 로그아웃은 아직 없다.
5. 기존 로그인 세션으로 돌아가려면 등록한 실험 항목만 제거한다. 프로필에는 앱 설정이
   있을 수 있으므로 삭제 전 확인한다.

KWin은 별도 restricted Wayland 권한 등록이 필요할 수 있다. Wayfire는 wf-shell
자동 실행을 끄며 ipc, ipc-rules, grid, wm-actions 등의 플러그인을 요청한다.
Niri와 Hyprland는 별도 config로 시작한다. Labwc는 독립 config-dir을 사용한다.
KWin/Wayfire/Labwc/Hyprland/Niri의 실제 세션 로그인, 포털 및 한글 IME는 미검증이다.

Wayfire 프로필은 기본 제공 플러그인 input-method-v1(text-input-v3 포함, fcitx5 한글 조합용), xdg-activation(앱 사이 포커스 넘기기),
shortcuts-inhibit(원격·가상 머신 창의 단축키 전달)도 켠다. 중첩 Wayfire 0.11에서 해당 프로토콜이 광고되는 것만 확인했으며,
실제 한글 조합은 실제 세션에서 확인해야 한다. 이미 만든 프로필은 자동으로 바뀌지 않는다.

## 제스처 및 키 대안

Wayfire, Labwc, Hyprland, Niri 프로필에는 Super+Shift+A/W/C/D로 앱/창/제어/독을
표시하는 명령을 넣었다. 이는 실험 제스처 IPC를 호출하므로 셸의 제스처 설정을 따른다.
새로 생성한 Wayfire, Labwc, Hyprland(Lua/기존 conf), Niri 프로필에서는
**Super+E**로 기본 파일 관리자의 홈 폴더를 열고 **Super+V**로 클립보드 기록을 열 수 있다.
기록이 꺼져 있으면 기록 시작 버튼, 켜져 있으면 검색창에 초점을 준다. 단축키가 기록을 시작하거나
붙여넣지는 않는다. 쓰는 법에는 새 바인딩을 생성한 프로필에서만 두 단축키를 표시한다.
기존 프로필은 변경하지 않으므로 새 디렉터리에 생성해 적용하거나 기존 설정을 직접 검토한다.
KWin은 기존 compositor 단축키/edge 설정을 별도로 검토한다. Wayfire의 주석 처리된
swipe 예시와 Hyprland trackpad 예시는 충돌이 없는 경우만 활성화한다.
Niri/Labwc/KWin에서 전역 임의 touchscreen binding을 지원한다고 가정하지 않는다.
compositor의 잠금 정책을 유지하고 input 그룹, evdev, 권한 상승을 사용하지 않는다.

## 사용자 지정 키보드 단축키

새 독립 프로필 생성 시 `--shortcut ACTION=CHORD`를 반복 지정할 수 있습니다.

    python3 -B companion-shell/standalone/session_profile.py niri --output "$HOME/mm-custom" --shortcut apps=Super+Ctrl+K --shortcut controls=Super+Ctrl+J

대상: apps, windows, controls, dock, notifications, island, lock, files, clipboard.
기존 9개 Super+문자 조합을 서로 교환하거나 Super+Ctrl+A–Z를 지정할 수 있습니다.
중복 조합·알 수 없는 동작·허용하지 않는 문자 및 조합은 디렉터리를 만들기 전에 거절합니다.
Super 단독, 창 전환, 화면 캡처 및 제스처 바인딩은 유지됩니다.
Wayfire, Labwc, Hyprland(Lua/conf), Niri에만 적용하며 KWin은 거절합니다.
생성된 profile.json과 셸의 쓰는 법 화면에는 지정된 조합이 표시됩니다. 기존 프로필은 수정하지 않으며 실행 중 재등록 기능은 아닙니다.
컴포지터의 기본 및 사용자가 추가한 바인딩과의 충돌은 실제 설정에서 확인해야 합니다.

## 후속

포털/화면 공유, fcitx5, 배경화면, 회전, 전원 관리, 잠금, 로그아웃 및 실제 장비 측정은
후속 세션 검증 대상으로 남긴다. 생성기는 기존 사용자 bus의 activation 환경을 직접 변경하지 않는다. Niri 기본 inherit 실행의 전역 import 동작과 private 정책의 제한은 위를 참고한다.

참고: https://github.com/KDE/kwin/blob/master/src/main_wayland.cpp
https://labwc.github.io/labwc.1.html
https://github.com/WayfireWM/wayfire/blob/master/wayfire.ini
https://niri-wm.github.io/niri/Integrating-niri.html
https://wiki.hypr.land/configuring/core/autostart/

## Portal 및 한글 입력 진단

프로필에 XDG portal 선택 파일을 생성한다. KWin=kde, Wayfire/Labwc=wlr,
Hyprland=hyprland, Niri=gnome의 ScreenCast/Screenshot을 요청하며 기본 파일 선택은
GTK를 사용한다(KWin은 kde 우선). 설치된 backend와 compositor 지원을 확인한다.
이는 선택 정책일 뿐, 실제 DBus activation 환경이나 screen sharing을 설정 완료하지 않는다.
생성기는 공유 사용자 bus/systemd 환경을 직접 변경하지 않는다. Niri inherit 모드 자체의 전역 import에는 유의한다. Niri는 배포판의 niri-session 및
포털 연동이 필요할 수 있다. 실제 설정은 별도의 로그인 세션에서 확인한다.

    python3 -B companion-shell/standalone/session_diagnostics.py

이미 실행 중인 portal의 버전, Fcitx5 및 ScreenSaver bus 소유권, PipeWire 소켓,
IME 환경 상태를 읽는다. 서비스가 없으면 시작하지 않고, 화면 캡처나 키 입력에 접근하지 않는다.
Fcitx5는 KWin의 native input-method와 다른 compositor의 Qt/GTK IM 모듈 차이가 있어
전역 GTK_IM_MODULE/QT_IM_MODULE을 강제하지 않는다. 실제 한글 조합·후보창·회전은 수동 테스트한다.

참고: https://flatpak.github.io/xdg-desktop-portal/docs/portals.conf.html
https://niri-wm.github.io/niri/Important-Software.html
https://github.com/emersion/xdg-desktop-portal-wlr
https://wiki.hypr.land/hypr-ecosystem/user/xdg-desktop-portal-hyprland/
https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland

## 관리형 로그아웃

새 프로필의 login.sh는 전용 supervisor가 직접 시작한 compositor PID를 관리한다. 사용자 전용 0700 runtime 디렉터리의 소켓으로 probe/logout만 수신한다. 제어 센터는 명시 확인 후 로그아웃을 요청하며 compositor에 SIGTERM을 한 번 전달한다. 일반 기존 세션에서는 해당 기능을 노출하지 않는다. 앱의 미저장 상태를 자동으로 저장하지 않으며 강제 SIGKILL·다른 로그인 세션 종료·공유 사용자 bus 종료는 하지 않는다. compositor 종료 시 전용 소켓은 제거된다. 실제 compositor 및 하위 앱 종료 동작은 실기기에서 검증한다.

## 배율·회전 실험 도구

독립 세션에서 `marshmallow-daemon --outputctl`로 활성 출력의 배율/회전을 조회한다. `--output eDP-1 --scale 1.25 --rotation 90`은 기본적으로 실행 계획만 출력한다. 새 관리형 단일 활성 출력 세션에서만 `--apply`를 추가해 시험할 수 있으며 터미널에서 15초 내 KEEP 확인을 받지 못하면 안전하게 원복 가능한 경우 이전 상태로 되돌린다. KWin=kscreen-doctor, Wayfire/Labwc=wlr-randr(프로토콜 지원 필요), Niri=niri msg output, Hyprland=버전별 Lua/hyprlang monitor rule이다. 지원되는 도구와 응답 형식이 필요하다. Hyprland는 생성된 기본 프로필에 한해 현재 모드/위치를 보존하며 추가 사용자 monitor rule은 보존을 보장하지 않는다. Marshmallow 컴포지터에서는 활성 출력이 여러 개여도 `--output`으로 고른 한 출력만 바꾸며, 그 출력이 알린 모드 중 하나를 `--mode 1920x1080@60.000000`처럼 함께 고를 수 있다. `--place left:eDP-1`(left·right·above·below)은 고른 출력을 다른 출력 옆에 가장자리를 맞춰 놓는다. 크기는 모드÷배율(90·270도 회전 시 가로세로 교환)로 계산하고, 전체 배치를 0,0에서 시작하도록 옮기므로 다른 출력의 위치도 같은 한 번의 wlr-randr 명령에서 바뀔 수 있다. 겹치거나 다른 화면과 맞닿지 않는 배치는 쓰기 전에 거절하고, 원복은 옮긴 출력마다 이전 위치로 되돌린다(그사이 분리된 출력은 건너뛰고, 다른 도구가 옮긴 출력은 덮어쓰지 않는다). 미리보기 지문은 모든 활성 출력을 포함하고, 적용 직후 검증은 다른 출력이 그대로인지도 확인한다. 다른 백엔드는 단일 활성 출력과 배율·회전만 허용한다. 제어 센터의 화면 설정이 이 경로를 사용한다. 제어 센터에서 “변경 유지”한 설정은 모니터(제조사·모델·일련번호, 일련번호가 없으면 연결 단자와 알리는 모드 목록)별로 셸 설정에 기억하고, 그 모니터가 다시 나타나면 `--apply --gui-confirm --restore`로 같은 트랜잭션을 다시 실행한다. `--restore`는 Marshmallow 컴포지터에서만, 안전 모드(`MARSHMALLOW_SESSION_SAFE_MODE=1`)가 아닐 때만 동작하며, 15초 안에 `REVERT`가 오면(또는 파이프가 닫히면) 되돌리고 응답이 없으면 유지한다. 자동 회전과 touchscreen 좌표 매핑은 아직 후속이다. 강제 프로세스 종료나 연결 손실 시 원복을 보장할 수 없으므로 복구 TTY를 확보한다.

확인 대기 중 다른 도구가 배율·회전을 변경했거나 Hyprland의 모드·위치 또는 출력 식별자가 바뀌면 관측된 외부 변경을 덮어쓰지 않도록 자동 원복을 거절하고 오류를 반환한다. 이미 원래 상태로 돌아왔다면 추가 쓰기를 하지 않는다. Niri의 두 단계 명령이 도중에 실패한 경우에는 관측 상태가 요청한 변경 또는 첫 단계의 배율 변경과 일치할 때만 원복을 시도한다. 상태 관측과 쓰기는 원자적이지 않으며 관측되지 않은 동시 변경까지 방지하지는 못한다. 원복 거절 시에는 현재 상태를 확인하고 복구 TTY에서 수동 복구한다.

## Rust 로그인 세션 상태 스트림 (읽기 전용)

독립 셸의 기존 Rust 데몬(`--devices`)은 logind의 로그인 세션과 절전 상태를 직접 구독한다.
별도 Python/CLI 프로세스를 반복 실행하지 않으며 창 관리 연결과 독립적으로 동작한다.
`GetSessionByPID`로 데몬 자신의 실제 세션을 확인하고 고유 logind 소유자에 고정한다.
`PrepareForSleep`, 대상 세션의 Active/Remote/LockedHint 속성 변경 및 SessionRemoved를
구독한 뒤 현재 값을 직접 재조회한다. 원격 세션은 사용하지 않고 비활성 로컬 세션은
`active: false`로 보고한다. 변경이 없으면 중복 레코드를 보내지 않는다.

    MARSHMALLOW_STANDALONE=1 build/standalone-rust/release/marshmallow-daemon --session-watch

별도 점검 모드는 stdin에서 EOF 또는 한 바이트를 받으면 종료한다(터미널에서는 Ctrl-D).
JSON Lines의 version=1, kind=session-lifecycle, available=true 레코드에는 active,
preparingForSleep, lockedHint 불리언이 있다. unavailable 레코드는 이전 필드를 포함하지 않는다.
소유자 변경, 세션 제거, 잘못된 응답, 조회 실패 시 상태를 지우고 해당 감시를 종료한다.
다른 세션을 자동 채택하지 않으며 재확인하려면 데몬을 다시 시작한다.
QML의 StandaloneWindowMonitor.sessionLifecycle은 관측값만 노출하며 데몬 종료 시 지워진다.

LockedHint는 logind에 보고된 힌트이지 compositor 잠금 완료 증거가 아니다. 이 스트림은
절전/로그아웃 실행 권한에 사용하지 않고 시스템 상태를 변경하지 않는다.
예외로 고정한 logind 소유자가 대상 세션 객체에서 보낸 Session.Lock/Unlock 신호
(`loginctl lock-session`/`unlock-session`)는 `{"version":1,"kind":"session-request",
"request":"lock"|"unlock"}` 레코드로 전달한다. 셸은 마시멜로 잠금 화면이 선택·사용 중일
때만 이를 따르며(docs/STANDALONE.ko.md의 ‘마시멜로 잠금 화면’), swaylock 경로에는
영향이 없다.
신호는 상태 재조회 계기이므로 매우 짧은 절전 전이의 모든 이벤트 전달을 보장하지 않는다.
외부 절전 inhibitor와 화면 잠금의 실제 작동은 별도 기능 및 실기기 검증 범위이다.
참고: https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html

## 외부 절전 요청 전 잠금 (실험)

Wayfire/Labwc/Hyprland/Niri 관리 프로필에서만 선택할 수 있다. 기본값은 꺼짐이며 기존
프로필과 Plasma/KWin은 변경하지 않는다. 예:

    python3 -B companion-shell/standalone/session_profile.py niri --sleep-guard --output "$HOME/mm-test-niri-sleep"

logind 연동이 활성화된 swayidle, --ready-fd를 지원하는 swaylock, compositor의 idle-notify 및
ext-session-lock 지원이 필요하다. 다른 idle manager와 동시에 사용하지 않는다. 셸 수명과
함께 swayidle을 시작·정리하며 중복 감시를 거절한다. swayidle의 before-sleep과 delay
inhibitor/복귀 재무장을 사용한다. 감시기 시작과 매 절전 이벤트에서 관리 supervisor와
활성 로컬 logind 세션을 검증하고, 동일 logind 소유자·세션에서만 잠금을 시도한다.
고정 설정으로 swaylock을 시작하고 준비 신호를 최대 3초의 콜백 예산 내 확인한다.
실패는 stderr에 기록하며 잠금 프로세스를 강제 종료하거나 자동 잠금 해제하지 않는다.
기존 수동 잠금/절전과 중복 요청이 생길 수 있으며 compositor의 중복 잠금 처리에 의존한다.

이 기능은 시스템의 절전 또는 덮개 정책을 변경하지 않는다. delay inhibitor의 제한 시간이
지나면 잠금 실패에도 시스템은 절전할 수 있다. inhibitor가 실제로 획득되었는지, 잠금과
PAM 인증·절전 복귀가 작동하는지는 대상 장비에서 확인해야 한다. swayidle/logind 재시작,
셸 종료 또는 감시기 오류 시 자동 잠금은 보장되지 않는다. 자동 잠금 실패가 치명적인
환경에서는 검증된 기존 데스크톱의 잠금 정책을 사용한다. 새 프로필을 생성할 때 옵션을
생략하면 비활성화된다. 참고: https://man.archlinux.org/man/swayidle.1
https://www.freedesktop.org/software/systemd/man/latest/logind.conf.html

Rust 네이티브 실험 모드(`--native-sleep-guard`, [NATIVE-SLEEP-GUARD.ko.md](NATIVE-SLEEP-GUARD.ko.md))와는
같은 단일 실행 잠금을 공유하므로 한 세션에서 둘 중 하나만 동작한다.

### 작업 관리자 단축키 (실험, opt-in)

소스 체크아웃의 네이티브 앱과 PySide6-Essentials가 준비된 절대 Python 실행 경로를 사용합니다. 예: `python3 companion-shell/standalone/session_profile.py niri --output /tmp/mm-task-profile --task-manager-python /home/user/venv/bin/python`. Wayfire, Labwc, Hyprland Lua/conf 및 Niri의 신규 프로필에서 Ctrl+Shift+Esc로 작업 관리자를 엽니다. 생성한 task-manager.sh는 해당 소스 디렉터리에서 고정 Python 모듈을 실행하며 로그인 시 자동으로 앱을 열지 않습니다. KWin 요청은 사전 거절합니다. 기존 프로필과 단축키는 변경하지 않으며 실제 세션의 외부 단축키 충돌 여부는 별도 검증이 필요합니다. 설치된 셸 번들에는 네이티브 앱이 없을 수 있어 소스 체크아웃이 필요합니다.

## 선택형 자동 시작 앱

독립 Wayland 세션에서 로그인할 때 앱을 열려면 새 관리형 프로필에 `--startup-apps`를 지정한다. 기본값은 꺼짐이며 기존 프로필은 바뀌지 않는다.

    python3 -B companion-shell/standalone/session_profile.py marshmallow --output "$HOME/mm-test-startup" --startup-apps

생성한 스크립트를 검토하고 [실행/복구](#실행복구) 절차에 따라 로그인한다. **설정 → 기기 → 화면 · 입력 · 기기 정보 → 자동 시작 앱**에서 추가하거나 제외한다. 앱 보관함에서 ‘자동 시작’, ‘시작 프로그램’, ‘autostart’를 검색해도 해당 항목으로 이동한다. 검색이나 후보 선택만으로 목록이 바뀌지는 않는다.

- **적용 시점:** 다음 로그인부터다. 로그인할 때 목록을 한 번 읽고 셸을 다시 시작하거나 화면을 추가해도 다시 실행하지 않는다. 목록에서 제외해도 실행 중인 앱은 닫지 않는다.
- **앱 선택:** 프로필의 `$XDG_CONFIG_HOME/marshmallow-startup-apps.json`에 설치 앱의 XDG Desktop Entry ID만 저장한다. 후보는 최대 300개, 등록은 최대 20개다. 삭제된 앱도 목록에서 뺄 수 있다. 별도 명령이나 스크립트를 입력받지 않는다. 동시 편집 시 저장 전 목록을 재확인하고 손상된 목록은 자동 초기화하지 않는다.
- **실행 방식:** 프로필이 만든 전용 버스가 현재 화면 정보를 받은 경우, Rust 데몬은 `DBusActivatable=true`인 앱에 세션 D-Bus로 `Activate`를 요청한다. 로그인 관리자의 버스를 물려받았거나 화면 전달을 확인하지 못했으면 `Exec`가 있는 앱은 기존처럼 `Exec`로 실행한다. `Exec` 없이 유효한 서비스 이름만 있는 앱은 항상 `Activate`를 쓴다. 같은 서비스로 연결되는 항목이 여럿이어도 한 번만 요청하며, 응답을 확인하지 못해도 `Exec`로 다시 실행하지 않는다. 일반 `Exec` 앱에는 `gio launch`를 쓴다.
- **D-Bus 앱의 창이 열리지 않을 때:** 이 변경을 적용하려면 기존 프로필을 덮어쓰지 말고 새 디렉터리에 다시 생성한다. [독립 세션 D-Bus 실험](#독립-세션-d-bus-실험)처럼 위 명령에 `--session-bus private`를 추가하면 기존 버스와 분리해 시험할 수 있다. 로그인 로그에 `Wayland activation environment update failed`가 보이면 새 버스에 화면 정보를 전달했는지 확인하지 못한 것이다. 이 갱신에 실패해도 셸 시작 절차는 계속된다. 기존 실행 요건을 갖췄다면 일반 앱도 자동 시작할 수 있다.
- **실행 결과:** 셸 로그에서 자동 시작 경고를 확인한다. 요청에 성공해도 창 표시나 앱 준비 완료를 보장하지 않는다. 실패한 요청은 같은 로그인에서 자동으로 재시도하지 않는다.
- **범위:** 관리형 `marshmallow` 프로필은 `--no-autostart`로 컴포지터 목록을 끈다. 반대로 일반 로그인(`marshmallow-session --native`)은 [컴포지터의 `autostart`](COMPOSITOR.ko.md)만 쓴다. 사용자·시스템 XDG Autostart 디렉터리는 읽거나 변경하거나 실행하지 않는다. 외부 자동 시작 서비스에도 같은 앱을 등록하면 중복 실행될 수 있다.

실기 검증: 일반 앱과 D-Bus 앱을 추가한 뒤 다시 로그인해 각각 한 번만 요청되는지 확인한다. 셸 재시작·화면 추가 후에는 중복 요청이 없어야 한다. 앱을 제외하고 다음 로그인에서 실행되지 않는지, 다른 프로필과 기존 자동 시작 파일이 보존되는지도 확인한다.

## Hyprland 화면 돋보기

새로 생성한 Hyprland 관리형 로그인 프로필(Lua 및 기존 conf)에 화면 돋보기의 복귀 단축키 **Super+Alt+0**을 제공한다. 제어 센터 → 화면 돋보기에서 현재 확인한 배율을 조회하고 100/125/150/200/250/300% 중 하나를 선택한 뒤 적용할 수 있다. 앱 보관함의 '화면 확대', '돋보기', 'magnifier' 검색은 버튼으로 이동할 뿐 상태를 변경하지 않는다. UI에서 100%로 복귀하거나 설정을 찾기 어려울 때 전역 단축키로 돌아온다.

- Hyprland의 `cursor.zoom_factor`(Lua) / `cursor:zoom_factor`(conf)를 이용한 컴포지터 확대다. 해상도, 화면 배율, 글자 크기, 파일 및 영구 설정을 변경하지 않는다. 다시 로그인하거나 컴포지터 설정을 다시 읽을 때 유지되지 않을 수 있다.
- 새 프로필만 복귀 단축키를 광고한다. 이전 생성 프로필 및 수동 세션/다른 컴포지터는 지원 범위가 아니다. 사용자가 기존 프로필을 수정해 단축키를 없앴다면 복귀 보장이 없으므로 해당 UI를 사용하지 말고 새 프로필을 생성한다.
- 이전 배율을 재검사한 뒤 허용된 수치만 적용하고 컴포지터의 실제 옵션값을 재조회한다. 화면 배율/회전 확인과 겹치지 않도록 기존 로그인별 output.lock을 공유한다. 전역 복귀 단축키는 독립적인 컴포지터 바인딩이며 다른 외부 설정 도구와 동시에 변경할 때는 원자적이지 않다. 단축키나 외부 도구를 사용한 뒤 새로 고침으로 상태를 확인한다. 마시멜로는 옵션값을 확인하지만 실제 화면 렌더링을 검증하는 것은 아니다.
- 실기에서 Lua 및 conf 각각 125~300% 확대, 포인터 추적, 단축키 100% 복귀, 다중 출력, 화면 배율 변경 중 요청 거부, 잠금/잠금 해제 이후 복귀를 확인한다. 특히 잠금 상태에서는 컴포지터 정책에 따라 전역 단축키가 막힐 수 있으므로 잠금 해제 후 복귀한다. 아직 일반 화면 외에 별도 렌즈, 텍스트 캐럿 추적, 색상 반전은 제공하지 않는다.

참고: [Hyprland config options](https://wiki.hypr.land/configuring/core/config-options/), [hyprctl](https://wiki.hypr.land/configuring/core/advanced-configuration/using-hyprctl/), [0.54 variables](https://wiki.hypr.land/0.54.0/configuring/variables/).
