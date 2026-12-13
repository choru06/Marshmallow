# 표준 Wayland 창 목록 및 IPC 안정성

기존 컴포지터별 자동 감지 및 관리 기능은 변경하지 않습니다. 표준 프로토콜은 별도의 명시적 읽기 전용 모드입니다.

```sh
cargo build --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml
MARSHMALLOW_DAEMON="$PWD/companion-shell/standalone/rust/target/release/marshmallow-daemon" \
  MARSHMALLOW_COMPOSITOR=ext-toplevel sh companion-shell/standalone/start.sh --probe
```

실제 Wayland 세션에서 실행하며, 프로토콜을 허용하는 컴포지터에서만 성공합니다. 실행하려면 같은 환경에서 `--probe`를 `--run`으로 바꾸세요.

| 항목 | ext-toplevel |
| --- | --- |
| 창 목록, 앱 ID, 제목 | 지원 |
| 포커스/출력/워크스페이스 판별 | 제공하지 않음 |
| 닫기, 활성화, 최소화, 최대화 | 제공하지 않음 |

창 속성은 done 이벤트 이후에만 게시하고, 프로토콜 식별자는 UI에 노출하지 않습니다. 종료 또는 연결 해제 시 이전 목록을 폐기합니다. 기존 Labwc 관리 백엔드와 혼동하지 않으며, 표준 프로토콜의 창 제어 기능을 가정하지 않습니다.

Niri는 EventStream 응답 이후 버퍼를 보존하고 별도 요청 소켓을 사용합니다. 응답 읽기는 절대 시간 제한으로 처리합니다. Wayfire의 길이 프레임은 리틀 엔디언으로 해석하고 부분 읽기를 테스트합니다. UI는 잘못된 응답 또는 데몬 종료 시 진행 중인 작업을 실패 처리하며 작업을 자동 재전송하지 않습니다.

검증:

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml
node --test tests/test_standalone_logic.js
```

실제 Wayland 컴포지터의 프로토콜 제공 여부, 보안 정책, 창 목록 갱신은 별도의 실기 테스트가 필요합니다.

- https://wayland.app/protocols/ext-foreign-toplevel-list-v1
- https://github.com/YaLTeR/niri/wiki/IPC
- https://github.com/WayfireWM/wayfire/wiki/IPC

## 컴포지터 연결 세대 (sessionEpoch)

상주 Rust 데몬은 각 구독 연결에 단조 증가하는 양의 정수 sessionEpoch를 부여합니다. 스냅샷의 세대가 바뀌면 기존 창 제어 요청을 실패 처리하며, 새 명령과 ACK는 같은 세대를 사용해야 합니다. 데몬은 구독 실패 시 세대를 무효화하고, 이전 세대 요청을 실제 창 제어 전에 거부합니다. 다중 창 닫기에서는 첫 요청 이후 대상 앱 ID와 capability를 다시 검증하며 부분 전달 수를 유지합니다. 무선 장치 제어는 컴포지터 세대와 독립적입니다. 이전 데몬의 세대 없는 스냅샷은 QML에서 읽을 수 있으나 새 데몬에는 세대 없는 창 제어 요청을 보낼 수 없습니다. 이 검증은 관측된 연결 상태에 기반하며, 개별 컴포지터 IPC의 원자적 창 ID 검증까지 보장하지는 않습니다.

표준 창 목록 전용 백엔드에서는 창 카드를 키보드로 탐색·검색할 수 있지만, 활성화·닫기 명령은 전송하지 않습니다. UI는 읽기 전용 상태를 명시하고 닫기 버튼을 숨깁니다.

## 번호 작업공간 이동

Hyprland에서 창 목록의 이전/다음 버튼으로 대상을 고르고, 1–9999의 작업공간 번호를 입력해 창을 이동할 수 있습니다. 현재 번호와 같은 이동 및 잘못된 입력은 전송하지 않습니다. Hyprland의 기존 silent move dispatcher를 사용하므로 현재 화면을 전환하지 않으며, 목적지 생성 여부는 컴포지터 정책에 따릅니다. 다른 백엔드는 이동 capability가 없으면 UI를 표시하지 않습니다. Niri의 64비트 workspace ID를 JS 숫자로 변환해 이동 대상으로 사용하지 않습니다.

데몬의 연결 실패 레코드에도 sessionEpoch를 넣습니다. QML은 연결이 폐기된 세대의 뒤늦은 스냅샷과 이전 세대의 실패 레코드를 무시합니다. 새 데몬 프로세스가 시작되면 세대 검증 기준을 초기화합니다. Rust 내부의 재접속은 연결이 30초 이상 유지되어야 250ms 기본 지연으로 복귀하며, 반복 실패 시 최대 8초까지 늘어납니다.

## 작업공간 목록과 전환

Hyprland의 j/workspaces 및 Niri의 Workspaces 응답을 선택적 workspace-list/workspace-focus capability로 제공합니다. 창이 없는 작업공간도 목록에 표시하며, 모니터별 활성 상태와 전체 포커스 상태를 구별합니다. Niri의 u64 ID는 backend 접두사 문자열로 손실 없이 전달합니다. 전환은 이미 존재하는 ID를 재검증하고 같은 연결 세대에서만 전송하며, 현재 포커스된 작업공간에는 중복 요청을 보내지 않습니다. 목록 읽기가 실패하거나 형식이 잘못되면 작업공간 기능만 숨기고 정상 창 목록은 유지합니다. Hyprland 특수/이름 기반 workspace는 번호 전환 계약에서 제외합니다. 실제 컴포지터 버전별 명령 동작 검증은 필요합니다. 참고: https://github.com/niri-wm/niri/wiki/IPC · https://wiki.hypr.land/ipc/

기존 작업공간으로 이동할 때는 window-move-workspace-ref capability를 사용합니다. 선택한 창의 명시적 ID 및 appId, 존재하는 목적지 ID, 연결 세대를 데몬이 다시 확인합니다. Niri는 MoveWindowToWorkspace의 명시적 window_id/reference와 focus=false를 사용하고, Hyprland는 기존 번호 기반 silent 이동을 사용합니다. 사용자 입력으로 새 번호를 지정하는 Hyprland 경로도 유지합니다.

작업공간 필터는 창 목록의 표시 범위만 변경하며 실제 포커스를 바꾸지 않습니다. 제목 검색과 동시에 사용할 수 있고, 목적 작업공간이 사라지거나 데몬 연결이 끊기면 모든 창으로 돌아갑니다. 알려지지 않은 창 소속은 특정 작업공간 필터에 포함하지 않습니다.

창 데몬 응답은 UTF-8 8MiB 이내로 제한하고 출력 전에 직렬화 크기를 검사합니다. QML도 파싱 전에 응답 길이를 제한하며 이미 파싱한 객체를 재사용합니다. 권한 미지원, 응답 오류, 연결 중, 재시작 중 상태를 구분하여 창 목록의 안내에 표시합니다. 제한을 초과하면 기존 창 상태를 폐기하고 자동 복구를 시도합니다.

## 네이티브 디스플레이 정보

Hyprland와 Niri에서 기존 창 스냅샷 조회에 사용하는 출력 IPC 응답을 재사용해 현재 출력 모드의 해상도, 주사율(Hz), 배율과 변환을 전달합니다. 새로운 폴링이나 KDE 설정 프로세스를 시작하지 않습니다. Niri의 mHz는 Hz로 변환하고 비활성 출력은 제외합니다. EDID 일련번호는 노출하지 않습니다. 제어 센터에서 읽기 전용 출력 정보를 표시하고 독립 모드의 KDE 기기 설정 진입점을 숨깁니다. 디스플레이 변경은 별도의 기존 outputctl 실험 경로에 한정하며 새 UI에서 쓰기를 허용하지 않습니다.

KWin/Labwc의 wl_output v4 정보도 done 단위로 수집합니다. 모드·변환·주사율·정수 버퍼 배율은 읽기 전용이며, 분수 UI 배율로 해석하지 않습니다. 모드 변경 중에는 이전 완료 배치를 유지하고, 출력 제거 시 새 스냅샷에서 제외합니다. 불완전한 출력 데이터는 디스플레이 capability만 비활성화합니다.

디스플레이 변경 실험 도구(`marshmallow-daemon --outputctl`)는 잠금 획득 뒤 출력 상태가 처음 조회한 값과 같은지 다시 검사합니다. 잠금 파일은 심볼릭 링크나 다른 사용자 소유 파일을 거부합니다. KEEP 확인은 새 입력만 받으며 15초 절대 시간 제한과 정확한 줄 형식을 사용합니다. 확인 이후에도 출력 상태와 KWin ID를 재검증하고, 실패하면 기존 복구를 시도합니다. 단일 출력·관리 세션·TTY 제한은 유지합니다. 강제 종료(SIGKILL) 또는 동일 커넥터에 다른 물리 출력이 연결되는 경우의 복구는 보장하지 않습니다.

표준 wl_output v4 전용 이벤트 피드(--displays)를 별도로 추가했습니다. Wayfire 및 ext-toplevel 등에서도 창 관리 권한과 무관하게 연결된 디스플레이 정보를 읽을 수 있습니다. 창 스냅샷의 ext-toplevel 계약은 그대로 유지합니다. 표준 피드에서 출력 토폴로지를 받고, 현재 모드가 일치할 때만 Hyprland/Niri의 세부 배율 데이터를 우선합니다. 창 프로토콜 연결 실패는 디스플레이 피드에 영향을 주지 않으며, 데몬 종료 시에는 모든 캐시가 사라집니다. 이벤트 대기 방식으로 동작하고 연결 실패에만 백오프 재접속합니다.

wl_output v4가 한 번도 확인되지 않았거나 구형 출력 프로토콜이 혼재하는 경우에는 독립 피드의 토폴로지를 신뢰하지 않습니다. 이때 기존 컴포지터별 데이터를 유지합니다. 독립 피드는 최신 정수 버퍼 배율을 우선하며 모드가 일치하는 네이티브 분수 UI 배율만 결합합니다.

작업공간 및 디스플레이 데이터는 내용이 바뀌었을 때만 QML에 다시 발행합니다. 창 제목·포커스 등 무관한 이벤트는 작업공간/출력 목록 모델을 재생성하지 않으며, 실제 변경과 연결 종료 시에는 정상 갱신합니다.

제어 센터의 배치 미리보기는 Quickshell의 실제 논리적 화면 좌표 및 크기를 사용합니다. 음수 좌표, 세로 화면, 모니터 제거를 반영하며 물리 모드 해상도와 혼동하지 않습니다. 상세 IPC가 없어도 논리 크기와 위치는 표시하고, 배치 변경이나 모니터 활성화/비활성화는 제공하지 않습니다.

## 독립 세션 잠금 후 절전

관리 세션에서 swaylock의 잠금 완료 확인을 사용할 수 있고 logind가 현재 프로세스의 로컬 활성 세션에 CanSuspend=yes를 반환할 때만 절전 버튼을 제공합니다. 사용자 확인 후 절전 잠금을 획득하고 실제 잠금 도구를 실행한 뒤 동일한 logind 고유 버스 이름·세션·권한을 재확인합니다. Suspend(false)를 전송하며 인가 대화상자나 자동 재시도는 수행하지 않습니다. 잠금 실패나 세션 변경 시 절전을 중단합니다. 절전은 컴퓨터 전체에 영향을 주므로 UI에서 별도 확인합니다. KWin의 공유 세션 버스 ScreenSaver 경로는 이 실험 절전 기능에 사용하지 않습니다. 종료/재부팅은 계속 미지원입니다. 실제 잠금·절전·복귀 검증은 별도 장비에서 필요합니다.

독립 세션 제어 capability는 제어 센터 진입 시 다시 확인하며, 권한이 사라지거나 잘못된 응답이 들어오면 기존 종료/절전 버튼을 유지하지 않습니다. 세션 supervisor는 status 읽기 전용 명령을 추가하여 ready/stopping/stalled를 구분합니다. 종료 요청 후 8초 이상 컴포지터가 살아 있으면 stalled 상태를 진단에 표시하고, SIGTERM 재전송이나 자동 SIGKILL은 하지 않습니다. 클라이언트는 분할 응답을 절대 시간 제한 안에서 읽고 연결 peer UID를 확인합니다.

제어 센터의 세션 진단은 명시적인 열기/다시 확인 동작에서만 session_diagnostics.py를 실행합니다. Wayland/PipeWire 소켓, supervisor 상태, Portal 인터페이스 버전, Fcitx5 및 입력기 환경, 설치된 잠금·캡처 도구를 표시합니다. 알려진 상태와 버전만 표시하고 경로·고유 버스 이름·임의 환경값은 표시하지 않습니다. 서비스를 활성화하거나 캡처/잠금 작업을 수행하지 않으며, 해당 기능의 실제 작동을 보장하지 않습니다.

독립 모드는 Plasma 알림 설정과 무관하게 자체 알림 서버를 사용하므로 집중 타이머도 자체 방해 금지 상태를 소유하고 종료 시 복원합니다. 방해 금지를 켜면 기존 일반 팝업도 숨기고 알림 기록을 유지하며, 임시 팝업은 만료하고 긴급 팝업은 유지합니다. 방해 금지 해제 시 이전 팝업을 재생하지 않습니다.

## 시스템 유휴 절전 억제

제어 센터에서 15/30/60분 동안 logind Inhibit("idle", ..., "block")를 요청할 수 있습니다. 별도 Rust 프로세스가 실제 파일 디스크립터를 받은 뒤에만 활성 상태를 표시하며 모든 모니터에서 하나의 상태를 공유합니다. 시간 초과, 해제, 프로세스 종료, 부모 stdin EOF 또는 logind 소유자 변경 시 FD를 닫고 자동 재실행하지 않습니다. 이 기능은 컴포지터 화면 꺼짐이나 수동 절전/종료를 차단하지 않으며 실제 logind 권한 및 장비 검증이 필요합니다.

Wayland 화면 유휴 억제는 logind와 별도 모드입니다. 표준 registry에서 idle-inhibit-unstable-v1을 확인하고 Quickshell IdleInhibitor 타입이 로드된 화면에서만 선택할 수 있습니다. 기존 상태 패널에 연결하므로 새 포커스 창을 만들지 않습니다. 15/30/60분 시간 제한, 수동 해제, 프로토콜 제거 및 데몬 종료 시 요청을 철회하며 복구 시 자동 재생하지 않습니다. 컴포지터가 표면 가시성과 자체 정책에 따라 요청을 무시할 수 있으므로 UI는 요청 상태만 표시합니다. 참고: https://quickshell.org/docs/v0.3.0/types/Quickshell.Wayland/IdleInhibitor/ 

Fcitx5 진단은 실행 중인 Controller1의 고유 버스 소유자에 CurrentInputMethod, CurrentInputMethodGroup, InputMethodGroupInfo를 조회해 현재 그룹에 구성된 엔진 ID 및 관측된 선택을 표시합니다. 그룹·현재 엔진·소유자 변경을 재확인하고 잘못된 응답은 해당 항목만 생략합니다. 사용자 정의 그룹 이름/레이아웃, 입력 문자열 및 입력 컨텍스트를 읽거나 표시하지 않습니다. 포커스에 따라 현재 입력기가 달라질 수 있으므로 전역 설정 변경이나 SetCurrentIM 실행은 하지 않습니다. 참고: https://fcitx-im.org/wiki/DBus_Interface 

logind 유휴 억제는 5초 폴링 대신 NameOwnerChanged 이벤트를 구독해 소유자 변경 즉시 FD를 반환합니다. 획득 전에 구독하며 만료/취소/연결 종료 모두 자동 재요청 없이 처리합니다. 세션 진단의 전체 버스 조회는 12초 공유 시간 예산을 사용해 지연되는 서비스가 많더라도 부분적으로 관측한 결과를 보존합니다.

### 앱 상태 보관함 추가 동작

기존 Quickshell SystemTrayItem의 secondaryActivate 및 scroll 인터페이스를 사용해 터치·키보드에서도 보조 동작과 세로/가로 한 단계 스크롤을 직접 요청할 수 있습니다. 일반 목록 스크롤은 앱 명령으로 전달하지 않습니다. 앱별 추가 동작은 명시적으로 열어야 하며, 현재 표시 중인 세션 로컬 객체 키를 다시 확인합니다. 제거·검색 제외 후에는 이전 버튼의 키로 동작을 실행할 수 없습니다. 앱에서 해당 요청을 구현했는지는 별도로 확인해야 합니다. 참고: https://quickshell.org/docs/v0.3.0/types/Quickshell.Services.SystemTray/SystemTrayItem/

## 화면 키보드 입력 전달 (`--virtual-keyboard`)

`marshmallow-daemon --virtual-keyboard`는 셸의 화면 키보드가 누른 글자를 키보드 포커스가 있는 앱에 전달합니다. 컴포지터의 `zwp_virtual_keyboard_manager_v1`과 `wl_seat`으로 가상 키보드 하나를 만들고, 표준 입력으로 한 줄에 JSON 요청 하나를 받아 요청마다 한 줄로 답합니다. 준비되면 `{"version":1,"kind":"virtual-keyboard","ok":true,"ready":true}`를 출력합니다. 준비하지 못하면 `"ok":false`와 `error`가 담긴 한 줄을 출력하고 종료 코드 1로 끝납니다. `error`는 두 전역 중 하나가 없으면 `unsupported`, 컴포지터에 연결하지 못하면 `unavailable`, 컴포지터가 첫 키맵을 받지 않으면 `keymap-rejected`입니다. 표준 입력이 닫히면 가상 키보드를 없애고 0으로 끝납니다.

- `{"kind":"edit","backspaces":N,"text":"..."}`: BackSpace를 N번(0~64) 누른 뒤 `text`(256자 이하)를 입력합니다. 두 필드 모두 생략할 수 있습니다. `\n`은 Return, `\t`는 Tab이며 그 밖의 제어 문자는 거절합니다.
- `{"kind":"key","name":NAME,"modifiers":[...]}`: `Return`, `Tab`, `Escape`, `BackSpace`, `Delete`, `Left`, `Right`, `Up`, `Down`, `Home`, `End`, `space` 또는 글자 하나를 한 번 눌렀다 뗍니다. `modifiers`는 `shift`, `ctrl`, `alt`, `super` 중에서 고릅니다. 모든 키가 한 단계라서 `shift`를 붙여도 글자는 바뀌지 않습니다. 대문자는 그 글자를 그대로 보냅니다.
- 요청의 `id`(숫자 또는 64바이트 이하 문자열)는 응답에 그대로 넣습니다. 응답은 `{"version":1,"kind":"virtual-keyboard","ok":true}` 또는 `"ok":false`와 `error` 코드입니다. 코드는 `invalid-json`, `invalid-request`(객체가 아니거나 16KiB를 넘는 줄), `unknown-kind`, `invalid-backspaces`, `invalid-text`, `text-too-long`, `unsupported-character`, `unknown-key`, `invalid-modifiers`, `disconnected`(컴포지터 연결이 끊겨 종료)입니다. 거절한 요청은 아무것도 입력하지 않으며 데몬은 계속 실행합니다. `ok:true`는 컴포지터가 키를 모두 받았다는 뜻이고, 앱이 글자를 반영했다는 뜻은 아닙니다.

키맵은 wtype처럼 데몬이 직접 올립니다. 키 하나가 글자 하나를 내는 한 단계 키맵이고 XKB 키코드 9~255를 씁니다. 이름 있는 키 11개, 출력 가능한 ASCII 95자, 한글 호환 자모 51자는 자리가 고정입니다. 남은 90개 자리는 한글 음절·기호·이모지 같은 그 밖의 글자가 빌려 쓰고, 자리가 모자라면 가장 오래 쓰지 않은 글자의 자리를 내줍니다. 키맵에 없는 글자가 필요하면 키를 보내기 전에 키맵을 다시 올리고 왕복 한 번으로 컴포지터가 받은 것을 확인합니다. 한 요청의 새 글자가 90개를 넘으면 나누어 올립니다. 조합 키는 `modifiers`로 누름 상태를 알리고, 키를 보낸 뒤, 다시 0으로 되돌립니다.

확인 범위: 키 배정·키맵 문자열·요청 해석은 Rust 단위 검사가, 실제 입력은 headless 컴포지터에 띄운 PySide6 `QLineEdit`에 한글·Return·Ctrl+A를 입력하는 `tests/test_virtual_keyboard_e2e.js`가 CI에서 확인합니다. 실기기, GTK·XWayland 앱, 가상 입력 뒤의 물리 키보드 입력은 확인하지 않았습니다. Smithay 0.7은 가상 키보드의 키맵을 seat마다 하나만 보관하므로, 같은 seat에서 가상 키보드를 쓰는 다른 클라이언트(예: 입력창의 키보드를 잡은 fcitx5)와 키맵이 섞일 수 있습니다. 이 경우도 확인하지 않았습니다.
