# 독립 Wayland 셸 전환 — Rust 창 제어 및 시스템 서비스

기준: main @ 4c5c224 (2026-12-03)에서 시작한 기록이다. 당시에는 Plasma 세션을 기본 경로로 두고
Rust 데몬과 opt-in QML 창 상태/제어 연동을 추가했다. 현재 개발·검증 기준은 이 독립 세션이며([AGENTS.md](../AGENTS.md)),
Plasma 실행 경로와 설치는 제거 전까지 동작을 유지한다. 독립 모드에서는 Plasma 알림 인계를 생략하고 셸이 알림 서버를 맡는다.
TTY에서 시작하는 독립 로그인 세션은 [세션 프로필](SESSION-PROFILES.ko.md)의 실험 프로필(`login.sh`)로 시험한다.

## 결정

- Quickshell UI 유지. Hyprland, Niri, Wayfire, KWin, Labwc 네이티브 창 어댑터를 실험한다.
- 상주 데몬은 Rust로 확정. Python Phase 0 프로토타입은 계약 비교용으로만 남긴다.
  Rust 표준 라이브러리와 serde_json으로 버전 1 JSON Lines 계약을 유지한다.
- KWin/Plasma 기존 경로는 롤백 기준이다. KWin-only 세션 지원은 아직 구현되지 않았다.
- Rust 데몬은 native UNIX socket으로 Hyprland 이벤트를 구독한다.
  idle 폴링, hyprctl, subprocess는 사용하지 않는다. 연결 실패 시 최대 8초
  백오프로 재시도한다. 동일 스냅샷은 재전송하지 않는다.
- 창 제목은 로컬 파이프에만 제한된 길이로 전송한다. 창 ID는 compositor session scoped opaque ID이며
  다른 세션에 보존하지 않는다. 창 목록, 활성 창/출력, 활성화/닫기, 작업공간 이동 IPC를 지원한다.
  최대화/최소화/타일링은 미지원이다. 작업공간 이동은 IPC만 구현하며 UI는 후속이다.
- j/clients, j/monitors, j/activewindow 조회는 원자적이지 않으며 이후 이벤트로 보정한다.
  기존 KWin per-output visibility 계약과 동일하다고 가정하지 않는다.

## 실행

Hyprland 세션에서 (설치나 세션 종료 없이):

    cargo build --locked --release --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
    build/standalone-rust/release/marshmallow-daemon

자동 감지 대신 명시적으로:

    MARSHMALLOW_COMPOSITOR=hyprland build/standalone-rust/release/marshmallow-daemon

기존 셸에서 창 상태/제어 연동을 실험하려면 (다섯 compositor 중 하나의 실제 세션에서):

    sh companion-shell/standalone/start.sh --check
    sh companion-shell/standalone/start.sh --probe
    sh companion-shell/standalone/start.sh --run

--check는 소켓 메타데이터와 명령 유무만 확인하며 서비스나 셸을 시작하지 않는다.
--probe는 IPC를 최대 20초 동안 실제 구독/조회하며 창 제목 없이 capability와 개수만 JSON Lines로 stdout에 출력한다. 진단 안내는 stderr로 보내며 데몬의 종료 코드를 전달한다.
창 IPC 진단에는 Quickshell, Python, busctl 및 KWin 세션 D-Bus 주소를 요구하지 않는다. --check와 --run은 기존 셸 실행 전제 조건을 유지한다.
데몬 탐색 순서는 명시적 MARSHMALLOW_DAEMON, 설치본 companion-shell/bin/marshmallow-daemon, 소스 빌드 경로, PATH 순이다. 기존 Plasma 실행 경로는 그대로 유지한다.
별도 설치 또는 로그인 세션 구성 없이 현재 compositor 안에서만 실행한다.

MARSHMALLOW_DAEMON으로 실행 파일 경로를 지정한다 (또는 PATH에 marshmallow-daemon을 설치한다).
빌드 출력은 배포 파일 트리 밖의 build/에 둔다. 이 모드는 앱 ID, 창 개수,
활성 앱/출력, 창 목록, 활성화·닫기 및 도크 창 순환을 연동한다. 최소화·분할은 미지원이다.
실행 중인 앱의 창 전환이 실패하면 새 인스턴스를 자동 실행하지 않는다. KDE 알림 인계와 세션 종료/설정/단축키 호출을 독립 모드에서는 차단한다.
Quickshell 알림 서버를 켜되 기존 알림 소유자를 강제 종료하지 않는다.
grim/slurp가 있으면 전체, 현재 출력, 영역 캡처를 지원한다. 활성 창 캡처는 미지원이다.
기기 제어 등의 다른 bridge 서비스는 아직 남아 있다.

Niri는 NIRI_SOCKET을 통해 감지하며 창 목록·활성화·닫기를 지원한다.
작업공간 이동 명령은 Hyprland 전용이다. unknown은 adapter-unimplemented 상태를 반환하고 종료한다.
프로토콜: version=1, backend, ok, windows, outputs, capabilities; 실패는 error.
stdout은 JSON Lines 전용이다. --interactive 모드에서는 stdin의 검증된 JSON 요청만 받고
kind=action, requestId, ok, completed, error 응답을 보낸다. 자동 재시도하지 않는다.
창 닫기는 정상 종료 요청이며 강제 kill이 아니다. 최대 16개 창에 순차 요청한다.
UI 연결 시 실패/종료에서 스냅샷을 폐기한다.

독립 셸의 Alt+Tab 전환기는 열릴 때 최근 사용 순서를 고정한다. 선택한 창이 닫히거나 앱 식별자가 바뀌면 다른 창을 자동 선택하지 않고, 다음 Tab/방향키 또는 카드 선택을 기다린다. 확정할 때는 현재 창 목록과 활성 상태를 다시 확인한다. 창 제어 권한이 사라지거나 연결/세션 세대가 바뀌면 선택과 최근 사용 순서를 폐기하며, 새 연결에 이전 단축키의 확정을 전달하지 않는다. 창 제목이 같은 여러 창을 구분할 수 있도록 컴포지터가 알려 준 작업 공간 이름(또는 유효한 번호), 출력 이름과 최소화 상태를 카드에 표시한다. 알 수 없는 정보는 표시하지 않는다. 선택된 창의 머리말에도 위치 정보를 표시해 좁은 카드에서 생략된 정보를 보완한다. 작은 화면에서는 별도 줄을 줄이고 머리말도 표시할 수 없으면 카드 제목에 위치 정보를 포함하며, 화면 읽기 이름에는 항상 제공한다. 이 정보는 전환기를 열 때 고정되고 다시 열면 갱신된다. 실제 컴포지터의 키 입력과 포커스 검증은 별도이다.

창 전환기는 출력의 논리 크기와 글자 크기에 맞춰 패널과 카드를 조절한다. 일반 화면에서는 기존 카드 크기를 유지하고, 좁거나 짧은 화면에서는 아이콘과 장식을 먼저 줄여 창 제목과 조작 영역을 남긴다. 공간이 충분하면 선택 위치(예: 2/8)를 제목 앞에 표시하고, 회전·배율 변경 후에도 선택한 카드를 목록 안에 유지한다. 다시 열 때 이전 스크롤 위치가 아니라 현재 선택을 보여 주고, 여백은 48px 조작 영역을 침범하지 않는 범위로 제한한다. `tests/shell_components.py --suite native_switcher --require-runtime`은 실제 Qt 부품의 가로·세로 출력, 큰 글자, 선택 스크롤·키보드·카드 클릭을 검사한다. 현재 창은 충분한 공간에서는 별도 배지로, 좁은 화면이나 큰 글자에서는 제목의 ‘지금’ 표시로 구분한다. 배지와 아이콘·제목 영역은 겹치지 않도록 분리한다. 레이어 셸의 입력 마스크와 실제 컴포지터 검증은 별도이다.

독립 셸의 바탕화면 사진 경로를 직접 입력할 때는 **적용** 또는 Enter로만 저장한다. 다른 설정을 누르거나 페이지를 벗어나도 입력 중인 경로가 자동 적용되지 않는다. 사진 모드에서 벗어났다가 같은 설정 화면에서 돌아오면 초안을 유지하며, **되돌리기**로 현재 저장 경로를 다시 불러온다. 다른 화면에서 사진이 변경된 경우 오래된 초안의 적용을 막는다. 로컬 경로 및 지원 이미지 형식을 검사하되 실제 파일의 읽기 가능 여부는 기존 미리 보기에서 안내한다. 저장 중에는 중복 적용을 막고 실제 설정 쓰기가 실패하면 초안을 유지하여 재시도할 수 있다.

사진이나 GIF에 투명한 부분이 있으면 그 뒤로 현재 테마 배경이 보인다. 파일을 불러오는 동안에도 같은 배경을 표시하고, 저장된 경로가 올바르지 않으면 배경을 유지하며 경로를 다시 선택할 수 있도록 안내한다.

### 화면 녹화 제한과 저장 결과

독립 세션의 제어 센터에서 화면 하나를 소리 없이 녹화합니다. 기존 인코더의 30분 및 2 GiB 파일 크기 한도(마무리 공간 32 MiB를 남기고 중지)는 그대로 유지합니다. 시작 전에 한도를 표시하며 시간·용량에 도달해 자동 중지될 때 해당 이유와 저장 중 상태를 안내합니다. 유효한 저장 경로 및 정상 프로세스 종료를 모두 확인한 경우에만 저장 완료로 표시합니다. 중지 원인을 전달하지 않는 기존 helper는 일반 저장 안내를 사용합니다. 실패하거나 취소한 새 녹화는 기존 마지막 저장 영상을 대체하지 않으며, 폴더 열기와 경로 복사는 마지막으로 저장한 영상에 대한 동작입니다. 저장 한도는 실제 녹화 가능 시간 또는 성공을 보장하지 않습니다.

### 제어 센터와 설정

오른쪽 위 시계를 누르면 자주 쓰는 빠른 조작이 열립니다. 자세한 조정이 필요하면 제어 센터에서 **모든 설정**을 누르거나, 앱 보관함에서 `설정`을 검색해 같은 화면을 열 수 있습니다.

앱 검색에서 `설정: 화면 녹화`, `설정: 클립보드 기록`, `설정: 타이머 설정`, `설정: 소리 출력`, `설정: 소리 입력`, `설정: 앱별 음량`, `설정: 키보드 테스트`, `설정: 화면 켜 두기`를 입력하면 해당 항목으로 이동합니다. 영문 키워드도 지원합니다. 기능이 관측되지 않는 경우 관련 검색 결과를 숨기고, 클립보드·타이머·화면 켜 두기는 현재 상태에 맞는 제어에 초점을 둡니다. 검색 결과의 실행은 탐색과 초점 이동에 한정되며 기록 시작·녹화·타이머 시작·장치 전환·전원 정책 변경을 하지 않습니다. 검색어 또는 범위가 바뀌었거나 결과의 기능이 사라진 경우 오래된 결과를 실행하지 않습니다.

### 클립보드 기록과 세션 잠금

독립 세션의 클립보드 기록은 관측된 잠금·잠금 요청 진행·절전 준비·비활성 로그인에서 중지합니다. 고정 및 최근 기록, 검색과 미리보기, 자동 붙여넣기 허용을 함께 지우며 복귀해도 자동 시작하지 않습니다. 관리형 세션에서 수명주기 정보를 확인할 수 없으면 기록을 시작하지 않습니다. 기존 관리되지 않는 독립 세션은 관측값이 없을 때 기존 동작을 유지하며 Plasma의 기록 동작은 변경하지 않습니다. 기록 종료와 시작은 기존 감시 프로세스의 종료 확인을 따릅니다. 이미 시스템 클립보드에 복사한 값이나 다른 앱의 기록은 지우지 않으며, 외부 잠금의 관측 지연·이미 전달된 붙여넣기·메모리 물리 소거까지 보장하지 않습니다.

## 검증

    cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --target-dir build/standalone-rust
    node --test tests/test_standalone_logic.js
    python3 -B tests/test_window_state_feed.py
    python3 -B tests/test_standalone_start.py
    python3 -B tests/test_ci_coverage.py

실제 Hyprland에서 창 열기/닫기, 포커스 변경, 작업공간 이동, 모니터 연결,
compositor 종료/재시작 및 idle CPU를 검증해야 한다. 성능 수치는 실측 전에는
보장하지 않는다. 기존 Plasma에서 shell_smoke.py도 수행한다.

## 후속 순서

1. 창 활성화/닫기와 Windows 목록 연동 완료. 다음은 PairingPanel 및 작업공간 UI다.
2. grim/slurp 캡처 경로와 안전한 취소를 추가했다. 다음은 SessionBackend와 잠금화면/확인 시트 및 portal이다.
3. DeviceState/VolumeState에서 이벤트 기반 NetworkManager/BlueZ/UPower/PipeWire
   구독을 검증하고 bridge.py의 CLI 호출을 단계별로 제거한다.
4. SurfaceShadow.qml의 GPU 효과를 비교 측정하고 저사양 fallback을 유지한다.
5. 독립 세션 패키징: notification ownership, session lock, portal, fcitx5,
   display/rotation, XWayland, GTK/Qt theme 적용을 검증한다.
6. 다섯 후보의 실제 세션 검증 및 공통 기능 확대를 진행한다.

IPC 참고: https://wiki.hypr.land/ipc/ · https://niri-wm.github.io/niri/niri_ipc/

## 설치/회귀 확인

일반 설치 manifest에는 Python Phase 0 참조 파일 및 독립 QML 파일을 명시한다.
Rust 바이너리는 별도 빌드/설치 대상이며 Plasma 실행 시 필요하지 않다.

## Rust 시스템 서비스 (Phase 3)

--devices 옵션에서 별도 스레드의 Tokio 런타임과 zbus system bus 연결을 사용한다.
NetworkManager의 Wi-Fi 장치/연결, BlueZ의 어댑터와 페어링 기기, UPower의 표시 배터리
상태를 D-Bus 신호로 읽는다. 서비스를 강제로 실행하거나 무선 스캔·시크릿 조회를 하지 않는다.
실패/소유권 변경 시 해당 필드를 폐기한다. QML에서 성공한 Wi-Fi/Bluetooth 상태는 기존
CLI 주기 조회 대신 사용한다. 기기 변경 명령, 저장된 Wi-Fi 프로필 목록, 밝기 등은 아직
기존 helper 경로를 유지한다. PipeWire는 기존 Quickshell 네이티브 연동을 유지한다.
배터리 Rust 레코드는 독립 세션에서 상단바와 배터리 기반 그래픽 품질 전환의 우선 공급자로 사용한다. 레코드가 폐기되면 기존 UPower QML 경로로 대체하며, 명시적인 배터리 없음은 숨긴다. 경고는 공유 BatteryStatus에서 세션 단위로 관리한다. 잔량 20%/5%뿐 아니라 신뢰할 수 있는 방전 예상 시간이 10분/3분 이하일 때도 각각 부족/매우 부족 경고를 표시한다. 예상 시간은 현재 방전 상태의 유효한 관측값에만 적용하며, 충전 중이거나 값이 없으면 기존 잔량 경고를 유지한다. 잔량 경고는 25% 이상, 시간 경고는 15분 이상으로 회복되거나 전원을 연결하면 다시 준비되고, 관측값 유실만으로 반복 경고하지 않는다. 기존 중요 알림 경로를 사용하며 자동 절전이나 종료를 수행하지 않는다.

Rust 의존성은 Cargo.lock에 고정하며 CI는 cargo test --locked로 검사한다.

## Wayfire (우선 지원 대상)

Wayfire 0.9 이상에서 ipc 및 ipc-rules 플러그인이 필요하다. 기존 [core] plugins 목록을 보존하고 ipc를 앞에, ipc-rules를 추가한다. WAYFIRE_SOCKET 환경 변수로 감지한다. 길이 접두사 JSON IPC로 창 목록/출력/활성화/닫기와 이벤트 구독을 제공한다. 목록에 나타난 IPC 메서드만 capability로 노출한다. 작업공간 이동과 창 분할은 후속이다. 실제 Wayfire 구동 검증 필요.

참고: https://github.com/WayfireWM/wayfire/wiki/IPC-for-developers

## KWin (독립 세션 후보)

Plasma taskmanager 또는 plasmashell 대신 KWin의 org_kde_plasma_window_management Wayland 프로토콜로 창 목록, 상태, 활성화, 닫기를 제공하는 실험 어댑터를 추가했다. UUID는 문자열이며, 창 geometry를 Quickshell 출력 영역과 비교한다. KWin이 restricted global을 제공하지 않으면 fail-closed 상태로 유지한다. 실제 버전별 권한 등록과 세션 검증이 필요하다. 권한 검사를 끄지 않는다. KWin 캡처는 grim 호환을 전제로 하지 않으며 Spectacle이 설치돼 있으면 기존 Spectacle 경로를 사용한다. 독립 세션에서의 실제 캡처는 검증이 필요하다.

## 전용 컴포지터 (`compositor/`, 차기 주력 예정)

외부 컴포지터 5종 어댑터와 별도로, **차기적으로 마시멜로의 주력 컴포지터로 사용할 전용 Smithay 0.7 컴포지터 [`compositor/`](../compositor) (`marshmallow-compositor`)를 개발하고 있습니다.** 현재 0단계는 중첩(`winit`)·`headless` 모드로 동작하며 9개 번호 작업 공간, 좌우·4분할 스냅, 드래그 미리보기, `ext-session-lock-v1`을 지원합니다. 셸은 `MARSHMALLOW_COMPOSITOR=ext-toplevel` 모드(`ext-foreign-toplevel-list-v1` + `ext-workspace-v1` + `marshmallow-window-workspace-v1`)로 그 위에서 연결됩니다. 컴포지터만 GPL-3.0-or-later이고 셸·데몬은 MIT입니다. 구조·프로토콜·실행 방법·1~6단계 계획은 [COMPOSITOR.ko.md](COMPOSITOR.ko.md)에 있습니다.

## 후보 선택 정책

Rust를 강제하지 않는다. 공통 JSON Lines 계약과 capability를 지키면 Qt/C++ 보조 프로세스, KWin 스크립트 또는 compositor 플러그인도 가능하다. 기존 Hyprland/Niri 지원을 유지하며 KWin/Wayfire/Labwc를 비교한다. 기능 및 실측 기준은 docs/COMPOSITOR-EVALUATION.ko.md에 정의한다. 최종 후보는 실제 기기 검증 후 결정한다.

## Labwc

zwlr_foreign_toplevel_manager_v1 프로토콜로 창 목록, 앱 ID, 제목, 활성 상태, 닫기 및 출력 정보를 받는다. done 단위의 스냅샷만 노출하며 활성화는 Wayland seat가 하나일 때만 제공한다. 창 ID는 프로세스에서 단조 증가하며 연결 재시작 후 재사용하지 않는다. 작업공간 이동과 분할은 아직 없다. 실제 Labwc에서 검증해야 한다.

### KWin 제한 프로토콜 등록 (필요한 경우에만)

KWin 버전 및 정책에 따라 실행 파일의 절대 경로와 대응하는 XDG applications의 .desktop 항목을 요구할 수 있다. 관리자/사용자가 검토한 뒤 명시적으로 등록한다. 자동 등록, 권한 검사 비활성화, 다른 앱의 권한 사칭은 하지 않는다. 아래 템플릿의 Exec를 실제 canonical 실행 파일 경로로 교체한다 (공백이 있는 경로는 Desktop Entry 규격에 맞게 인용).

    [Desktop Entry]
    Type=Application
    Name=Marshmallow Window Backend
    Exec=/absolute/path/to/marshmallow-daemon --probe
    NoDisplay=true
    X-KDE-Wayland-Interfaces=org_kde_plasma_window_management;

이 항목은 권한을 강제로 보장하지 않는다. 등록 후 KWin이 해당 global을 제공하는지 --probe로 확인한다. 등록은 실험 전용이며 권한이 없는 환경에서 fail-closed 한다.

### 최소화/복원 계약
KWin/Labwc는 네이티브 상태 요청으로, Wayfire는 wm-actions/set-minimized가 실제 목록에 있을 때만 window-minimize를 제공한다. 도크에서 단일 활성 창을 다시 누르면 최소화하고, 여러 창은 계속 순환한다. 지원하지 않는 Hyprland/Niri에서는 창 이동을 최소화로 사칭하지 않는다. 실제 세션에서 동작과 애니메이션을 검증해야 한다.

최대화·전체화면 상태: KWin/Labwc native state, Hyprland의 fullscreen bitmask, Wayfire의 fullscreen 및 전체 tiled-edges를 읽는다. Niri와 알 수 없는 상태는 미지원으로 남긴다. 독립 모드의 도크와 상단바는 현재 활성 창과 출력이 확인될 때만 레이아웃을 변경한다. 비활성 작업공간에 대한 정확한 가시성 판정은 후속이다.

Wayfire list-methods의 실제 객체 응답(`{"methods":[...]}`)을 검증하는 소켓 회귀 테스트를 추가했다. KWin의 wl_output v4 이상에서 출력 이름 목록을 구독하며, 개별 창의 출력은 여전히 geometry 기반 추정이다.

창 배치 UI: KWin/Labwc는 최대화 및 전체화면 상태 요청, Wayfire는 wm-actions 및 grid 메서드가 확인될 때 최대화/복원, 좌우 절반 배치를 지원한다. 창 목록에서 선택된 창의 지원 동작만 표시한다. 좌우 절반은 각각의 창에 개별 요청하며 원자적인 두 창 배치는 아직 구현하지 않았다. Wayfire grid는 compositor 버전에 따라 메서드가 없을 수 있다.

창 배치 패널의 이전/다음 창 버튼은 창을 활성화하지 않고 대상을 선택한다. 독립 모드에서는 기존 KWin 전용 단축키 행을 숨기고 닫을 수 없는 창은 닫기 버튼 및 키보드/마우스 닫기 요청을 제한한다.

## 독립 세션 잠금

KWin에서는 이미 실행 중인 org.freedesktop.ScreenSaver 서비스의 D-Bus 고유 소유자와 PID를 확인하고 logind에서 현재 활성 로컬 로그인 세션에 속하는 경우만 사용한다. 고유 소유자에 직접 Lock/GetActive를 호출하며 절전 직전 소유자·세션·GetActive를 다시 확인한다. 사용자 systemd 서비스 등 세션 소속을 확인할 수 없는 잠금 서비스는 자동 사용하지 않는다(지원되는 세션에서 명시적으로 swaylock 선택 가능). 이는 관측 기반 확인이며 마지막 확인과 절전 사이의 경합을 원자적으로 막지는 못한다. Wayfire/Labwc/Hyprland/Niri는 swaylock이 설치돼 있으면 일반 잠금에서 --daemonize로 잠금을 요청한다(ext-session-lock-v1 실제 지원 필요). MARSHMALLOW_LOCKER=swaylock으로 명시 선택 가능하나 세션에서 반드시 테스트한다. 임의 명령 문자열, 입력만 가리는 가짜 QML 덮개, 자동 로그아웃/재부팅/종료를 제공하지 않는다. 셸이 직접 그리는 잠금 화면은 compositor의 ext-session-lock-v1을 쓰는 아래의 선택 기능뿐이다. 잠금은 실제 장치에서 외부 화면/절전 복귀/PAM 인증까지 검증해야 하며 capability는 설치 가능성만 의미한다.

KWin 독립 세션에서 기존 PairingPanel을 재활용한다. KWin Scripting D-Bus 및 dbus-python/PyGObject 의존성이 확인된 경우만 두 창 나란히 UI를 제공한다. KWin 버전별 출력/데스크톱 API, 창 크기 승인, 복원/rollback 경로의 실제 검증이 필요하다. 기존 KDE 단축키 호출은 독립 모드에서 계속 차단한다.

## 그림자 렌더러 실험

기본 Canvas 캐시를 유지한다. MARSHMALLOW_GPU_SHADOWS=1로 시작하면 Canvas 대신 Qt Quick scene graph의 9개 둥근 gradient Rectangle을 사용한다. 패딩·elevation·색·강도 계약은 동일하고 별도 텍스처 업로드 없이 geometry로 표현한다. GPU 실제 성능 및 시각적 동등성은 아직 측정하지 않았으며 소프트웨어 렌더링 환경에서는 기본값을 권장한다.

완료된 전역 제스처를 받을 공통 IPC와 standalone/gesture.sh를 추가했다. 입력을 직접 수집하지 않으며, 실제 컴포지터 설정과 터치 기기 검증이 필요하다. 기존 셸 내부 제스처는 변경하지 않는다.

독립 로그인 실험용 프로필 생성과 수동 등록은 [SESSION-PROFILES.ko.md](SESSION-PROFILES.ko.md)를 참고한다. 다섯 후보를 서로 다른 XDG_CONFIG_HOME으로 생성하며, 생성 단계에서는 실행·설치하지 않는다.

데몬 프로세스가 종료되거나 최초 응답/작업 ACK가 타임아웃되면 QML은 상태를 비우고 제한된 지수 backoff로 재실행한다. 이전 창 작업은 재전송하지 않는다. ACK는 요청 수와 전달 수를 검증하고 부분 성공을 구분한다. 비정상 device 레코드는 해당 서비스의 상태만 비운다. 실제 Quickshell 프로세스 복구는 추가 실기기 검증 대상이다.

시스템 서비스는 D-Bus unique owner로 직접 조회하여 이름 재할당 시 자동 활성화 경합을 피한다. 소유권 변경 시 이전 상태를 즉시 무효화하며, 일시 오류에만 2~30초 backoff 재조회한다. 서비스가 없거나 정상 상태에서는 주기적 조회를 하지 않는다. 실제 NetworkManager/BlueZ/UPower 재시작 검증은 필요하다.

독립 grim 캡처의 '이 화면'은 패널이 열린 출력 이름을 사용자 요청 시점에 고정한다. 지연 중 활성 창이 다른 출력으로 이동해도 캡처 범위를 바꾸지 않는다. 출력이 확인되지 않으면 시작 전 거절한다. KWin Spectacle은 기존 --current 의미를 유지한다. Rust 창 요청이 진행 중이면 캡처는 셸 표면 준비 단계에서 기다린다.

Niri 레이아웃/urgency/focus timestamp와 Wayfire geometry 이벤트는 현재 공통 스냅샷에 포함되지 않으므로 전체 조회를 유발하지 않는다. 창 열기/닫기/포커스/출력 및 상태 이벤트는 계속 처리한다. 실제 CPU 감소량은 측정해야 한다.

### Native radio control (daemon protocol)
The resident system-bus thread accepts bounded, typed device-action requests for Wi-Fi and single-adapter Bluetooth on/off only. It uses the existing owner, validates hardware, confirms the resulting state and publishes a fresh device record before acknowledgement. It never retries writes, invokes CLI on failure, or escalates privileges. Multi-adapter BlueZ does not advertise native control. A request expires after eight seconds; a timeout does not prove the system service did not apply a change.

독립 UI는 최신 device 레코드의 radioControl capability가 있는 경우만 native 무선 제어를 사용한다. 장치 쓰기 lease는 모든 화면에서 공유하며 진행 중 다른 장치 쓰기를 대기시킨다. compositor 연결 끊김은 별도의 radio ACK를 무효화하지 않는다. 네이티브 작업 전달 이후 실패에는 기존 CLI fallback을 호출하지 않는다. 미지원/이전 daemon에서는 기존 bridge 경로를 유지한다.

무선 제어 CI에는 새 private dbus-daemon을 시작하는 모의 NetworkManager 왕복 테스트를 포함한다. 실제 사용자 system bus나 하드웨어를 건드리지 않는다. 차단/거부/만료/이미 적용된 상태 및 소프트웨어 스위치와 하드웨어 상태의 차이를 검증한다.

저장된 Wi-Fi 프로필 활성화 및 페어링된 BlueZ 장치 연결/해제를 native D-Bus로 수행한다. 중복 이름/주소는 거절하며, GetSecrets를 수행하지 않는다. 새 블루투스 기기 페어링은 아래 별도 작업자가 맡는다. 신규 연결 저장은 아래의 암호 Wi-Fi 연결과 숨겨진 Wi-Fi 연결뿐이다. UI는 connectionControl capability를 확인한다. 실제 활성화 상태를 확인하고 실패 시 CLI로 자동 재시도하지 않는다. Wi-Fi 프로필 목록은 현재 기존 bridge를 유지한다. 다중 Wi-Fi 환경에서 다른 연결이 대표 상태가 되면 보수적으로 미확인 처리한다.

독립 모드의 밝기 조회는 sysfs의 backlight metadata를 직접 읽고 firmware/platform/raw 우선순위를 적용한다. logind Session.SetBrightness는 호출 프로세스의 세션에만 요청하며 5% 하한과 실제 커널 값 확인을 유지한다. 권한 거절/미확인 후 다른 도구로 재실행하지 않는다. sysfs가 없을 때 기존 brightnessctl 경로를 유지한다. 데몬의 백라이트 요청도 같은 logind 경로를 쓰며, 0보다 큰 밝기 요청은 반올림 결과가 0이어도 원시값 1 이상으로 보내 단계가 적은 패널(max_brightness 7~15 등)에서 작은 값이 화면을 끄지 않게 한다. 명시적인 0은 그대로 전달한다. Plasma의 DND 조회는 독립 모드에서 제거했다.

최신 power-profiles-daemon의 org.freedesktop.UPower.PowerProfiles를 이벤트 기반으로 조회하고 실제 제공된 전원 모드(절전/균형/성능)만 제어 센터에 표시한다. 설정 요청 후 ActiveProfile을 확인한다. 이전 net.hadess 전용 버전에서는 전원 모드 UI를 표시하지 않는다. 시스템의 권한 정책을 유지한다.

관리형 실험 로그인 프로필은 private session supervisor를 통해 로그아웃을 요청할 수 있다. 기존 compositor 세션에 붙여 실행하면 로그아웃 기능이 없다. 명시적으로 저장 경고를 확인해야 하며 전체 시스템 전원 종료 및 재부팅은 여전히 차단한다.

독립 모드의 PipeWire 상태/추적기는 출력별 인스턴스 대신 공통 인스턴스를 우선 사용한다. 볼륨과 음소거 요청은 native QML audio 속성으로 전달하고 같은 sink의 관측값을 제한 시간 동안 확인한다(서버의 별도 ACK는 아니다). 요청 후 CLI 재시도는 없다. BlueZ 목록이 살아 있으면 bt-list는 새 프로세스를 시작하지 않으며, Wi-Fi 이벤트가 살아 있으면 idle glance Python 호출을 생략한다. 전체 조회에서는 live sound의 wpctl 호출도 생략한다. 실제 CPU/메모리 절감량은 아직 측정 전이다.

#### 저장되지 않은 암호 Wi-Fi 연결

제어 센터의 **주변 Wi-Fi 찾기** 결과에서 저장된 프로필이 없는 개인용 보안(WPA/WPA2/WPA3-Personal) 네트워크를 누르면, 독립 세션에서는 KDE 설정으로 넘기지 않고 목록 아래에 암호 입력 칸을 연다. 입력은 가려서 표시하고 **보기/숨김**으로 바꿀 수 있으며, Enter는 연결, Escape는 취소(누른 네트워크 행으로 포커스 복귀)이다. 8~63바이트(또는 64자리 16진수 PSK)가 아니면 보내지 않고 이유를 표시한다. 같은 이름의 저장된 프로필이 있으면 암호를 묻지 않고 저장된 프로필을 이름으로 활성화한다. 회사·학교용(802.1X), WEP, OWE 등은 "이 보안 방식은 아직 지원하지 않습니다"라고 알리고 연결을 시도하지 않는다. 데몬이 network 레코드에 `joinControl`을 광고하지 않으면(이전 데몬) 행은 기존처럼 비활성화되고, Plasma 경로는 변경하지 않는다.

- 전달 경로: QML의 `joinSecureWifi` → `StandaloneWindowMonitor.sendWifiJoin` → 데몬 stdin의 `device-action` `wifi-join-secure` 한 줄. 암호는 ActionQueue, 명령 인자, pending 설정, ACK·device 레코드, 진단, 로그 어디에도 들어가지 않는다. 쉘이 바쁘면 대기열에 넣지 않고 거절한다. 데몬은 읽은 줄 버퍼를 즉시 0으로 덮고, 요청의 Debug 출력에서 암호를 가리며, 요청 객체가 사라질 때 암호 바이트를 지운다(Rust/JSON 파서 내부 사본까지 보장하지는 않는다).
- 연결: 데몬은 BSSID와 SSID가 모두 일치하는 AP를 NetworkManager에서 다시 찾고, AP의 WpaFlags/RsnFlags로 `wpa-psk`(PSK, WPA2/WPA3 전환 모드 포함) 또는 `sae`(WPA3 전용)를 정한다. 같은 SSID나 이름의 Wi-Fi 프로필이 이미 있으면 새로 만들지 않는다(`profile-exists`). 장치 StateChanged를 먼저 구독한 뒤 `AddAndActivateConnection`을 한 번 호출한다. 암호는 NetworkManager가 프로필과 함께 저장하며(psk-flags 0), Marshmallow는 어디에도 쓰지 않는다. 새 프로필의 자동 연결은 NetworkManager 기본값(켜짐)을 따른다 — 암호를 직접 입력해 저장한 네트워크는 다시 자동 연결되는 것이 일반적인 기대이기 때문이며, 암호 없는 네트워크 연결이 자동 연결을 끄는 것과는 다르다.
- 결과: 성공은 활성 연결 State가 activated이고 그 연결이 방금 만든 프로필이며 갱신된 Wi-Fi 이름이 일치할 때만이다. 장치가 FAILED로 바뀌면 사유로 `wrong-password`(NO_SECRETS·SUPPLICANT_DISCONNECT), `auth-timeout`(SUPPLICANT_TIMEOUT), 그 밖은 `join-failed`를 보고한다. 전체 요청은 45초이며 활성화는 그중 35초까지 기다린다(`timeout`). 실패·시간 초과이거나 activated된 연결이 방금 만든 프로필이 아니면 그 프로필을 삭제한다(활성화는 확인됐지만 갱신된 이름만 다른 `unconfirmed`는 연결을 유지한다). 응답이 유실된 경우에는 시작 전에 없던 같은 네트워크 프로필만 찾아 지운다. 삭제하지 못하면 `cleanup-failed`로 따로 알린다. 자동 재시도는 없다. 잘못된 암호·시간 초과는 입력 칸을 유지해 사용자가 직접 다시 시도할 수 있고, 다른 결과는 칸을 닫고 이유를 표시한다.
- 검증: `wifi_join_tests.rs`의 private dbus-daemon 모의 NetworkManager로 성공, SAE 선택, 저장된 프로필 거절, 잘못된 암호 후 프로필 삭제, 사유 fallback, 삭제 실패, 거부, 미지원 보안, BSSID/이름 불일치, 시간 초과 후 삭제, 그리고 게시되는 레코드·ACK·Debug 출력에 암호가 없음을 확인한다. 실제 AP·드라이버·wpa_supplicant에서 잘못된 암호가 어떤 사유로 보고되는지, SAE 전용 AP 연결은 실기기에서 확인이 필요하다.

#### 숨겨진 Wi-Fi 연결

이름(SSID)을 알리지 않는 숨겨진 네트워크는 검색 목록에 나오지 않으므로, **주변 Wi-Fi 찾기** 결과 아래의 **숨겨진 네트워크에 연결**에서 직접 이름을 입력한다. 데몬이 network 레코드에 `hiddenJoinControl`을 광고할 때만 보이며(이전 데몬·Plasma 경로는 변경 없음), 폼은 네트워크 이름, 보안 방식(**개인용 암호** = WPA·WPA2·WPA3 개인용, **WPA3 전용**, **암호 없음**), 필요할 때의 암호 칸으로 이루어진다. 이름은 UTF-8 1~32바이트이고 제어 문자가 없어야 하며, 앞뒤 공백도 이름의 일부로 그대로 보낸다. 암호 규칙·보기/숨김·Enter/Escape·포커스 복귀는 위의 암호 Wi-Fi 연결과 같고, "암호 없음"을 고르면 입력했던 암호를 지운다. 회사·학교용(802.1X), WEP, OWE는 지원하지 않는다.

- 전달 경로: QML의 `joinHiddenWifi` → `StandaloneWindowMonitor.sendWifiHiddenJoin` → 데몬 stdin의 `device-action` `wifi-join-hidden` 한 줄(`{name, security}`, 개인용·WPA3는 `password` 추가). 셸이 보내는 `security` 값은 `open`, `personal`, `wpa3`다. 데몬은 PSK만 쓰는 `wpa-psk`와 WPA3 전용인 `sae`도 받는다. 개방망에 암호를 넣거나 보안망에 암호가 없거나 SAE에 64자리 16진수 PSK를 넣으면 `invalid-action`으로 거절한다. pending 설정에는 이름과 보안 방식만 남고, 암호 처리 규칙은 위와 같다.
- 연결: Wi-Fi 장치가 정확히 하나일 때만 진행한다(없음 `no-device`, 여럿 `ambiguous-device`). 같은 SSID나 이름의 저장된 프로필이 있으면 만들지 않고 저장된 목록으로 안내한다(`profile-exists`). NetworkManager가 이미 같은 이름의 AP를 보고 있으면 그 AP의 보안 플래그가 선택과 맞아야 하며(다르면 `security-mismatch`, 기업용·WEP·OWE는 `unsupported-security`), 개인용 선택에는 기존 규칙(PSK·전환 모드는 `wpa-psk`, WPA3 전용 AP는 `sae`)을 적용한다. 보이는 AP가 없으면 개인용은 `wpa-psk`, WPA3 전용은 `sae`, 암호 없음은 보안 설정 없이 보낸다. 프로필은 `802-11-wireless.hidden=true`로 만들고, 특정 AP 대신 `/`를 넘겨 NetworkManager가 그 이름으로 직접 탐색하게 한다. 암호 없는 숨겨진 네트워크는 주변 개방망 연결과 같이 자동 연결을 끈다.
- 결과: 성공 판정, 45초/35초 시간 제한, 실패·시간 초과 시 방금 만든 UUID의 프로필만 지우는 정리, `cleanup-failed`는 위와 같다. 장치 실패 사유 SSID_NOT_FOUND(53)는 `not-found`("이 이름의 네트워크를 찾지 못했습니다. 이름과 보안 방식을 확인하세요.")로 보고한다(검색한 네트워크 연결에서도 같은 코드를 쓴다). 잘못된 암호·인증 시간 초과·시간 초과·찾지 못함·보안 불일치·연결 실패는 폼을 유지해 사용자가 직접 고쳐 다시 시도하게 하고, 다른 결과는 폼을 닫고 이유를 표시한다. 자동 재시도는 없다.
- 검증: `wifi_join_tests.rs`의 private dbus-daemon 모의 NetworkManager로 hidden 플래그·key-mgmt(`wpa-psk`/`sae`/없음)·자동 연결 끔, 저장된 프로필·보안 불일치·미지원 보안·장치 여러 개 거절, 찾지 못함/잘못된 암호/시간 초과 후 자기 프로필만 삭제, 동시에 생긴 같은 이름 프로필 보존, 요청 형식(이름 바이트·보안 값·암호 유무) 검증을 확인한다. QML·JS·모니터 테스트는 폼 검증·키보드 동작·요청 형식을 검사한다. 실제 숨겨진 AP·드라이버에서 SSID_NOT_FOUND와 잘못된 암호가 어떤 사유로 보고되는지, 숨겨진 SAE 전용 AP 연결은 실기기에서 확인이 필요하다.

#### Wi-Fi 장치별 연결 상태와 임시 핫스팟

데몬은 NetworkManager D-Bus로 장치별 연결 상태를 읽고 임시 핫스팟을 관리한다. 제어 센터의 [인터넷 연결 문제 안내](#인터넷-연결-문제-안내)는 호스트 전체의 상태를 사용한다. [제어 센터 핫스팟](#wi-fi-핫스팟)은 고정 UUID 프로필을 재사용하며 아래 `wifi-hotspot` 명령과는 별개다.

- 연결 상태: `marshmallow-daemon --helper wifi-connectivity` → `{"wifi":이름|null,"connectivity":"full"|"portal"|"limited"|"none"|"unknown","scope":"device"|"host"|null,"loginRequired":bool}`. 연결된 Wi-Fi 장치의 `Ip4Connectivity`/`Ip6Connectivity`(NetworkManager 1.16 이상) 중 나은 값을 쓰고, 알 수 없으면 호스트 전체 `Connectivity`로 대신하며 `scope`로 구분한다. NetworkManager가 이미 가진 값을 읽기만 하고 새 검사·외부 요청·포털 주소 조회·브라우저 열기는 하지 않는다(명시적 검사는 기존 `network-connectivity-check`). `loginRequired`가 참이면 로그인이 필요하다. 이 장치별 값을 셸 안내에 연결하는 작업은 남아 있다. 오류: `wifi-connectivity-unavailable`.
- 핫스팟 상태: `--helper wifi-hotspot` → `{"wifi","enabled","supported","active","managed","ssid","device","disconnectsWifi","currentWifi","clients"}`. `supported`는 Wi-Fi 장치의 WirelessCapabilities AP 비트(0x40)로 판단한다. 시작할 장치는 AP 가능 장치 중 다른 연결이 없는 것을 우선하며, 그 장치가 현재 Wi-Fi를 쓰고 있으면 `disconnectsWifi:true`와 `currentWifi`로 알린다(단일 무선 장치에서는 핫스팟이 현재 Wi-Fi 연결을 대신한다). `clients`는 NetworkManager가 접속 기기 수를 제공하지 않아 항상 `null`이다.
- 시작: `--helper wifi-hotspot start --confirm [--ssid 이름] [--password-stdin]`. `--confirm` 없이는 요청 자체를 받지 않는다(종료 코드 2). 호출자는 먼저 상태를 읽어 `disconnectsWifi`를 경고한 뒤에만 `--confirm`을 붙인다. 기본 이름은 `Marshmallow-<호스트 이름의 영문·숫자·->`(최대 32바이트). 암호는 명령 인자로 받지 않는다. `--password-stdin`이면 stdin 한 줄(영문·숫자·기호 8~63자)을 읽고 응답에 되돌려 주지 않는다. 없으면 `xxxx-xxxx-xxxx` 형식(혼동되는 0/o/1/l/i 제외, 약 59비트)으로 만들어 성공 응답의 `password`로 한 번만 돌려준다. WPA2-Personal(RSN/CCMP), `ipv4.method=shared`, `ipv6.method=ignore`, 대역 자동, 자동 연결 끔 프로필을 `AddAndActivateConnection2`의 `persist: volatile`로 추가하므로 핫스팟이 꺼지면 NetworkManager가 프로필과 암호를 지운다. Marshmallow는 암호를 로그·파일·명령 인자에 남기지 않는다. 활성화(최대 30초)를 확인한 뒤 성공으로 답하고, 실패·시간 초과면 이 시도의 UUID로 만든 활성 연결만 비활성화한다.
- 중단: `--helper wifi-hotspot stop`. id가 `Marshmallow Hotspot`인 AP 모드 연결만 비활성화하고 꺼진 것을 확인한다. 다른 프로그램이 켠 핫스팟은 끄지 않는다(`hotspot-not-managed`). 켜진 것이 없으면 현재 상태로 성공한다.
- 핫스팟 오류: `hotspot-unavailable`, `wifi-unavailable`, `hotspot-unsupported`, `wifi-off`, `hotspot-active`, `hotspot-password`, `hotspot-failed`, `hotspot-sharing-failed`(SHARED_START_FAILED·SHARED_FAILED, dnsmasq·방화벽 확인), `hotspot-unconfirmed`, `hotspot-not-managed`, `hotspot-stop-failed`. 상태를 읽을 수 있으면 `value`에 함께 담는다.
- 기업망(802.1X: PEAP/TTLS·MSCHAPv2, CA 인증서, 익명 ID, 도메인 접미사)은 이번 범위에서 제외했다. 사용자 이름과 암호 두 비밀값, CA 인증서 경로 검증, CA 없는 연결의 명시적 동의 흐름이 필요해 기존 단일 암호 경로에 깔끔하게 맞지 않는다. CA 검증을 조용히 끄는 경로는 만들지 않는다.
- 검증: 순수 함수(요청 파싱, SSID·암호 검증, 암호 생성, 장치 선택·상태 응답, 사유 매핑)는 `wifi_hotspot_tests.rs`, `wifi_portal_tests.rs`, `wifi_join_tests.rs`의 단위 테스트, 잘못된 인자는 `shell_helpers_tests.rs`, 숨김 연결 흐름은 `wifi_join_tests.rs`의 private dbus-daemon 테스트(`--ignored`)로 확인한다. 실제 AP 모드 드라이버, dnsmasq 공유, 숨김 SSID 탐색, 장치별 연결성 값은 실기기 확인이 필요하다.

격리된 D-Bus 회귀 테스트를 저장된 Wi-Fi 연결, 페어링된 BlueZ 기기 및 전원 프로필까지 확대했다. 실제 서비스 대신 메모리의 fixture만 변경하며 중복 대상/미등록 기기/미지원 전원 프로필은 호출하지 않는지 검증한다.

### 새 블루투스 기기 찾기·페어링

독립 세션 제어 센터의 블루투스 목록에 "새 기기 찾기"가 있다. 데몬(`bt_pairing.rs`)이 bluetooth device 레코드에 `pairingControl`(어댑터가 정확히 하나이고 BlueZ AgentManager1이 있음)을 보고할 때만 보인다. Plasma 세션과 이전 데몬은 바뀌지 않으며 기존 `kcm_bluetooth` 경로를 유지한다. Quickshell.Bluetooth 모듈은 페어링 agent(숫자 확인·표시)를 제공하지 않아 사용하지 않는다.

- 별도 스레드·별도 system bus 연결·별도 요청 큐(`bt-pairing-action`)를 쓴다. 페어링이 진행되는 동안에도 숫자 확인 응답과 취소가 바로 전달되고, 창·무선 요청을 막지 않는다. 첫 요청 전에는 system bus에 연결하지 않는다.
- 검색: 사용자가 누를 때만 켜진 단일 어댑터에서 `StartDiscovery`를 호출한다. 어댑터를 켜지 않는다(꺼져 있으면 거절). 30초 뒤, "찾기 멈추기", 페어링 시작 전, 목록·제어 센터를 닫을 때(그 화면이 시작한 경우) `StopDiscovery`로 멈춘다. 프로세스가 끝나면 BlueZ가 연결 종료와 함께 검색 세션을 정리한다.
- 목록: 페어링되지 않았고, 차단되지 않았고, 실제 이름(`Name`, 주소 모양 제외)이 있으며, 이번 검색 중 RSSI로 관측된 기기만 최대 24개 표시한다. 이름 없는 주소뿐인 기기와 이전 검색의 캐시 기기는 숨긴다. 종류(오디오·키보드·마우스·게임패드·휴대폰·컴퓨터)와 신호(강함·보통·약함)는 BlueZ가 알려 줄 때만 표시한다.
- 페어링: 목록에 있던 기기를 누르면 그 기기 하나에 대해서만 `org.bluez.Agent1`(DisplayYesNo)을 등록하고 `Device1.Pair`를 호출한다. agent는 BlueZ 고유 소유자가 보낸, 대상 기기에 대한 요청에만 답한다. 숫자 확인은 "두 기기에 같은 숫자가 보이나요?"와 6자리 숫자, "취소"/"같은 숫자예요"로 묻고 30초 안에 답이 없으면 거절한다(키보드 포커스는 취소에 먼저 놓인다). 키보드는 입력할 숫자를 표시한다. 이 셸에서 PIN을 입력하는 구형 방식은 지원하지 않는다. 페어링이 끝나면 agent를 해제하고 `Trusted=true`, `Connect`를 차례로 호출한 뒤 BlueZ의 Paired·Trusted·Connected를 다시 읽어 결과를 보고한다(연결만 실패하면 "페어링했지만 연결하지 못했습니다"). 실패 이유는 거절·시간 초과(60초)·이미 페어링됨·취소로 나누어 보여 준다. 자동 재시도는 없다.
- 기기 지우기: 페어링된 기기 줄의 지우기 버튼은 확인 카드(취소에 포커스)를 거쳐 `Adapter1.RemoveDevice`를 호출하고, 객체가 사라졌는지 확인한다. 페어링된 기기만 대상이 된다.

검증 범위: Rust는 새 private dbus-daemon 위의 메모리 BlueZ fixture(Adapter1·Device1·AgentManager1, fixture가 agent에 숫자 확인/표시를 다시 호출)로 검색 시간 제한, 잡음 숨김, 확인·거절·취소·시간 초과·이미 존재·숫자 표시, trust+connect, 지우기를 검사한다(`private_bus_` 테스트, `--ignored`). QML·JS·모니터 테스트는 상태별 화면과 요청 형식을 검사한다. 실제 BlueZ·어댑터·헤드셋/키보드와의 페어링, 실제 BlueZ의 오류 이름과 시간 동작은 실기기에서 아직 확인하지 않았다.

### Plasma 전용 helper 경계

명시적 독립 모드에서는 bridge.py가 창 목록·활성화·닫기, KDE 홈/단축키, 시스템 설정, Plasma 알림 소유권 전환과 plasmanotifyrc 변경을 직접 호출해도 거절한다. KWin 독립 모드에도 같은 경계가 적용되며, 창 제어는 Rust 어댑터를 사용한다. KWin 자체의 선택형 창 배치, ScreenSaver, Spectacle 지원은 유지한다.

환경 점검은 독립 모드에 불필요한 Plasma 설정 명령·알림 소유권·단축키를 검사하지 않는다. 일반 Wayland 후보는 swaylock과 grim/slurp를 확인하며 KWin의 기본 잠금은 기존 ScreenSaver 서비스, 명시적인 swaylock 선택은 해당 명령을 점검한다. 다음처럼 현재 독립 세션에서 점검할 수 있다 (KWin 이외 후보는 실제 backend 이름으로 바꾼다).

    MARSHMALLOW_STANDALONE=1 MARSHMALLOW_COMPOSITOR=niri sh companion-shell/start.sh --doctor

독립 사진 색 추천과 배경 사진 선택에는 선택형 Zenity를 사용한다. 사진 색 추출에는 Pillow도 필요하다. Plasma의 KDialog 경로는 유지하며, 독립 실행 실패 알림은 notify-send 또는 stderr를 사용한다. 실제 비-Plasma Wayland에서 파일 선택 창의 포커스 및 창 배치는 별도 검증해야 한다.

### swaylock 잠금 후 절전

절전 트랜잭션에서는 swaylock의 `--ready-fd`에 개행이 기록될 때까지 최대 8초 기다리고 직접 시작한 foreground 프로세스를 유지한다. 세션·절전 권한을 다시 검사한 뒤 그 프로세스가 살아 있을 때만 Suspend를 요청한다. 준비 신호가 없거나 지원되지 않는 구버전, 잘못된 신호, 조기 종료, 세션 변경은 절전을 거절한다. 사용자 config의 daemonize나 ready-fd 설정이 프로세스 추적을 깨뜨리지 않도록 이 트랜잭션에서만 `--config /dev/null`과 셸의 잠금 색을 사용한다. 일반 잠금의 설정은 변경하지 않는다. 실패해도 잠금이 이미 완료됐을 수 있으므로 잠금 프로세스를 강제 종료하지 않는다. 이 방식은 마지막 프로세스 생존 확인과 시스템 절전 사이를 원자적으로 보장하지 않으며, 실제 compositor의 잠금/절전 복귀는 실기기 검증이 필요하다.

참고: https://man.archlinux.org/man/swaylock.1

### 마시멜로 잠금 화면 (선택)

Plasma의 `org.marshmallow.lockscreen` 디자인(팔레트 그림, 시계·날짜, 날씨 한 줄, 가로·세로 구성)을 독립 세션에서 직접 그리는 잠금 화면이다. 기본값은 계속 swaylock이며, 사용자가 **바탕화면 설정 → 잠금 화면**에서 ‘마시멜로 잠금 화면’을 고를 때만 켜진다(`lockProvider` 설정, `swaylock`/`native`). 같은 화면의 미리 보기 카드와 ‘크게 미리 보기’ 창은 잠그지 않는 일반 창이며, 거기서 입력한 내용은 확인하거나 저장하지 않는다. 켜기 전에 미리 보기로 확인하고, 처음 쓸 때는 아래 복구 방법을 준비한다.

구성: `standalone/LockScreen.qml`(Quickshell `WlSessionLock`·`WlSessionLockSurface`와 `PamContext`), `LockScreenController.qml`(판단 로직, 테스트 대역으로 검사), `LockSurface.qml`(출력마다 한 장, 미리 보기와 공용), `LockRouter.qml`(요청 경로 선택), `LockScreenSettings.qml`, `lock_capability.py`(읽기 전용 확인).

사용 조건(하나라도 없으면 ‘사용할 수 없음’으로 표시하고 swaylock 경로를 그대로 쓴다):

- compositor가 ext-session-lock-v1을 광고한다(`lock_capability.py`가 Wayland registry만 읽어 확인한다). KWin에서는 제공하지 않는다.
- Quickshell의 `Quickshell.Wayland` 세션 잠금과 `Quickshell.Services.Pam` 모듈을 불러올 수 있다. 불러오지 못하면 Loader가 실패하고 잠금 요청은 swaylock으로 간다.
- 시스템의 `/etc/pam.d/swaylock` 또는 `/etc/pam.d/login`이 읽을 수 있는 파일로 있다. 이 순서로 고른다. swaylock 패키지의 정책(배포판에서 보통 `auth include login`)을 먼저 쓰고, 없으면 Quickshell의 기본값이기도 한 `login`을 쓴다. 저장소는 PAM 정책 파일을 배포하지 않고 `/etc`에 쓰지 않는다. `PamContext.configDirectory`는 `/etc/pam.d`로 고정한다(Linux-PAM은 지정한 디렉터리 안에서만 `include`를 찾으므로 저장소의 자체 파일은 배포판 정책을 따를 수 없다). PamContext는 별도 하위 프로세스에서 `pam_authenticate`만 호출한다. `pam_faillock` 같은 배포판 정책의 잠금·지연은 그대로 적용된다.

안전 규칙:

- 잠금 요청만으로는 잠겼다고 보지 않는다. compositor가 확인한 `WlSessionLock.secure`만 ‘잠김’(`secure`)이다. 요청 중은 `pending`, 그 밖은 `unlocked`/`unavailable`이다.
- 잠금 해제는 PAM 성공(`PamResult.Success`)과 logind의 이 세션 Unlock 신호(`loginctl unlock-session`)에서만 일어난다. 틀린 비밀번호, `MaxTries`, PAM 오류, 알 수 없는 결과, 모듈 예외, 응답 없음(60초) 모두 잠금을 유지한다. 세 번째 실패부터 2초에서 시작해 두 배씩, 최대 30초 동안 입력을 기다리게 한다.
- 비밀번호는 입력란에만 있다가 PAM이 물을 때 `respond()`로 넘기고 같은 단계에서 입력란을 비운다. 다른 속성에 복사하거나 로그·파일에 남기지 않는다(JS 문자열의 메모리 해제 시점은 엔진이 정하므로 즉시 덮어쓰기는 보장하지 않는다).
- 잠금 화면에는 시계·날짜·날씨 요약·사용자 이름만 표시한다. 알림, 미디어 제목, 창 제목은 잠금 표면에 전달하지 않는다.
- ext-session-lock에서는 화면을 잠그고 유지하는 주체가 compositor다. 셸 프로세스가 죽거나 QML 오류로 잠금 표면이 깨져도 화면은 잠긴 채(빈 화면일 수 있음)로 남고 풀리지 않는다. Quickshell도 잠금 객체가 해제 없이 사라지면 잠금을 유지한다.
- compositor가 잠금을 거절하면(지원 없음, 다른 잠금 도구가 이미 잠금) 해제로 보지 않고, 사용자가 요청한 잠금은 기존 swaylock 명령으로 다시 시도한다.

요청 경로: 제어 센터의 잠금·절전, Super+Shift+L(`lockScreen` IPC), logind의 Lock 신호(`loginctl lock-session`)가 모두 `LockRouter`를 거친다. 마시멜로 잠금이 선택되고 사용 가능할 때만 이를 쓰고, 그 밖의 경우 기존 bridge(swaylock) 경로를 바꾸지 않고 쓴다. 절전은 잠금이 `secure`가 된 뒤에만 `bridge.py session suspend-locked`를 호출하며, bridge는 관리 세션·절전 권한을 다시 확인하고 Suspend 직전에 `qs ipc ... call marshmallow lockState`가 `secure`인지 두 번 확인한다. 8초 안에 확인되지 않으면 절전하지 않고 잠금 요청은 그대로 둔다. 셸 IPC에는 `lockState`, `lockForSleep`만 있으며 잠금 해제 IPC는 없다.

외부 절전 요청 전 잠금(`--sleep-guard`, `sleep_guard.py`)은 먼저 `lockForSleep`을 호출해 마시멜로 잠금이 선택돼 있으면 3초 예산 안에서 `lockState`가 `secure`가 될 때까지 기다린다. 선택돼 있지 않거나 셸이 응답하지 않으면 기존 swaylock 경로를 그대로 쓴다. 대기 중인 마시멜로 잠금과 swaylock을 동시에 시작하지 않는다. Rust 실험 감시기(`--native-sleep-guard`)는 아직 swaylock만 사용한다. 마시멜로 잠금이 이미 잠근 상태라면 compositor가 두 번째 잠금을 거절하므로 그 감시기는 `lock-unconfirmed`를 기록하지만 화면은 잠긴 채다.

#### 문제가 생겼을 때 복구

1. Ctrl+Alt+F3 등으로 다른 TTY에 같은 사용자로 로그인한다.
2. `loginctl list-sessions`로 그래픽 세션 ID를 확인하고 `loginctl unlock-session <ID>`를 실행한다. 셸과 Rust 데몬이 살아 있으면 logind의 Unlock 신호를 받아 마시멜로 잠금을 해제한다(신호는 고정한 logind 소유자의 이 세션 객체에서 온 것만 받는다). KDE·GNOME 잠금 화면과 같은 방식이며, 같은 사용자 권한의 프로그램도 이 방법으로 해제할 수 있다는 점은 그 잠금 화면들과 같다.
3. 셸이 이미 죽어 잠금 표면이 없다면 Unlock 신호를 받을 주체가 없다. compositor가 새 잠금 클라이언트를 허용하는 경우(`marshmallow-compositor`는 원래 잠금 클라이언트가 끝난 뒤에만 허용한다) 그 Wayland 디스플레이에 swaylock을 실행해(`WAYLAND_DISPLAY=wayland-1 swaylock`, 이름은 `ls $XDG_RUNTIME_DIR`로 확인) 비밀번호로 해제한다. Hyprland는 먼저 `hyprctl --instance 0 keyword misc:allow_session_lock_restore 1`이 필요할 수 있다. 그래도 안 되면 `loginctl terminate-session <ID>`로 세션을 끝내고 다시 로그인한다(저장하지 않은 작업은 잃는다).
4. 다시 로그인한 뒤 잠금 방식을 ‘기본 잠금(swaylock)’으로 되돌리거나, 설정 파일(`~/.config/marshmallow-touch.json`)의 `"lockProvider"`를 `"swaylock"`으로 바꾼다.

검증 범위: 판단 로직과 화면 동작은 `tests/qml/tst_lock_screen.qml`(WlSessionLock·PamContext 대역), `tests/test_standalone_logic.js`, `tests/test_native_lock.py`, `tests/test_sleep_guard.py`로 검사한다. 실제 compositor의 잠금 확인, 실제 PAM 인증(비밀번호·faillock·지문 등 추가 질문), 다중 출력·핫플러그, 절전 복귀, 가상 키보드는 실기기에서 확인해야 한다.

## XDG Screenshot Portal 실험 모드

독립 세션에서 `MARSHMALLOW_CAPTURE_BACKEND=portal sh companion-shell/standalone/start.sh --run`으로 시작하면 Spectacle 또는 grim/slurp 대신 XDG Screenshot Portal(version 2 이상)의 대화형 캡처를 사용한다. 실행 중인 Portal이 필요하며 자동 활성화하지 않는다. 사용 가능 여부 확인(`capture-check`), 캡처 요청과 복사는 모두 `marshmallow-daemon --capture`가 zbus로 맡으므로 PyGObject는 필요하지 않다. 제어 센터의 캡처 화면에서 시스템 캡처 창을 선택한다. Portal의 interactive는 힌트이며 실제 범위·포인터 선택 지원은 backend에 따라 다르다. 기존 full/current/region/window 요청은 Portal 모드에서 거절하며 기존 단축키의 의미를 바꾸지 않는다. 명시적으로 `qs ipc --path /absolute/path/to/companion-shell/shell.qml call marshmallow capture portal`로 호출할 수 있다. 기존 모드를 쓰려면 환경변수를 해제하고 다시 시작한다. 취소/거절/실패 시 다른 도구로 자동 재시도하지 않는다. 반환된 단일 로컬 PNG를 최대 256 MiB로 제한하여 기존 비공개 캡처 저장 위치에 복사하고 Portal 원본은 수정하거나 삭제하지 않는다. 실제 GUI 및 backend별 캡처 동작은 실기기에서 검증해야 한다.

참고: https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Screenshot.html

## 독립 세션 Rust 전원 권한 관측

제어 센터의 재부팅·종료 버튼은 더 이상 열릴 때마다 Python `power-actions` 프로세스를 실행하지 않는다. Rust 시스템 서비스가 logind 고유 소유자와 현재 PID의 실제 로그인 세션을 대조하고 Active/Remote 및 PreparingForSleep/PreparingForShutdown을 확인한 뒤 `Can*`의 `yes`만 허용 가능한 관측으로 전달한다. `challenge`는 대화형 권한이므로 표시하지 않는다. 세션 변경·절전·복귀·서비스 소유자 변경 신호에서 이전 관측을 폐기하고 갱신하며 주기 조회도 유지한다. 데몬 연결이 끊기거나 새 검증 필드가 없는 구버전 데몬이면 버튼을 숨긴다. 이는 표시용 관측이며 실제 쓰기는 기존 Python bridge가 사용자 확인 이후 세션·권한을 독립 재검증한다. 외부 절전 잠금이나 PAM 검증을 대체하지 않는다.

### 세션 종료 전 앱 확인과 비관리형 로그아웃

Rust `--helper`에 로그아웃·재시작·종료 전에 쓸 동사를 추가했습니다([session_end.rs](../companion-shell/standalone/rust/src/session_end.rs)). 응답은 다른 helper와 같은 `{"ok":true,"value":...}` / `{"ok":false,"error":코드,"message":문구}` 봉투입니다. KWin 세션은 기존처럼 bridge.py가 담당합니다.

- `session-inhibitors logout|reboot|poweroff|suspend`: 읽기 전용입니다. logind `ListInhibitors`에서 재시작·전원 끄기는 `shutdown`, 절전은 `sleep` 항목 중 막는(`block`, `block-weak`) 것과 늦추는(`delay`) 것을 보고합니다. 로그아웃은 logind가 막지 않으므로(`enforced:false`) 현재 사용자의 `shutdown` 항목만 저장 중일 수 있는 앱으로 보여 줍니다. `value`는 `action`, `enforced`, `blocked`, `delayed`, `truncated`, `inhibitors`이며 각 항목은 `who`, `why`, `mode`, `holder`(`self`/`system`/`other-user`), `origin`(`daemon`/`shell`/`app`), `uid`, `pid`, `app`입니다. 로그아웃은 실제로 쓸 경로 `logoutPath`(`managed`/`logind`/`none`)를 덧붙입니다.
- 공개 범위: UID 1000~60000 중 현재 사용자가 아닌 항목은 다른 사용자로 보고 앱이 밝힌 이름(`who`)과 `mode`만 남깁니다. 이유·UID·PID·실행 이름은 숨깁니다. 실행 이름(`app`)은 `/proc/PID/comm`에서 읽으며, PID 재사용을 피하려고 같은 UID의 프로세스일 때만 표시합니다. 다른 프로세스가 정한 문자열은 제어·방향 문자를 빼고 길이를 제한합니다. 최대 64개를 막는 항목부터 보여 주며 넘치면 `truncated`입니다.
- 출처 구분: `/proc/PID/exe`가 이 데몬 실행 파일과 같은 현재 사용자 프로세스는 `daemon`(잠금 전 절전 지연, 화면 켜 두기)입니다. 이 항목은 표시만 하고 `blocked`/`delayed`에는 세지 않습니다. `Marshmallow`라는 이름의 다른 현재 사용자 항목은 `shell`로 표시하지만 이름은 자기 신고이므로 앱과 똑같이 셉니다.
- `session reboot --check`, `session poweroff --check`: 앱의 막는 항목이 하나라도 있으면 요청하지 않고 `power-inhibited`와 같은 목록(`value`)을 돌려줍니다. 목록을 읽지 못하면 `power-unchecked`로 거절합니다. 없을 때만 기존 `session reboot|poweroff`와 같은 경로(로컬 활성 세션과 `Can*` 재확인, 비대화형 요청)로 요청하고 성공하면 목록을 돌려줍니다. 늦추는 항목은 logind가 정한 시간만큼만 기다립니다. 점검과 요청 사이에 새로 생긴 항목은 logind 정책에 맡깁니다. `--check`가 없는 기존 동사는 바뀌지 않았습니다.
- `session logout --confirm`: `MARSHMALLOW_SESSION_CONTROL`이 설정된 관리 세션은 기존 관리 경로만 사용하며 준비되지 않았으면 logind로 우회하지 않고 거절합니다. 비관리형 세션은 이 프로세스의 `GetSessionByPID` 세션이 활성·로컬이고, 현재 UID 소유의 `user` 세션이며, `XDG_SESSION_ID`가 있으면 그 값과 같을 때만 요청 직전에 같은 logind 소유자와 세션 객체를 다시 확인한 뒤 그 세션의 `Terminate`를 비대화형으로 호출합니다. 다른 세션과 다른 사용자 세션은 대상으로 삼지 않으며 권한 판단은 logind·polkit에 맡깁니다. 세션이 끝나며 helper가 먼저 종료될 수 있어 응답이 없으면 `logout-unconfirmed`입니다. `--confirm` 없는 `session logout`과 `capabilities`의 `session` 목록(비관리형에는 `logout`을 제공하지 않음)은 그대로입니다.

관리 세션에서 `Super+Shift+E`는 제어 센터의 로그아웃 확인을 엽니다. 초점은 **취소**에 놓입니다. Esc 또는 15초 경과 시 취소하며, 직접 로그아웃을 선택해야 관리 세션에 요청합니다. 셸이 없거나 관리 세션을 확인하지 못하면 즉시 종료나 logind 호출로 우회하지 않습니다. [비상 종료와 사용자 지정 키](COMPOSITOR.ko.md)는 별도입니다. 비관리형 로그아웃과 저장하지 않은 문서 감지는 보장하지 않습니다. 판단 로직은 `session_end_tests.rs`의 단위 시험으로 고정했고, 실제 logind·polkit·로그인 관리자 복귀는 실기기에서 확인해야 합니다.

### 사용자 전환 (제어 센터)

제어 센터의 세션 줄에 **사용자 전환**이 잠금 옆에 있습니다([Controls.qml](../companion-shell/Controls.qml), [SwitchUserLogic.js](../companion-shell/standalone/SwitchUserLogic.js)). 데몬 쪽 경로와 오류는 아래 [사용자 전환](#사용자-전환)의 `session switch-user` 동사가 맡고, 셸은 그 동사만 부릅니다. KWin 세션에서는 보이지 않습니다.

- 표시 조건: 독립 세션에서 제어 센터가 열릴 때마다 `--helper session switch-user --check`를 한 번 읽습니다. `localSession`과 `available`이 참이고, 데몬의 잠금 도구(`locker`)가 있거나 마시멜로 잠금이 실제 제공자일 때만 버튼을 보입니다. 답을 받기 전과 제어 센터가 닫힌 뒤에는 이전 답을 쓰지 않습니다. `capabilities`의 `session` 목록은 이 버튼을 넣지 않습니다. 숨긴 이유(활성 로컬 세션 아님, 로그인 관리자 경로 없음, 잠금 도구 없음, 확인 실패 시 데몬 문구)는 **연결 상태 점검**의 "사용자 전환" 줄에 나옵니다.
- 확인: 누르면 "화면을 잠근 뒤 로그인 화면을 엽니다. 열린 앱은 이 세션에 그대로 남습니다."라는 확인이 먼저 나옵니다. 초점은 **취소**에 놓이고 Esc 또는 15초 경과 시 취소합니다.
- 실행: 마시멜로 잠금이 제공자면 셸이 절전 보호와 같은 `lockForSleep`으로 먼저 잠그고 `lockState`가 `secure`가 될 때까지(8초) 기다린 뒤 `session switch-user-locked SHELL --confirm`을 한 번 부릅니다. 확인되지 않으면 데몬에 묻지 않고 "화면 잠금을 확인하지 못해 사용자를 전환하지 않았습니다."를 보이며, 이미 걸린 잠금은 풀지 않습니다. 그 밖에는 `session switch-user --confirm`을 한 번 불러 데몬이 swaylock으로 잠그게 합니다. 이 경로의 잠금 화면 색은 데몬 기본값이며 테마 색을 넘기지 않습니다.
- 실패: 자동 재시도는 없습니다. 데몬이 준 한국어 문구를 그대로 보이고, 문구가 없을 때만 오류 코드별 문구를 씁니다. `switch-user-unavailable`, `switch-user-unsupported`, `switch-user-unchecked`, `switch-user-changed`, `lock-unavailable`을 받으면 동작이 아니라 `--check`만 다시 읽어 버튼을 숨기거나 유지합니다.
- 검증: 버튼·확인·요청 인자·잠금 대기는 `tst_controls.qml`, 표시 판단·오류 문구는 `test_switch_user_logic.js`로 확인합니다. 실제 로그인 관리자 전환과 돌아온 뒤의 잠금 해제는 실기기에서 확인하지 않았습니다.

## 공용 실행기의 독립 세션 경계

`MARSHMALLOW_STANDALONE=1`은 `XDG_CURRENT_DESKTOP`의 KDE/Plasma 문자열보다 우선한다. 독립 KWin이나 이전 데스크톱 환경 변수가 남은 세션에서도 Plasma 연동용 `org.marshmallow.Shell` D-Bus 호환 sidecar(`--shell-bus`)를 실행하지 않는다. 독립 프로필의 `qs ipc --path ...` 경로와 Rust 창·기기 스트림은 유지한다. 공용 `start.sh --check`/`--dry-run`은 독립 모드에서 필수 파일/명령과 Rust 데몬 존재만 확인하며 Plasma용 capabilities 조회를 실행하지 않는다. 실제 연결 확인은 `standalone/start.sh --probe`를 사용한다. 공용 `--restart`는 경로가 같은 다른 로그인 세션의 셸을 종료할 수 있으므로 독립 모드에서는 거절한다. 현재 관리 세션을 안전하게 종료한 뒤 다시 시작한다. Plasma 모드의 점검/재시작/호환 sidecar 동작은 유지한다. 이 경계는 사용자 D-Bus 전체나 다른 외부 서비스의 격리를 보장하지 않는다.

독립 세션의 CPU/RAM 사용량은 Rust 데몬이 /proc을 5초 간격으로 읽어 공유 device 이벤트로 전달한다. 30초 서비스 진단과 독립적으로 처리하며 값이 바뀐 경우에만 발행한다. 첫 CPU 표본, 개별 카운터 감소·카운터 수 변경 및 읽기 오류는 미확인으로 표시하고 다음 정상 구간에서 복구한다. 전용 사용량 이벤트가 실패하면 이전 진단의 값으로 되돌리지 않는다. 구형 데몬의 중첩 진단 필드 및 기존 fallback은 전용 이벤트가 없는 경우 유지한다. 실제 갱신 지연·유휴 부하는 실기기 측정이 필요하다.

## 독립 세션 polkit 인증 에이전트

독립 세션(`MARSHMALLOW_STANDALONE=1`)에는 polkit 인증 에이전트를 띄우는 데스크톱 환경이 없어 관리자 권한이 필요한 작업이 묻지 않고 실패했다. 이제 `shell.qml`의 `standalone/PolkitAgentGate.qml`이 독립 모드에서만 Quickshell 0.3.2의 `Quickshell.Services.Polkit` `PolkitAgent`(`standalone/PolkitAgentHost.qml`)를 실행 중에 만든다. Plasma 세션에서는 polkit-kde-agent가 담당하므로 등록하지 않는다. Polkit 모듈이 없는 Quickshell에서는 경고 한 줄만 남기고 셸은 그대로 시작한다. polkit이 없거나 다른 에이전트가 이미 세션에 등록돼 있으면 등록되지 않은 채 조용히 지나가며(5초 뒤 정보 로그 한 줄) 대화 상자를 띄우지 않는다.

- 요청이 오면 사용 중인 출력에 Overlay 레이어 전체 화면 창을 열고, 요청이 살아 있는 동안만 키보드를 독점(`WlrKeyboardFocus.Exclusive`)한다. 카드는 `MaterialSurface`·`TouchButton`·`ToolField`와 `sheet` 모션(움직임 줄이기 포함)을 그대로 쓴다.
- 작업 설명(polkit 메시지, 비어 있으면 기본 문구), 인증할 계정(전체 이름과 계정 이름, 둘 이상이면 `다른 계정`), 암호 입력란, PAM 보조·오류 메시지, `취소`·`확인`을 보여 준다. 입력란에 바로 초점이 가고 `Enter`는 제출, `Esc`는 취소한다. 세로 화면(폭 400 미만)에서는 `확인`을 위에 두고 버튼을 한 열로 쌓으며, 낮은 가로 화면에서는 카드 안을 스크롤한다.
- 틀린 암호는 `암호가 맞지 않습니다. 다시 입력해 주세요.`를 알림 역할로 보여 주고 같은 요청에서 다시 입력하게 한다(Quickshell이 실패 후 세션을 다시 연다).
- 응답은 `AuthFlow.submit()`으로만 넘긴다. 로그로 남기거나 속성에 보관하지 않고, 제출·실패·취소·완료·대화 상자 닫힘·새 요청 때마다 입력란을 비운다. 입력란은 민감 정보 힌트로 예측 입력을 끈다.

화면 문구 판단(`PolkitLogic.js`)은 `node --test tests/test_polkit_logic.js`, 대화 상자와 독립 모드 게이트는 가짜 `AuthFlow`로 `tests/qml/tst_polkit.qml`에서 검사한다. 이는 오프스크린 대역 검사이며 실제 polkit 요청, PAM 인증, 레이어 셸 키보드 독점과 다른 에이전트와의 경합은 중첩 독립 세션이나 실기기에서 `pkexec true` 등으로 따로 확인해야 한다.

## 독립 세션 화면 자판 (앱 입력)

잠금 화면에서만 쓰던 화면 자판(`standalone/TouchKeyboard.qml`)을 일반 앱 입력에도 쓴다. 꾸미기 설정 **화면 동작**의 **화면 자판**(`touchKeyboardMode`)은 세 가지다. 기기마다 다른 선택이라 저장한 꾸밈·프리셋에는 넣지 않는다.

- **자동**(`auto`, 기본): 컴포지터가 터치 화면이 연결되어 있다고 알릴 때만 켠다. 터치 화면이 없는 기기, 입력 상태를 알리지 않는 이전 컴포지터에서는 꺼진 것과 같다. 구석의 자판 버튼은 터치를 쓰는 동안(마지막으로 쓴 것이 터치이거나 태블릿 모드)에만 보여, 터치 화면 노트북에서 마우스를 쓰는 사람에게 버튼이 떠 있지 않다.
- **항상 켜기**(`on`): 터치 화면이 없어도 켜고 자판 버튼을 늘 보인다. 마우스나 스위치 기기로 자판을 쓰는 경우를 위한 선택이다.
- **끄기**(`off`): 불러오지 않는다.

예전 스위치(`touchKeyboardEnabled`)를 켜 두었던 설정은 **항상 켜기**로 읽는다. 꺼 두었던 설정은 그때의 기본값과 구분할 수 없어 **자동**이 된다. `touchKeyboardEnabled`는 이전 셸을 위해 **항상 켜기**일 때만 참으로 함께 저장한다.

`shell.qml`은 독립 모드에서 설정이 **끄기**가 아닐 때만 `standalone/TouchKeyboardHost.qml`을 불러오고, 실제로 켤지는 그 안의 `TouchKeyboardControl.qml`이 정한다(규칙은 `TouchKeyboardPolicy.js`). 켜지지 않은 동안에는 도우미도 창도 없다. Plasma 세션에서는 불러오지 않는다.

- 글자는 셸이 직접 넣지 않고 `marshmallow-daemon --virtual-keyboard` 도우미에 한 줄짜리 JSON 요청으로 넘긴다(`edit`: BackSpace N번 뒤 글자 입력, `key`: 이름 있는 키 한 번). 도우미가 `ready`를 알리기 전에는 사용할 수 없는 상태로 두어 버튼을 숨기고 IPC 요청에는 `unavailable`만 답한다. 이 모드가 없는 이전 데몬(창 목록을 출력함)이나 프로토콜이 없는 컴포지터에서는 첫 줄만 보고 도우미를 멈추며 다시 시도하지 않는다. 말없이 끝나거나 5초 동안 답이 없는 도우미는 2초·10초·30초 뒤 세 번까지만 다시 시작한다.
- 한글은 셸이 두벌식으로 조합하고(`TouchHangul.js`) 앱에 들어간 글자를 "지우고 다시 입력"으로 바꾼다(`TouchKeyboardEdits.js`). ㅎ·ㅏ·ㄴ은 `ㅎ`, BackSpace 1번 + `하`, BackSpace 1번 + `한`으로 보낸다. 조합 중 지움은 자모 하나를 되돌린다. 공백·Enter·문장 부호·숫자·자판 전환·화살표·Tab·Esc·자판 닫기, 그리고 앞에 있는 앱이 바뀌면 조합을 끝낸다. 조합 중인 글자 하나만 기억하며 입력한 내용은 로그나 파일에 남기지 않는다. 같은 앱 안에서 다른 입력란으로 옮긴 것은 알 수 없어 조합 중이던 글자 대신 앞 글자가 지워질 수 있다.
- 창은 사용 중인 출력의 아래 가장자리에 붙는 Overlay 레이어 표면(`marshmallow-touch-keyboard`)이다. 키보드 초점을 받지 않고(`WlrKeyboardFocus.None`), 보이는 동안만 자기 높이만큼 배타 영역을 잡아 최대화·스냅 창이 자판 위에서 끝난다. `sheet` 모션으로 열고 닫으며 움직임 줄이기에서는 이동 없이 페이드만 한다.
- 손으로 여는 방법은 두 가지다. 화면 아래 구석의 자판 버튼(한 손 조작이 왼손이면 왼쪽, 아니면 오른쪽), 또는 키·제스처에 연결할 수 있는 `qs ipc --path "$PWD/shell.qml" call touchKeyboard toggle`(`show`, `hide`). 답은 `shown`·`hidden`·`unavailable`(도우미 없음)·`locked`(잠금·절전 중)·`disabled`(설정이 꺼짐, 또는 자동인데 터치 화면이 없음)이다. 자판의 `닫기` 키로 닫는다.
- **글 입력란을 누르면 자동으로 띄우기**(`touchKeyboardAutoShow`, 기본 켜짐)가 켜져 있으면 저절로 열고 닫는다. 터치를 쓰는 중에 글 입력란이 초점을 받거나, 입력란에 초점이 있는 채로 터치를 쓰기 시작하면 연다. 마우스·키보드로 입력란을 누를 때는 열지 않는다. 저절로 연 자판만 저절로 닫으며, 입력란이 초점을 잃고 0.4초 안에 다른 입력란이 초점을 받지 않으면 닫는다. 손으로 연 자판은 손으로 닫을 때까지 두고, 손으로 닫은 자판은 그 입력란에서는 다시 열지 않는다(다른 입력란을 누르면 다시 연다). 잠금 중이거나 도우미가 아직 준비되지 않았으면 가능해지는 대로 연다. 입력란 초점이 바뀔 때마다 조합 중이던 한글을 끝내, 조합 글자가 다른 입력란으로 넘어가지 않는다.
- 터치 화면·태블릿 모드·마지막 포인팅 수단·글 입력란 초점은 Marshmallow 컴포지터에만 묻는다(`CompositorInputState.qml`, 해석은 `CompositorInputFacts.js`). `marshmallow-compositor msg subscribe`를 켜 두고, 구독 확인 뒤 `msg status`를 한 번 읽어 현재 값을 얻는다. 컴포지터에는 아무것도 쓰지 않고, 같은 줄에 실려 오는 창 제목·앱 ID는 읽지도 남기지도 않는다. 구독이 끊기면 마지막 값을 유지한 채 1·3·10·30초 뒤 다시 시작하고, 한 번도 답을 받지 못했으면 네 번 뒤 그만둔다. `status`에 네 값이 없는 이전 컴포지터에는 다시 묻지 않는다. 글 입력란 초점은 앱이 `text-input-v3`나 `text-input-v1`으로 글자 입력을 켤 때만 알 수 있으므로, 그렇게 하지 않는 앱(XWayland 앱 등)에서는 저절로 열리지 않아 버튼이나 IPC로 연다.
- 앱용 자판에는 Tab·Esc·화살표와 전체 선택·복사·붙여넣기·되돌리기(Ctrl+A/C/V/Z) 키가 더 있고, 지움과 화살표는 누르고 있으면 반복된다. 잠금 화면 자판은 바뀌지 않는다.

요청 변환은 `node --test tests/test_touch_keyboard_edits.js`, 켜짐·자동 표시 규칙은 `tests/test_touch_keyboard_policy.js`, 컴포지터 답 해석은 `tests/test_compositor_input_facts.js`에서 검사한다. 도우미 수명·사용 불가 상태·키 입력·설정 화면·잠금 화면 자판은 가짜 `Process`로 `tests/qml/tst_touch_keyboard.qml`, 구독과 다시 시작·저절로 열고 닫는 순서는 가짜 `msg` 클라이언트와 가짜 자판으로 `tests/qml/tst_touch_keyboard_auto.qml`에서 검사한다. 레이어 표면(`TouchKeyboardHost.qml`)은 오프스크린 검사에 들어가지 않는다. 실제 글자 입력은 데몬에 `--virtual-keyboard` 모드가, 자동 켜짐과 자동 표시는 컴포지터 IPC의 입력 상태 보고가 있어야 한다. 실제 터치 화면에서의 켜짐·자동 표시, 앱마다 다른 글 입력란 초점 보고, 배타 영역에 따른 창 배치·떠 있는 창 이동은 실기기나 중첩 독립 세션에서 따로 확인해야 한다.

## 독립 세션의 기기·앱 관리

### 스피커·헤드폰 출력 테스트

제어 센터 → 소리 장치와 앱 음량 → 스피커 테스트에서 기본 하드웨어 출력의 짧은 테스트 음을 명시적으로 재생할 수 있습니다. 현재 바인딩된 object.serial과 음소거/기본 출력 전환 상태를 검사합니다. 실제 FL/FR 스테레오 구성이 확인된 경우에만 좌/우 개별 테스트를 제공하며, 나머지는 일반 출력 테스트로 표시합니다. 합성 PCM은 0.6초/440Hz/최대 약 10% full-scale, 시작·끝 20ms 페이드로 생성하여 익명 메모리에서 pw-play로 전달합니다. 파일 저장, 녹음, 볼륨/음소거/기본 장치 변경은 하지 않습니다. 채널별 테스트에 재혼합 방지 속성을 요청하고 명시 대상의 대체·재연결·이동 금지를 요청합니다. 버튼을 누른 동안 대상이 바뀌면 재생하지 않고, 테스트 중 출력 변경/분리/음소거/패널 닫기 시 중지하며 helper는 4초 제한과 부모 종료 신호를 사용합니다. 성공은 재생 프로세스 정상 종료이며 실제 소리, 좌우 배선, 외부 오디오 정책의 동작은 사용자가 확인해야 합니다. 음량은 실제 장치와 시스템 설정에 따라 달라지므로 헤드폰 사용 전 낮추세요. 실제 PipeWire/물리 장치 검증은 별도입니다.

참고: https://docs.pipewire.org/1.4/page_man_pw-cat_1.html 및 https://pipewire.pages.freedesktop.org/wireplumber/policies/linking.html

### 외부 저장 장치 폴더 열기

제어 센터의 기기 정보에서 USB·이동식 파일시스템의 **폴더 열기**는 현재 표시된 장치의 식별 정보와 자동 마운트 경로를 함께 검증합니다. USB를 교체하거나 같은 장치 이름에 다른 파일시스템이 연결된 경우 오래된 요청은 거절되고 다시 확인하도록 안내합니다. 식별 정보를 얻을 수 없는 장치는 파일 관리자에서 직접 열 수 있습니다. 식별 토큰은 로컬 요청에만 사용하며 기존 마운트·해제 토큰을 재사용하지 않습니다. UDisks 재조회와 파일 관리자 전달 사이의 물리적 연결 변경까지 원자적으로 막을 수는 없습니다. 마운트 해제는 단일 파일시스템 해제이며 전체 장치의 안전 제거를 보장하지 않습니다. 장치를 빼기 전 파일 관리자에서 안전하게 제거하세요.

### 암호화 볼륨과 외장 장치 안전 제거

`marshmallow-daemon --helper`의 외부 저장 장치 목록(`external-storage`)이 UDisks2의 암호화 볼륨과 드라이브 전원 상태도 알려 줍니다. 기존 필드(`device`, `label`, `mounted`, `url`, 각 토큰)는 그대로 두고 필드만 추가했습니다.

- 모든 행: `encrypted`, `driveKey`(같은 물리 드라이브의 행을 묶는 불투명 값), `canPowerOff`(UDisks `Drive.CanPowerOff`), `readyToRemove`(그 드라이브의 파일시스템이 모두 마운트 해제되고 암호화 볼륨이 모두 잠겼으며 스왑이 꺼져 있음. 숨김 파티션과 읽지 못한 상태는 사용 중으로 봅니다), 둘 다 참일 때만 `powerOffToken`.
- 암호화 컨테이너 행(`crypto_LUKS`→`luks`, `BitLocker`→`bitlocker`, 그 밖은 `other`): `encryption`, `locked`, 잠긴 동안 `unlockToken`(`other`는 제공하지 않음), 열린 동안 `cleartextDevice`·`cleartextMounted`와 `lockToken`. 행 자체는 항상 `mounted: false`입니다.
- 잠금 해제된 파일시스템 행: `encrypted: true`, `encryption`, `backingDevice`. 마운트·열기·해제는 기존 요청을 그대로 씁니다. 숨김·시스템 여부와 드라이브는 컨테이너의 값을 따릅니다.

| 요청 | 동작 |
| --- | --- |
| `unlock-external-storage DEVICE TOKEN` | 표준 입력의 한 줄을 암호로 읽어 `Encrypted.Unlock` 한 번 호출한 뒤, 열린 파일시스템을 일반 연결과 같은 기본값으로 마운트. 마운트하지 못하면 잠금 해제된 채 `storage-unlocked-not-mounted`와 현재 목록을 돌려줍니다 |
| `lock-external-storage DEVICE TOKEN` | 열린 파일시스템이 이 사용자의 자동 마운트 하나뿐이면 강제 없이 먼저 해제한 뒤 `Encrypted.Lock`. 다른 경로·여러 곳에 마운트되어 있으면 토큰을 주지 않습니다 |
| `unmount-external-storage DEVICE TOKEN` | 기존 해제. 잠금 해제된 파일시스템이면 해제를 확인한 뒤 컨테이너를 `Encrypted.Lock`으로 다시 잠급니다. 잠그지 못하면 `storage-relock-failed`와 현재 목록을 돌려줍니다 |
| `power-off-external-storage DEVICE TOKEN` | `readyToRemove`이고 `canPowerOff`인 드라이브에만 `Drive.PowerOff`. 해제·잠금을 대신 하지 않습니다. 드라이브가 목록에서 사라진 것을 확인한 응답에만 `poweredOff: true`를 붙이고, UDisks가 `NotSupported`로 거절하면 `storage-power-off-unsupported`입니다 |

암호는 명령줄 인수로 받지 않습니다(`/proc`에 보임). 셸이 프로세스의 표준 입력 파이프에 `암호\n` 한 줄을 써야 하며, 1–512바이트 UTF-8(NUL 없음)이고 10초 안에 줄바꿈까지 와야 합니다. 터미널 입력은 화면에 보이므로 거절합니다. 데몬은 버퍼링 없이 바이트 단위로 고정 크기 버퍼에 읽고, 기록·출력·응답에 넣지 않으며 Unlock 호출 직후 덮어써 지웁니다(Wi-Fi 암호를 대화형 데몬의 표준 입력으로 받는 방식과 같은 원칙). D-Bus 메시지로 직렬화된 사본은 zbus와 UDisks가 처리하므로 지울 수 없습니다.

세 요청 모두 장치 이름과 토큰을 먼저 검사하고(`storage-device`, `storage-changed`), polkit이 필요하면 세션의 인증 에이전트가 물을 수 있도록 상호작용을 허용하며 요청마다 최대 60초(잠그기의 해제·잠금 합산) 기다립니다. 메서드 응답만으로 완료로 보지 않고 UDisks 목록을 최대 3초 다시 읽어 확인합니다. 오류 코드는 `storage-passphrase`(암호 줄 없음·형식 오류), `storage-wrong-passphrase`, `storage-already-unlocked`·`storage-already-locked`(현재 목록을 `value`로 함께 반환), `storage-not-authorized`, `storage-auth-cancelled`(인증 창 취소), `storage-timeout`, `storage-busy`(열린 파일, `DeviceBusy`·"target is busy", "사용 중인 파일이 있어 꺼낼 수 없습니다"), `storage-not-ready`(전원 끄기 전 해제·잠금 필요), `storage-{unlock,lock,power-off}-failed`, `storage-{unlock,lock,power-off}-unconfirmed`입니다. 틀린 암호는 UDisks가 일반 실패(`Operation not permitted`, `No key available` 등)로 알리므로 잠금 해제 요청에서만 메시지로 구분합니다.

쓰기 진행 중 표시는 넣지 않았습니다. `/sys/class/block/*/inflight`는 순간값이라 복사 중에도 0일 수 있고, 장치별 dirty 페이지는 debugfs 없이 알 수 없습니다. 대신 해제·잠금·전원 끄기가 열린 파일 때문에 거절되면 `storage-busy`로 알리고, 전원 끄기는 모든 마운트가 해제된 뒤에만 허용합니다(해제 시 커널이 남은 쓰기를 내보냅니다).

제어 센터(기기 정보의 외부 저장 장치)는 잠긴 볼륨에 **잠금 해제**를 보여 주고, 누르면 [가린 암호 입력란](../companion-shell/ExternalStorageUnlock.qml)을 엽니다. 입력한 암호는 제출 즉시 입력란에서 지우고, 데몬 helper를 직접 실행해 시작 직후 그 표준 입력에 한 줄만 쓴 뒤 닫습니다. 명령줄·환경 변수·설정·기록에는 넣지 않으며 저장하거나 자동으로 다시 시도하지 않습니다. 틀린 암호와 인증 취소는 입력란을 연 채 한국어로 알리고, 다시 시도는 사용자가 직접 누를 때만 합니다. 잠금 해제된 볼륨은 열린 파일시스템 한 행으로 보이며, 마운트 해제하면 다시 잠급니다. 마운트되지 않은 채 열려 있으면 **다시 잠그기**를 보여 줍니다. 드라이브의 모든 마운트가 해제되고 볼륨이 잠기면 드라이브마다 한 번 **전원 끄기**를 보여 주고, 데몬이 `poweredOff`를 확인한 뒤에만 "이제 뽑아도 됩니다"라고 표시합니다. 전원 끄기를 지원하지 않는 장치는 그렇다고 알릴 뿐 뽑아도 된다고 말하지 않습니다. QML 쪽 암호 문자열은 JavaScript 엔진이 관리하므로 메모리에서 덮어쓸 수 없습니다.

범위 밖: 포맷, 파티션 나누기, 암호화 볼륨 만들기, 키링에 암호 저장. 실제 USB·LUKS·BitLocker 장치와 UDisks·polkit에서는 검증하지 않았습니다. 사설 D-Bus의 모의 UDisks2(`standalone/rust/tests/external_storage_process.rs`)로 잠금 해제 후 연결, 틀린 암호, 인증 취소·거부, 해제 후 다시 잠그기, 전원 끄기 성공·미지원, 사용 중 해제 거절과 암호가 명령줄·환경·출력에 나오지 않는지를 검사합니다.

### 앱 관리자와 Flatpak 조회 (읽기 전용)

앱 설치·업데이트·제거(필수 기능 55)의 첫 단계로, 데몬의 one-shot helper 세 개가 어떤 앱 관리자를 열 수 있는지와 Flatpak 상태를 JSON(`{"ok":true,"value":{"schemaVersion":1,...}}`)으로 돌려줍니다. 아무것도 설치·업데이트·제거·실행하지 않고 GUI도 띄우지 않습니다. `flatpak`은 셸 없이 고정 인자로 실행하며 표준 입력을 닫고 표준 오류를 버리고, 시간 제한과 1 MiB 출력 제한을 둡니다. 환경은 `FLATPAK_FANCY_OUTPUT=0`(탭 구분 표)과 `LC_ALL=C.UTF-8`입니다. 번역되지 않은 출력과 `.` 소수점은 C와 같지만, 순수 C에서는 flatpak이 앱 이름의 비ASCII 문자를 `?`로 바꾸기 때문에 UTF-8을 씁니다. 표시용 한국어 이름은 셸이 앱 ID로 데스크톱 항목에서 찾아야 합니다.

- `marshmallow-daemon --helper apps-store-status`: GNOME 소프트웨어, KDE Discover, COSMIC Store, elementary AppCenter, Linux Mint 소프트웨어 관리자, Ubuntu App Center(`snap-store`), Pamac, Bazaar·Warehouse(Flatpak 앱)를 PATH의 실행 파일과 데스크톱 항목으로만 감지합니다. 데스크톱 항목은 XDG 데이터 경로 순서와 Flatpak·snap 내보내기 경로에서 찾고 `Hidden=true`를 반영합니다. `openable`은 데스크톱 항목이 있어 셸의 일반 앱 실행 경로로 열 수 있다는 뜻이고, `preferred`는 `XDG_CURRENT_DESKTOP`의 관리자를 우선하되 없으면 열 수 있는 첫 관리자입니다. `flatpak.remotes`는 `flatpak remotes --show-disabled`의 이름, 설치 위치(`user`/`system`/`other`), 비활성 여부, 전송 방식(`https`, `oci+https`, `file` 등)과 호스트만 담습니다. URL의 사용자 정보·포트·경로·쿼리와 관리자가 정한 설치 이름은 보고하지 않습니다. Flatpak이 없거나 응답하지 않으면 `flatpak.state`가 `flatpak-missing`, `timeout`, `failed`입니다.
- `--helper flatpak-apps [--online]`: `flatpak list --app`의 앱 ID, 이름, 버전, 원격 저장소, 설치 위치, 설치 용량(`installedBytes`, GLib의 반올림 표기를 바이트로 환산한 근삿값)과 업데이트 여부(`updateAvailable`, `update.downloadBytes`/`installedBytes`)입니다. 기본값은 `flatpak remote-ls --updates --app --cached`로 이미 받아 둔 원격 메타데이터만 읽고, `--cached`를 모르는 flatpak에는 묻지 않고 `updates.state`를 `unsupported`로 둡니다. `--online`일 때만 원격 요약을 새로 내려받을 수 있습니다. 이름·버전 열은 flatpak이 AppStream을 갱신해 시스템 설치에 기록하게 만들므로 업데이트 조회에서 요청하지 않습니다. 런타임 업데이트는 포함하지 않습니다(시스템·펌웨어 갱신 조회 대상). 업데이트는 앱 ID와 원격 저장소로 맞추므로 같은 앱이 user와 system에 모두 있으면 둘 다 표시될 수 있습니다. 원격 하나라도 캐시가 없거나 연결에 실패하면 flatpak 조회 전체가 실패합니다. 이때 앱 목록은 유지하고 `updates.state`를 `timeout`/`failed`, `updateAvailable`을 `null`로 둡니다. 업데이트 없음과 확인 불가를 구분합니다. 해석하지 못한 행은 `skipped`, 1000개를 넘으면 `truncated`로 알립니다.
- `--helper flatpak-permissions APP_ID [user|system]`: 설치된 앱의 `flatpak info --show-permissions`(설치 메타데이터에 재정의를 합친 정적 권한)를 범주로 요약합니다. 파일(`host`, `hostSystem`, `home`의 `ro`/`rw`, 홈 하위 폴더·기타 경로 개수), 네트워크·IPC, 장치(`all`, `gpu`, `input`, `usb`, `kvm`, `shm`), 소켓(X11·Wayland·PulseAudio·세션/시스템 버스·ssh-auth 등), 기능(`devel`, `bluetooth` 등), D-Bus talk/own 이름 개수, 모르는 값 개수와 눈여겨볼 권한 목록(`highlights`: `host-files`, `home-files`, `all-devices`, `session-bus`, `system-bus`, `x11`, `devel`)입니다. 조건부 권한(`if:`)은 허용된 것으로 보수적으로 셉니다. 포털을 통한 실행 중 동의(파일 선택, 화면 공유 등)는 포함하지 않습니다. 앱 ID는 flatpak 규칙(세 요소 이상, `[A-Za-z0-9_]`, 숫자로 시작 불가, `-`는 마지막 요소만, 255바이트 이하)으로 실행 전에 검사합니다.

오류 코드는 `flatpak-missing`, `flatpak-timeout`, `flatpak-failed`, `flatpak-app-invalid`, `flatpak-option-invalid`이고 한국어 안내 문구를 함께 돌려줍니다. 알 수 없는 인자 형태는 기존 helper처럼 종료 코드 2입니다. 실제 flatpak 출력과 배포판별 앱 관리자 감지는 실기기에서 확인하지 않았고, 표 형식은 flatpak 소스의 출력 규칙에 맞춘 예시로 단위 시험합니다.

설치·제거는 확인 화면과 인증이 필요해 후속 작업입니다. 계획은 다음과 같습니다. 설치 전 확인 화면에 출처(원격 저장소와 호스트), 권한(`flatpak remote-info --show-metadata --cached`의 같은 키 파일 형식을 이 파서로 해석), 예상 다운로드·설치 용량을 보여 줍니다. 설치는 `flatpak install --noninteractive REMOTE APP_ID`로 실행하고 진행 표시와 취소를 제공합니다. 시스템 설치의 polkit 인증은 독립 세션 polkit 에이전트가 맡습니다. 제거할 때는 앱 데이터(`~/.var/app/APP_ID`)를 남기는 기본 제거와 `flatpak uninstall --delete-data`로 함께 지우는 선택을 구분하고, 지우는 경우 되돌릴 수 없다고 알립니다. 셸 화면(QML)은 이 helper를 쓰는 후속 변경에서 추가합니다.

### 디스크 상태·공간·진단 도구 확인 (읽기 전용 helper)

독립 세션의 **설정 → 일반 → 저장 장치별 여유 공간 → 확인**에서 연결된 파일 시스템별로 남은 공간을 볼 수 있습니다. 설정에서 ‘공간 부족’으로 검색해도 됩니다. 검색하거나 항목을 펼치는 것만으로는 조회하지 않습니다. 수치는 **확인한 시각** 기준입니다. 파일을 옮기거나 디스크를 연결한 뒤에는 **다시 확인**을 누르세요.

목록은 물리 디스크 개수가 아니라 파일 시스템 기준입니다. **공간 매우 부족**, **공간 부족** 순으로 먼저 표시합니다. ‘읽기 전용’의 남은 공간은 저장에 쓸 수 없습니다. 일부를 확인하지 못했다는 안내는 공간 부족과 별개입니다. 목록에 없는 장치가 정상이라는 뜻은 아닙니다.

**설정 → 일반 → 디스크 상태 → 기록 보기**에서는 장치별로 UDisks가 보관한 SMART 기록을 읽습니다. 설정에서 ‘SMART’로 검색할 수 있습니다. 표시되는 시각은 **기록이 수집된 시각**(현지 시각)입니다. ‘다시 보기’도 저장된 값을 읽을 뿐, 새로 측정하거나 자가 진단을 시작하지 않습니다.

- 경고가 보이면 중요한 파일부터 **다른 장치에** 백업하세요. 공간이 넉넉해도 디스크에 문제가 있을 수 있습니다.
- 일부 기록이 없거나 권한이 없어도 읽을 수 있는 다른 장치의 기록은 남습니다. 확인할 수 없다는 안내는 고장이나 정상 판정이 아닙니다. 경고가 없어도 지금 안전하다는 보장은 없습니다.

[여유 공간](../companion-shell/DiskSpaceCard.qml)과 [디스크 상태](../companion-shell/DiskHealthCard.qml)는 각각 [Rust 데몬](../companion-shell/standalone/rust/src/disk_health.rs)의 `--helper disk-space`, `--helper disk-health`를 요청합니다. 파일을 훑거나 정리하지 않고 진단 도구를 실행하지도 않습니다. 폴더별 집계는 별도 [디스크 사용량 분석](../apps/native/disk_scan.py)을 사용합니다. 아래 세 명령은 모두 읽기 전용이며, 결과는 `{"ok":true,"value":{...}}` 또는 `{"ok":false,"error":코드,"message":...}` 형태입니다.

- `disk-health`: UDisks2가 이미 보관한 SMART 값만 읽습니다(`GetManagedObjects`, NVMe는 캐시된 `SmartGetAttributes`를 `auth.no_user_interaction`으로 요청). `SmartUpdate`·자가 진단·장치 명령은 실행하지 않으며 UDisks를 새로 시작하지 않습니다. `value.drives[]`마다 전체 디스크 장치 이름(`devices`, 예: `sda`, `nvme0n1`), 제조사·모델, 크기(바이트), 연결 버스, 이동식 여부, `smart`를 반환합니다. 일련번호·WWN·D-Bus 경로는 출력하지 않습니다. `smart.state`는 `ok`·`warning`·`failing`과 함께 판단할 수 없는 경우를 구분합니다. `not-reported`(UDisks가 SMART 인터페이스를 제공하지 않음, 예: USB 브리지·메모리 카드·가상 디스크), `unsupported`(장치가 SMART 미지원), `disabled`(SMART 꺼짐), `not-collected`(UDisks가 아직 읽지 않음), `unknown`(필요한 속성이 없거나 형식이 다름, `missing`에 속성 이름 표시)입니다. ATA는 SmartFailing이면 `failing`, 실패 속성이나 불량 섹터가 있으면 `warning`입니다(-1은 "모름"으로 취급). NVMe는 온도 외 위험 경고(spare·degraded·readonly 등)가 있으면 `failing`, 온도 경고·수명 100% 이상·예비 영역 임계 미만·미디어 오류가 있으면 `warning`입니다. NVMe 건강 로그의 결과는 `log`(`read`·`denied`·`unavailable`·`skipped`)로 따로 표시해 권한 부족과 값 없음을 구분합니다. 온도(°C), 사용 시간, 불량 섹터, 자가 진단 결과는 읽힌 경우에만 표시합니다. 서비스 없음은 `disk-health-no-service`, UDisks 목록 요청의 권한 거부는 `disk-health-denied`, 시스템 버스 연결 실패를 포함한 그 밖의 실패는 `disk-health-unavailable`입니다.
  - `value.partial`은 장치 일부나 판단에 필요한 정보가 빠졌다는 뜻입니다. `value.truncated`는 목록을 제한한 경우입니다. ATA 불량 섹터 수가 미상인 경우나 NVMe 추가 로그를 읽지 못한 경우, 확인된 경고는 유지하고 정보 부족을 `ok`로 표시하지 않습니다.
- `disk-space`: `/proc/self/mountinfo`의 디스크 파일시스템(`/dev/` 장치와 ZFS 풀)만 `statvfs`로 잽니다. tmpfs·squashfs(snap)·overlay·광학 이미지·네트워크 파일시스템은 제외합니다. 같은 파일시스템의 바인드 마운트와 btrfs 하위 볼륨은 하나로 묶고(`alsoMountedAt`), ZFS는 풀마다 하나로 묶습니다. 표시할 수 있는 경로 중 쓰기 가능으로 등록된 경로를 우선하고, 같은 조건이면 경로 깊이가 얕은 곳을 기준으로 실제 용량과 읽기 전용 여부를 확인합니다. 최대 64개 파일 시스템과 각 파일 시스템의 다른 경로 최대 4개를 반환합니다. 행마다 전체·사용·여유(일반 사용자 기준, df와 같음)·root 예약 용량, 사용률, 읽기 전용 여부, `level`을 반환합니다. `level`은 여유 10% 미만 또는 2 GiB 미만이면 `low`, 5% 미만 또는 512 MiB 미만이면 `critical`, 읽기 전용이면 `read-only`입니다. 바이트 기준은 8 GiB 이상인 파일시스템에만 적용해 작은 /boot·EFI 분할 영역이 늘 경고되지 않게 합니다. 기준값은 `thresholds`로 함께 반환합니다. 공간 부족(`level`)과 부분 집계(`partial`)는 따로 표시합니다. 읽지 못한 mountinfo 줄, 표시할 수 없는 마운트 경로, 모순된 용량 수치(예: 사용 가능한 블록 수가 전체 빈 블록 수보다 많음), 집계 한도 초과, 3초 안에 답하지 않은 파일시스템(멈춘 FUSE 등)이 있으면 `partial`이 참이 되고, 측정을 시도했지만 값을 구하지 못한 경로는 `unmeasured`에 넣습니다. 멈춘 파일시스템을 기다리던 작업 스레드는 helper 종료와 함께 버립니다.
- `disk-tools`: 설치된 진단 도구와 실행 명령 목록만 반환하며 아무것도 실행하지 않습니다. 대상은 GNOME Disks, GSmartControl, smartctl, nvme-cli, KDiskMark(Flatpak 포함), KDE 파티션 관리자, GParted입니다. 행마다 `installed`, 용도(`health`·`benchmark`·`partition`), `command`(장치 없이 여는 명령), `deviceCommand`(`{device}` 자리에 `disk-health`의 장치 이름을 넣는 명령), `terminal`, `admin`을 줍니다. `admin`이 `asks`인 도구는 스스로 호스트 인증을 요청하고, `required`(smartctl, nvme-cli)는 관리자 권한이 필요합니다. 셸이 이를 실행할 때도 polkit 등 호스트 인증에 맡겨야 하며 비밀번호를 인자나 로그로 넘기면 안 됩니다. /usr/sbin 등 일반 사용자 PATH 밖의 관리 도구 위치도 확인합니다.

검증 범위: 순수 함수 단위 테스트([disk_health_tests.rs](../companion-shell/standalone/rust/src/disk_health_tests.rs))로 UDisks 속성 조합별 판정, 속성 누락·형식 오류, 권한 오류 이름 구분, mountinfo 이스케이프·묶음·부분 집계, 임계값, 도구 목록을 검사합니다. 실제 UDisks2와 ATA/NVMe/USB 디스크의 SMART 값, 실제 NVMe 건강 로그의 형식과 권한 동작, 멈춘 FUSE에서의 시간 제한은 실기기에서 아직 확인하지 않았습니다.

### 기본 앱 범주와 폴더 열기 (데몬 helper)

`marshmallow-daemon --helper`에 다음 동사가 있습니다. 응답은 다른 helper와 같은 `{"ok":true,"value":{...}}` / `{"ok":false,"error":코드,"message":안내}` 형식입니다. 독립 세션의 기본 단축키 `Super+E`는 `open-folder ~`로 홈 폴더를 엽니다. 설정 → 일반 → 기본 앱과 연결 프로그램에서 [웹 브라우저와 이미지 뷰어를 묶음 또는 형식별로 지정](RUNTIME-RECOVERY.ko.md#독립-세션의-기본-앱과-연결-프로그램)할 수 있습니다.

- `default-apps`: 웹(`x-scheme-handler/http`·`https`), 메일(`mailto`), 폴더(`inode/directory`), PDF, 이미지(JPEG·PNG), 음악(MP3), 동영상(MP4), 텍스트의 현재 기본 앱과 후보를 범주마다 돌려줍니다. 목록은 XDG MIME 연결 명세 순서(`$XDG_CONFIG_HOME`, `$XDG_CONFIG_DIRS`, `$XDG_DATA_HOME/applications`, `$XDG_DATA_DIRS/applications`, 각 폴더의 `데스크톱-mimeapps.list` 먼저)로 읽습니다. 가장 앞선 목록의 설치된 기본 앱을 쓰고, 없으면 추가 연결과 앱의 MimeType에서 제거된 연결을 뺀 첫 앱을 `fallback`으로 표시합니다. 주소 형식은 주소를 받을 수 있는 앱만 인정합니다. 형식별 현재 앱(`byType`)과 목록에 적힌 첫 기본 앱(`configured`)을 함께 주며, 범주 안의 형식끼리 기본 앱이 다르면(예: http와 https) `mismatch`가 참입니다. 후보는 범주의 모든 형식에 연결되고 메뉴에 보이는 앱입니다.
- 설정 화면의 `default-apps web` 또는 `default-apps image`는 한 범주만 돌려줍니다. 현재 앱은 각 형식의 GIO 조회 결과를 따릅니다. 서로 다르면 `current` 하나가 아닌 `byType`의 두 값을 확인합니다.
- 설정 화면의 `set-default-app 범주 앱ID --confirm 기존ID1 기존ID2`는 웹은 HTTP → HTTPS, 이미지는 JPEG → PNG 순서로 조회했던 두 ID를 받습니다(없으면 빈 문자열). 어느 쪽이든 달라졌으면 쓰지 않고, 쓴 뒤에는 두 형식이 모두 새 앱으로 확인돼야 성공입니다. 결과를 확인하지 못한 경우 원복을 가정하지 말고 다시 조회하세요.
- `set-default-app 범주 앱ID --confirm`: `--confirm`이 없으면 바꾸지 않습니다. 후보에 있는 앱만 받고, 사용자 `$XDG_CONFIG_HOME/mimeapps.list`의 `[Default Applications]`에서 범주의 모든 형식을 한 번에 바꿉니다. 다른 그룹·주석·줄은 그대로 둡니다. 링크이거나 다른 사용자 소유, 그룹·기타 쓰기 권한이 있는 파일은 거절합니다. 임시 파일에 쓰고 동기화한 뒤 이름을 바꾸며, 읽은 뒤 다른 프로그램이 파일을 바꿨으면 거절합니다. 같은 폴더의 데스크톱 전용 목록이 먼저 결정하면 쓰지 않고 `association-shadowed`로 그 파일을 알립니다. 쓴 뒤 다시 읽어 모든 형식이 새 앱으로 확인될 때만 성공입니다. 기존 단일 형식 `set-default-app 형식 앱 이전앱`(GIO)은 그대로입니다.
- `open-folder 경로`: 절대 경로나 `~`로 시작하는 경로를 읽을 수 있는 폴더의 실제 경로로 바꿉니다. 기본 앱(`route: default`)이 `DBusActivatable=true`이면 `gapplication launch`로 설치된 파일명에서 `.desktop`을 뺀 이름과 폴더 경로를 전달합니다. 그 외에는 `gio launch`로 데스크톱 항목과 경로를 전달합니다.
  - **요청 전**에 기본 앱이나 필요한 실행 도구를 찾지 못하면 설치된 파일 관리자(`file-manager`), 등록된 `org.marshmallow.files.desktop` 또는 번들의 내장 파일 앱(`marshmallow`) 순으로 선택합니다. `default.skipped`에 기본 앱을 건너뛴 이유가 나옵니다. `gapplication`은 D-Bus 기본 앱을 쓸 때만 필요하며 독립 세션 시작 요건은 아닙니다.
  - **요청 후**에는 실패하거나 응답을 확인하지 못해도 다른 앱으로 다시 열지 않습니다. `requested: true`는 요청을 보냈다는 뜻이며, 창이 보인다는 보장은 아닙니다. 결과가 불확실하다는 알림이 뜨면 열린 창을 먼저 확인하세요.

### 작은 창에서 파일 찾기

창 높이가 부족하면 **탐색**에서 홈·새로고침, 탭 관리, 이동·경로, 검색·보기, 숨김·유형 필터 중 지금 필요한 도구를 고릅니다. 창 높이를 늘리면 도구가 다시 여러 줄로 보입니다.

- `Ctrl+L`로 경로를 입력합니다. 이동하기 전 `Esc`를 누르면 현재 폴더의 경로로 돌아갑니다.
- `Ctrl+F`로 이 폴더를 검색합니다. 한글 조합을 마친 뒤 아래쪽 방향키나 `Enter`로 결과 목록에 들어갑니다. 검색 중 목록에서 `Esc`를 누르면 검색창으로 돌아가고, 검색창에서 다시 `Esc`를 누르면 검색어를 지웁니다.
- **탐색 → 숨김 · 유형 필터**에서 유형 버튼을 눌러 이미지나 문서만 볼 수 있습니다. 검색창에서 `Esc`로 검색어를 지워도 유형은 유지됩니다. 두 조건을 모두 지우려면 유형 목록의 **초기화** 또는 결과가 없을 때 보이는 **검색·유형 초기화**를 누르세요. 숨김 파일 표시 설정은 바뀌지 않습니다.
- **파일 작업**을 열면 `Tab`과 `Shift+Tab`으로 버튼을 오갈 수 있습니다. 한 화면에 다 들어가지 않아도 초점을 받은 버튼까지 자동으로 스크롤됩니다.

### 파일 복사와 이동 (54번)

**마시멜로 파일**에서 목록에 초점을 두고 `Ctrl+C`로 일반 파일 또는 폴더 하나를 복사 대상으로, `Ctrl+X`로 일반 파일 하나를 이동 대상으로 선택합니다. 여러 파일은 **선택**에서 고르거나 `Ctrl+A`로 표시된 일반 파일을 선택한 뒤(최대 100개) `Ctrl+C`를 누릅니다. 대상 폴더에서 `Ctrl+V`를 누르면 일반 파일 하나는 확인 창이 열리고, 폴더와 여러 파일은 바로 복사를 시작합니다.

- **시작 전**: 확인 창에서 `Esc`를 누르면 창만 닫힙니다. 대상을 지우려면 **파일 작업 → 선택 해제**를 누르세요. 키보드로는 붙여넣기에서 `Tab`으로 이동해 `Enter`를 누릅니다. 목록으로 초점이 돌아오며 파일과 시스템 클립보드는 바뀌지 않습니다.
- **작업 중**: 폴더 크기를 모를 때는 **항목 조사 중**으로 표시합니다. 복사율은 전체 바이트 기준이며 완료 확인 전에는 최대 99%입니다. 이동에는 복사율을 표시하지 않습니다. **복사 취소** 또는 **이동 취소**는 중단 요청입니다. 이미 복사한 파일은 되돌리지 않으므로 최종 안내를 확인하세요.
- **분할 보기**: 창 너비와 높이가 각각 720 이상이면 양쪽 목록에서 일반 파일 하나를 선택해 반대편으로 복사하거나 이동할 수 있습니다. 좁은 창에서는 한 목록에서 폴더를 바꿔 붙여넣으세요. 분할 이동 후에는 양쪽을 다시 읽어 이동과 무관하고 변경되지 않았음을 확인한 파일 선택만 유지합니다. 폴더나 다른 위치의 선택 등 확인하지 못한 대상은 다시 선택하세요.
- **다른 파일시스템으로 이동할 수 없을 때**: 파일을 옮기기 전에 요청이 거부된 것으로 확인되면 **대신 복사**를 제안합니다. 일반 붙여넣기와 분할 보기에서 모두 원본은 남기고 대상 폴더에 사본만 만듭니다. 같은 이름의 파일은 덮어쓰지 않습니다.
- **여러 파일 중 일부만 복사됐을 때**: 이름 충돌이나 취소로 멈추면 아직 시작하지 않은 파일에 한해 **남은 N개 복사**를 제안합니다. 예를 들어 네 파일 중 두 번째에서 이름이 겹치면 세 번째와 네 번째만 복사합니다. **완료**와 **중단 항목**은 건너뜁니다.
- **제안 검토**: 제안 버튼을 누르거나 목록에서 `Ctrl+Alt+V`를 누르세요. 대상 폴더와 복사할 항목을 확인하고 **복사**를 눌러야 시작합니다. 처음 초점은 **취소**에 있어 바로 `Enter`를 누르거나 `Esc`를 누르면 창만 닫힙니다. **닫기**는 제안만 지우며 별도로 선택한 파일을 붙여넣지 않습니다.
- **제안이 없을 때**: **파일 크기 제한**은 저장 공간 부족과 다릅니다. 할당량 초과, 읽기 전용, 작업 결과가 불확실한 경우에도 양쪽 폴더를 먼저 확인하세요. 중단된 파일이 이미 대상에 생겼을 수 있습니다. 자동으로 다시 복사하지 않으므로 필요한 파일만 새로 선택하세요.

### 휴지통에서 복원하기 (54번)

**마시멜로 파일 → 빠른 이동 → 휴지통**을 엽니다. 좁은 창에서는 먼저 **장소**를 누르세요. 파일을 옮길 때 사용한 **마시멜로 전용** 또는 **표준 홈 휴지통**을 고르세요. 목록에서 원래 경로를 확인하고 파일을 선택한 뒤 **원래 위치에 복원**을 누릅니다.

- **같은 이름의 파일이 있을 때**: 기존 파일을 덮어쓰지 않습니다. 원래 폴더에서 이름 충돌을 해결한 뒤 복원하세요. 항목이 보이지 않으면 휴지통을 새로고침하세요.
- **복원 결과를 확인할 수 없을 때**: 이미 파일이 옮겨졌을 수 있습니다. 먼저 원래 폴더를 확인하고 휴지통에서 **새로고침**이나 `F5`를 눌러 현재 보관 위치를 다시 읽으세요. 새로고침은 파일을 옮기지 않고 이전 선택을 해제합니다. 목록에 남아 있는 파일만 다시 선택해 복원할 수 있습니다.

### 사진 다시 열기와 편집 (59번)

**마시멜로 사진**에서 사진이 한 장뿐이면 **이전**·**다음**과 미리 보기 목록을 숨겨 사진을 볼 공간을 넓힙니다. 여러 장이면 목록에서 원하는 사진을 고르거나, 편집 도구를 닫고 좌우 방향키로 사진을 넘길 수 있습니다.

- **사진이 열리지 않을 때**: **다시 열기**가 보이면 파일이나 폴더를 확인한 뒤 이 버튼을 누르세요. 폴더를 다시 열면 새로 추가한 사진도 찾습니다. `Tab`으로 버튼을 선택하고 `Enter`를 누릅니다. 성공하면 **화면 맞춤**으로 초점이 돌아갑니다.
- **다른 파일이나 폴더를 열지 못했을 때**: 이미 보던 사진이 있으면 그 사진을 유지합니다. 이때는 **사진 열기**나 **폴더 열기**에서 다시 선택하세요.
- **작은 창에서 편집**: **편집**을 열고 `Tab`이나 `Shift+Tab`으로 도구를 오가면 초점을 받은 도구가 보이도록 자동으로 스크롤됩니다. 편집한 사진은 **복사본 저장**으로 새 파일에 저장합니다. 원본은 바뀌지 않습니다.

### PDF 읽기와 페이지 편집 (59번)

**마시멜로 PDF → PDF 열기**에서 문서를 고르세요. 한 쪽짜리 문서는 페이지 이동 버튼과 미리 보기 목록을 숨겨 본문을 넓게 표시합니다. 문서 검색과 확대·축소는 그대로 쓸 수 있습니다.

- **읽던 곳 찾기**: 여러 쪽이면 미리 보기를 누르거나 페이지 번호를 입력하고 `Enter`를 누르세요. 창을 좁히면 미리 보기 목록이 왼쪽에서 위로 옮겨집니다. 창 크기를 바꾸거나 **페이지 편집**을 열고 닫아도 선택한 쪽이 보이고, 확대해서 읽던 부분은 가능한 한 화면 가운데에 남습니다. 다른 쪽으로 이동하면 그 쪽의 처음부터 보여 줍니다.
- **확대와 화면 맞춤**: `Ctrl++`로 확대하고 `Ctrl+-`로 축소합니다. `Ctrl+0`은 한 쪽 전체를 창에 맞춥니다. 검색어나 쪽 번호 입력 중, 대화상자가 열려 있거나 문서를 처리하는 중에는 확대 단축키가 작동하지 않습니다.
- **작은 창에서 편집**: **페이지 편집**(좁은 창에서는 **편집**)을 누르고 `Tab`·`Shift+Tab`으로 도구를 옮겨 다니면 선택한 도구까지 자동으로 스크롤됩니다. **복사본 저장**으로 새 파일을 만드세요. 원본은 그대로 남지만, 복사본에 북마크·전자서명·양식이 유지되지 않을 수 있습니다.

### ZIP 내용 찾기와 압축 해제 (59번)

**마시멜로 압축 → 내용 · 해제**에서 ZIP을 읽고 검색이나 **파일만**으로 표시를 좁힐 수 있습니다. 목록을 읽은 뒤 `Ctrl+F`로 검색창으로 이동하고, 검색창에서 `Esc`를 누르면 검색어만 비웁니다. 파일 필터와 정렬은 유지합니다. 한글을 조합하는 중에는 입력을 우선합니다.

- **검색과 해제는 별개입니다.** 검색 결과가 없어도 **해제**는 ZIP 전체를 새 폴더에 풉니다. 확인 창에서 원본, 저장 위치, 전체 해제 여부를 확인하고 **실행**을 눌러야 합니다. 검사와 검색은 파일을 풀지 않습니다.
- **저장에 실패했을 때**: 공간 부족·할당량·파일 크기 제한·읽기 전용·접근 권한·장치 사용 불가·입출력 오류에 따라 안내가 달라집니다. 자동으로 다시 시도하지 않습니다. 오류를 해결한 뒤 원본과 저장 위치, 이미 남은 결과가 있는지부터 확인하세요. 같은 이름의 기존 파일을 덮어쓰지 않습니다.

### 파일 보내기·공유 대상 (61번)

[`python3 -m apps.native.share_targets`](../apps/native/share_targets.py)는 데스크톱 사용자로 실행하는 CLI입니다(root 거절). 기본은 읽기 전용이며 JSON 응답은 helper와 같은 `{"ok":true,"value":{...}}` / `{"ok":false,"error":코드,"message":안내}` 형식입니다. 셸 공유 메뉴 연결은 남아 있습니다.

- `targets 파일... [--json]`: 링크를 실제 경로로 바꾼 일반 파일만 받습니다(폴더·장치 파일·제어 문자 이름 거절, 한글·공백 이름 허용). 파일마다 형식과 상위 형식(shared-mime-info `subclasses`, `image/*`, `application/octet-stream`)을 구하고, 모든 파일을 받는 설치된 앱을 돌려줍니다. 앱은 `.desktop`의 MimeType과 mimeapps.list 추가·제거 연결로 찾고 `NoDisplay`·`Hidden`·`OnlyShowIn`/`NotShowIn`·없는 실행 파일은 뺍니다. 모든 파일의 기본 앱이 같으면 맨 앞에 `default: true`로 두며, `%F`/`%U`가 없는 앱은 파일이 여럿이면 `ready: false`입니다. 기기는 `bluetoothctl`로 페어링·신뢰되고 차단되지 않았으며 OBEX 파일 전송(UUID 00001105)을 알리는 기기만 나열합니다. 도구 없음·서비스 응답 없음·어댑터 없음은 `state: unknown`과 `reason`, 꺼짐은 `state: off`로 빈 목록과 구분합니다.
- `send --app 앱ID 파일...` / `send --device 주소 파일...`: `--confirm`이 없으면 대상·파일과 `planId`만 돌려주고 아무것도 실행하지 않습니다. `--confirm --expect planId`는 계획 이후 대상이나 파일이 바뀌면 거절합니다. 보내기 직전과 기기 전송의 각 파일 시작 전에 장치·inode·크기·수정 시각을 다시 확인하고 바뀌었으면 멈춥니다. 앱은 다른 helper처럼 `gio launch 데스크톱파일 실제경로...`로 엽니다. 기기는 bluez-obexd의 `org.bluez.obex` `Client1.CreateSession`(`Target=opp`)과 `ObjectPush1.SendFile`로 보내며, 진행 상황을 한 줄씩 JSON 이벤트(`session`, `transfer`, `progress`)로 출력한 뒤 마지막 줄에 결과를 냅니다. 상대가 120초 안에 받지 않거나 60초 동안 진행이 없으면 취소합니다. obexd는 세션을 만든 D-Bus 연결이 끊기면 세션을 닫고 그 연결만 전송을 취소할 수 있어, 한 번 실행하고 끝나는 `gdbus`/`busctl` 호출로는 보낼 수 없습니다. 그래서 보내는 프로세스가 PyGObject(Gio) 연결 하나를 전송이 끝날 때까지 유지하며, PyGObject나 세션 버스가 없으면 `unavailable`입니다.
- `status 전송경로`: `busctl --user`로 `Transfer1`의 상태·보낸 양·크기를 읽습니다. `cancel 전송경로`: 이 도구가 `$XDG_RUNTIME_DIR/marshmallow-share`(0700)에 기록한 보내는 프로세스를 pidfd와 시작 시각으로 확인한 뒤 SIGTERM으로 취소를 요청합니다. 다른 프로그램이 시작한 전송은 취소하지 않습니다.

검증 범위: [단위 테스트](../apps/native/tests/test_share_targets.py)는 경로 해석·변경 감지, 형식 계열과 앱 선택, `bluetoothctl` 출력 판정, 계획과 실행 분리, 가짜 버스의 전송·취소·시간 초과를 검사합니다. 실제 블루투스 기기로 보내기, obexd 신호·취소 동작, 실제 앱 실행은 확인하지 않았습니다.

### 인터넷 연결 문제 안내

Wi-Fi가 연결되어도 NetworkManager의 기존 호스트 전체 연결성 관측값이 로그인 필요(portal), 제한(limited), 인터넷 없음(none)을 나타내면 제어 센터에서 각 상태를 구분합니다. Wi-Fi 타일을 누르면 무선을 끄지 않고 네트워크 목록과 해결 안내를 표시합니다. 목록의 Wi-Fi 끄기로 직접 끌 수 있습니다. 로그인 필요 시 브라우저의 네트워크 로그인 안내를 확인하도록 안내하되 주소를 추측하거나 자동으로 열지 않습니다. 이 값은 개별 Wi-Fi 접속점의 인터넷 연결 검사가 아니며 유선/VPN 등 다른 연결의 영향을 받을 수 있습니다. 값이 없거나 미확인이면 기존 연결 표시를 유지하고 장애를 단정하지 않습니다. 별도 인터넷 검사, 추가 외부 요청, 자동 재연결은 하지 않습니다.

### Wi-Fi 연결 해제

독립 세션의 제어 센터 → 저장된 Wi-Fi에서 현재 연결된 네트워크의 **연결 해제**를 누르면 선택한 연결만 해제합니다. Wi-Fi 스위치나 저장된 프로필(암호 포함)은 변경하지 않습니다. 다른 저장 네트워크로 연결하거나 같은 항목을 눌러 다시 연결할 수 있습니다. NetworkManager가 다른 연결을 자동으로 선택할 수 있습니다. 활성 프로필을 정확히 구분할 수 없으면 버튼을 표시하지 않으며, 요청 전후 프로필 UUID와 현재 활성 연결 경로를 확인합니다. 같은 프로필이 새로 연결된 경우 이전 요청을 거절하며, 해제 후 다시 연결되어 있다면 완료로 표시하지 않습니다. 활성 경로는 NetworkManager 실행 중에만 유효하므로 서비스 재시작과 실기기 경합은 별도 검증 대상입니다. 실행 중인 기기 작업 뒤에 연결 해제를 예약하거나 실패 시 자동 재시도하지 않습니다.

### VPN 프로필 (데몬)

Rust 데몬의 [`--helper vpn-*`](../companion-shell/standalone/rust/src/vpn_helpers.rs)가 NetworkManager의 OpenVPN 등 VPN 플러그인 프로필(`vpn`)과 WireGuard 프로필을 다룹니다. 제어 센터는 [별도 장치 요청 경로](#vpn-연결해제)로 저장된 프로필을 연결·해제합니다. 아래 명령의 응답은 다른 helper와 같이 `{"ok":true,"value":…}` 또는 `{"ok":false,"error":코드,"message":안내,"value":…}`이며 `value`에 `schemaVersion: 1`이 있습니다.

- `vpn-profiles`: UUID, 이름, 종류(`openvpn`·`wireguard` 등), 플러그인 설치 여부(`installed`·`missing`·`unknown`, WireGuard는 `builtin`), 자동 연결, 활성 상태(`activating`·`activated`·`deactivating`·`inactive`), VPN 단계(`need-auth` 등), 연결된 경우 기본 경로 소유 여부(`defaultRoute.ipv4/ipv6`)를 반환합니다. `secretAgent`는 알려진 암호 도우미(nm-applet, GNOME Shell, Plasma kded, nm-tray)가 같은 사용자로 실행 중인지 나타내는 추정값입니다.
- `vpn-connect UUID` / `vpn-disconnect UUID`: VPN·WireGuard 프로필만 활성화·해제합니다. 활성화는 최대 90초, 해제는 15초 동안 실제 상태를 다시 읽어 확인합니다. 실패 사유는 NetworkManager의 상태 변경 신호에서 읽어 `secrets-required`, `no-secret-agent`, `login-failed`, `plugin-missing`, `service-missing`, `service-failed`, `timeout`, `permission-denied`, `ip-config-failed`, `no-network` 등 고정 코드로 바꿉니다. 시간 초과는 연결 실패가 아니며 NetworkManager가 계속 연결 중일 수 있습니다.
- `vpn-import openvpn|wireguard 절대경로`: 셸을 거치지 않고 `nmcli connection import`를 고정 인자로 실행합니다. 1 MiB 이하의 일반 파일만 받으며 WireGuard는 `인터페이스이름.conf`(15자 이하)여야 합니다. 가져온 프로필은 자동 연결을 끄고, NetworkManager가 그 사이 연결을 시작했다면 해제한 뒤 `stoppedActivation`으로 알립니다.
- 암호는 데몬을 거치지 않습니다. 인증이 필요하면 NetworkManager가 등록된 비밀 에이전트에 묻고, 데몬은 GetSecrets를 호출하지 않습니다. 프로필 이름은 사용자 데이터로 응답에만 담고 기록하지 않습니다.
- 검증: [`vpn_helpers_tests.rs`](../companion-shell/standalone/rust/src/vpn_helpers_tests.rs)가 프로필 판별, 이름 정리, 플러그인 파일, 상태·실패 사유·D-Bus 오류 매핑, 가져오기 파일 이름과 nmcli 출력 해석을 확인합니다. 실제 NetworkManager·VPN 서버·비밀 에이전트와의 동작은 미검증입니다.

### VPN 연결·해제

독립 세션의 제어 센터 **연결과 소리** 영역에 NetworkManager에 저장된 VPN(`vpn` 형식, OpenVPN 등 플러그인 이름 표시)과 WireGuard 프로필 카드를 표시합니다. 데몬이 network 레코드에 `vpnControl`과 프로필 목록(UUID·이름·종류·상태)을 함께 보낼 때만, 그리고 프로필이 하나 이상 있을 때만 보입니다. NetworkManager가 없거나 목록을 2초 안에 읽지 못하면 카드를 숨기고 Wi-Fi 상태는 그대로 둡니다. 프로필 설정은 GetSettings로 이름·종류만 읽고 GetSecrets는 호출하지 않습니다.

행을 누르면 [데몬의 `device-action` 경로](../companion-shell/standalone/rust/src/vpn.rs)에 그 행의 UUID 하나로 `vpn-connect`(꺼짐) 또는 `vpn-disconnect`(연결됨·연결 중 취소)를 보냅니다. Wi-Fi와 같은 network 작업 줄과 공유 장치 쓰기 lease를 쓰므로 다른 장치 작업이나 목록이 오래된(stale) 동안에는 누를 수 없고, 바쁘면 대기열에 넣지 않고 거절합니다. 누른 뒤 행 상태가 바뀌었으면 요청하지 않습니다. 연결은 40초, 해제는 15초 안에 데몬이 실제 활성 연결 상태를 확인해야 완료로 표시합니다. 인증 정보 부족, 로그인 실패, VPN 서버 응답 없음, 플러그인 시작 실패, 기본 네트워크 없음, 거부, 시간 초과를 구분해 한국어로 알립니다. 비밀번호 입력은 세션의 비밀 에이전트가 맡으며, 없으면 실패로 끝나고 배포판의 네트워크 설정 도구를 안내합니다. 시간 초과 시 진행 중인 연결을 취소하지 않으므로(인증 창이 떠 있을 수 있음) 목록의 행이 계속 연결 중이면 눌러서 취소할 수 있습니다. 자동 재시도는 없습니다. 제어 센터에서 프로필 가져오기·만들기·편집은 지원하지 않습니다. [장치 요청 검사](../companion-shell/standalone/rust/src/vpn_tests.rs)는 격리된 D-Bus에서 모의 NetworkManager로 연결·해제와 실패 처리를 확인합니다.

### 프린터·스캐너 상태 (데몬)

데몬의 `--helper`가 배포판의 CUPS·SANE 명령줄 도구로 프린터와 스캐너를 읽습니다. CUPS에는 대기열용 안정 D-Bus API가 없어 `lpstat`·`lpq`·`cancel`·`lp`를 고정 인자, 셸 없이, `LC_ALL=C`와 시간 제한(5초, 스캐너 20초)으로 실행합니다. 아래 명령은 [기기와 대기열 관리용](../companion-shell/standalone/rust/src/printers.rs)입니다.

제어 센터의 [프린터 카드](../companion-shell/PrinterCard.qml)는 [별도 하위 명령](../companion-shell/standalone/rust/src/printer_control.rs)을 사용합니다. `printers tools`와 `printers list`로 도구·기본 프린터·대기열과 내 작업을 확인합니다. 사용자가 작업 하나를 확인하면 `printers cancel ID TOKEN`으로 작업과 소유자를 다시 대조해 취소합니다. `printers manage`는 기기 추가를 배포판 관리 도구에 맡깁니다. 카드에서 시험 인쇄나 스캔은 지원하지 않습니다. [카드용 명령 검사](../companion-shell/standalone/rust/src/printer_control_tests.rs)는 대기열 해석과 작업 소유자·취소 토큰 확인을 다룹니다.

- `printers`: CUPS 응답 여부를 먼저 확인한 뒤 대기열 이름·설명·위치, 상태(`idle`·`printing`·`stopped`), 작업 수락 여부, 기본 프린터, 상태 사유 코드(`paper-out`·`paper-low`·`paper-jam`·`toner-low`·`toner-empty`·`door-open`·`offline`·`connecting`·`paused`·`driver-missing`·`other`), 대기열별 미완료 작업 수와 **현재 사용자 본인의** 작업(번호·상태·크기·제목)을 돌려줍니다. 제목은 `lpq`가 있을 때만 알 수 있고 39바이트에서 잘릴 수 있으며(`titleCut`), 로그에 남기지 않습니다. 제조사·모델은 별도 조회 비용 때문에 CUPS 설명(`description`)으로 대신합니다.
- `printer-cancel-job ID`: `lpstat`으로 작업 소유자가 로그인 계정인지 확인한 뒤에만 `cancel`을 실행하고, 작업이 대기열에서 사라졌는지 다시 확인합니다. 다른 사용자의 작업은 CUPS 관리자 그룹이어도 거절합니다.
- `printer-test-page NAME`: 작업을 받는 대기열에만 CUPS 기본 시험 페이지(`/usr/share/cups/data/testprint`)를 `lp`로 보냅니다. 제한 시간을 넘기면 이미 접수되었을 수 있으므로 재시도하지 않고 확인 불가로 답합니다.
- `printer-tools` / `printer-tool-open ID`: 기기 추가는 관리자 인증을 다루는 배포판 도구에 맡깁니다. system-config-printer, GNOME·KDE 프린터 설정, Simple Scan·Skanpage·Skanlite·gscan2pdf·XSane과, 이 컴퓨터의 631 포트가 응답할 때만 CUPS 웹 화면(`http://localhost:631/`)을 감지하고 정해진 인자로만 엽니다.
- `scanners`: `scanimage`가 있으면 탭으로 구분한 고정 형식(`-f`)으로 장치 이름·제조사·모델·종류를 최대 32개 돌려줍니다. 스캔 자체는 하지 않습니다.

오류 코드는 `cups-missing`(도구 없음), `cups-service-missing`(스케줄러 미실행), `cups-timeout`, `cups-unreadable`, `printer-permission-denied`, `printer-job-missing`, `printer-cancel-failed`·`printer-cancel-unconfirmed`, `printer-test-page-*`, `printer-tool-*`, `sane-missing`, `scanners-timeout`·`scanners-unreadable`입니다. 출력 해석은 `printers_tests.rs`의 C 로캘 출력 예시로 검사합니다. 실제 CUPS·SANE 장치, 원격 CUPS 서버(`CUPS_SERVER`), 배포판별 출력 차이와 실제 인쇄는 별도 확인 대상입니다.

### 유선 IPv4·DNS 변경과 원복 (helper)

Rust 데몬의 `--helper`에 유선 NetworkManager 프로필용 동사 두 개를 추가했습니다. 셸 연결은 남아 있습니다.

- `wired-status`: 읽기 전용. `nmcli -t`로 이더넷 장치(이름, 상태, `/sys/class/net/*/carrier`의 링크, 활성 프로필 UUID, 적용 중인 IPv4 주소·게이트웨이·DNS)와 유선 프로필(이름, UUID, 장치, 활성 상태, 저장된 `ipv4.method`·주소·게이트웨이·DNS·`ignore-auto-dns`, 프로필 프록시 방식과 PAC 주소의 호스트)을 `{"ok":true,"value":{"devices":[…],"profiles":[…],"proxy":{"environment":…}}}`로 돌려줍니다. 프록시는 프로필의 `proxy.method`/`proxy.pac-url`과 helper가 물려받은 세션 환경 변수(`http_proxy` 등)만 읽으며, 사용자 이름·암호·경로는 버리고 스킴·호스트·포트만 표시합니다. 프록시 변경은 하지 않습니다.
- `wired-ipv4 UUID (auto | manual --address A/P --gateway G) [--dns D1,D2 | --dns auto] --confirm`: `--confirm`이 없으면 아무것도 하지 않습니다. 프로필은 `wired-status`의 UUID로만 지정하고(이름 중복 방지) 연결된(activated) 유선 프로필만 바꿉니다. 주소는 /8~/31의 호스트 주소, 게이트웨이는 같은 서브넷의 다른 호스트, DNS는 쉼표로 구분한 IPv4 1~3개(`--dns` 생략은 유지, `auto`는 자동 DNS 복귀, 고정 주소에서는 거절)입니다. 자동 주소로 바꾸면 남아 있던 고정 주소·게이트웨이를 지웁니다.
- 순서: `XDG_RUNTIME_DIR` 잠금 → 현재 `ipv4.method`·`addresses`·`gateway`·`dns`·`ignore-auto-dns` 저장(그대로 되쓸 수 없는 값이 있으면 거절) → 기준 검사 → `nmcli connection modify`(NetworkManager의 polkit 확인에 위임, 최대 90초) → 다시 읽어 확인 → `nmcli -w 25 connection up` → 최대 30초 동안 재검사. 재검사는 프로필 활성, 요청한 주소·게이트웨이·DNS 적용, 그리고 변경 전에 통과했던 항목(게이트웨이 `ping` 응답, NetworkManager 연결성, `example.com.` 이름 풀이)이 다시 통과하는지 봅니다. 변경 전에도 실패하던 항목은 요구하지 않습니다.
- 실패하면 저장한 다섯 값을 되쓰고 다시 연결한 뒤 `{"ok":false,"error":"wired-rolled-back","value":{"rolledBack":true,"failed":[…],"saved":…,"check":…}}`를 돌려줍니다. 되쓰기를 확인하지 못하면 `wired-rollback-failed`(`rolledBack:false`)입니다. 쓰기 자체가 거절되고 값이 그대로면 `wired-write`(`changed:false`)입니다. 성공은 `{"changed":true,"rolledBack":false,"previous":…,"saved":…,"before":…,"check":…}`입니다.
- 한계: 원복은 helper 프로세스가 끝까지 살아 있어야 합니다. 이 유선 연결로 원격 접속(SSH, 원격 데스크톱) 중이면 변경 순간 접속이 끊기고, 세션 종료로 helper가 함께 끝나면 원복되지 않습니다(NetworkManager checkpoint 기반의 자동 원복은 아직 쓰지 않음). 원복 쓰기에도 polkit 인증이 다시 필요할 수 있어 취소하면 원복되지 않습니다. 재검사는 호스트 전체 상태라 같은 시각 다른 연결(Wi-Fi·VPN)의 변화도 실패로 볼 수 있으며, 게이트웨이가 ping에 답하지 않는 망에서는 그 항목을 요구하지 않습니다. 실제 NetworkManager·유선 장치에서는 아직 확인하지 않았습니다.

### 제어 센터 유선 연결 IP·DNS (`wired-settings`)

제어 센터의 **네트워크 정보**를 펼치면 그 아래에 `WiredSettingsCard`가 나타납니다. 데몬(`MARSHMALLOW_DAEMON`)이 없거나, system bus에 NetworkManager가 없거나, 유선(이더넷) 장치가 없으면 카드는 보이지 않습니다. 카드는 섹션을 펼칠 때 한 번 읽고, 닫으면 주소 정보를 버립니다.

- `--helper wired-settings read`: NetworkManager D-Bus에서 활성 연결이 있는 첫 유선 장치(없으면 첫 유선 장치)의 이름·상태·케이블 연결, 활성 프로필의 이름·UUID, 프로필의 IPv4 방식·주소·게이트웨이·DNS·`ignore-auto-dns`, 장치에 지금 적용된 IPv4·IPv6 주소·게이트웨이·DNS를 `{"ok":true,"value":{…}}` 한 줄로 돌려줍니다. 비밀값(`GetSecrets`)은 읽지 않습니다. 802.1X 프로필은 비밀값을 되쓸 수 없어 `unsupported-profile`로 읽기만 합니다. IPv6는 읽기 전용입니다.
- `--helper wired-settings apply REQUEST`: `REQUEST`는 `interface`·`uuid`·`mode`(`auto` 자동(DHCP), `auto-dns` 자동 주소 + 직접 DNS, `manual` 수동)·`address`·`prefix`·`gateway`·`dns`(최대 3개) 일곱 필드의 JSON입니다. 다른 필드나 형식이 어긋나면 아무것도 하지 않습니다. 주소·서브넷·게이트웨이·DNS 검사는 Rust(`wired_settings.rs`)와 셸(`WiredSettingsLogic.js`)이 같은 오류 코드로 합니다.
- 순서: 현재 프로필 전체를 메모리에 보관 → `Settings.Connection.Update2`로 `ipv4`의 방식·주소·게이트웨이·DNS·`ignore-auto-dns`만 바꿔 **메모리에만** 씀(경로·DHCP 옵션 등 다른 키는 그대로) → 같은 장치에서 `ActivateConnection` → 최대 30초 안에 장치가 activated이고 IPv4 주소(수동이면 요청한 주소)를 갖는지 확인 → `confirm` 줄(`seconds: 20`)을 출력하고 stdin의 `keep`/`revert`를 기다림. `keep`만 `Save`로 디스크에 저장합니다. `revert`, 20초 무응답, stdin 종료(셸 종료)는 보관한 프로필을 되쓰고 다시 연결합니다. 연결 확인에 실패하면 확인 질문 없이 곧바로 되돌립니다. helper가 확인 중에 죽어도 디스크의 프로필은 바뀌지 않았으므로 NetworkManager를 다시 시작하면 이전 설정이 적용됩니다.
- 각 단계는 `{"phase":"authorizing"|"verifying"|"confirm"|"done",…}` 한 줄입니다. 마지막 `done`의 `result`는 `kept`, `kept-unsaved`, `reverted`, `revert-failed`, `unchanged`이고 `error`에 `denied`·`cancelled`·`auth-timeout`·`activation-failed`·`no-address`·`timeout`·`closed`·`profile-changed` 등을 붙입니다.
- 권한은 NetworkManager의 polkit 확인에 맡기며 모든 쓰기에 interactive authorization 플래그를 붙입니다. 거절·취소는 한 번 알리고 다시 시도하지 않습니다.
- 한계: 이 유선 연결로 원격 접속 중이면 다시 연결하는 순간 끊길 수 있습니다. 되돌리기 쓰기에도 polkit 인증이 다시 필요할 수 있습니다. 수동 주소는 한 개, DNS는 3개까지만 다루며, 주소가 여러 개인 수동 프로필은 주소 목록이 요청한 한 개로 바뀝니다(경로·DHCP 옵션 등은 그대로). 위 `wired-status`/`wired-ipv4`(nmcli 기반)와는 별개이며 카드는 `wired-settings`만 씁니다. 실제 NetworkManager·유선 장치에서는 아직 확인하지 않았습니다(사설 dbus-daemon의 가짜 NetworkManager로만 검사).

### 계정 목록과 키 저장소 상태 helper

Rust 데몬의 `--helper`에 계정·키 저장소 관측 동사를 추가했습니다. 모두 `{"ok":true,"value":{...}}` 또는 `{"ok":false,"error":코드,"message":...}` 한 줄을 출력합니다. 셸 연결은 남아 있습니다.

- `accounts`: system bus의 AccountsService(`org.freedesktop.Accounts`)에서 일반 사용자의 `uid`, 이름(`name`), 실명(`realName`), 아이콘 경로(`icon`, 실제 파일일 때만), 관리자 여부(`admin`), 잠김(`locked`), 현재 사용자 여부(`current`), `lastAdmin`을 읽습니다. 관리자가 한 명이거나 잠기지 않은 관리자가 한 명뿐이면 그 관리자를 `lastAdmin`으로 표시합니다. logind에서 사용자별로 닫히는 중이 아닌 사용자 세션 수(`sessions`)를 붙이며, logind를 읽지 못하면 0이 아닌 `null`과 `sessionsKnown: false`를 돌려줍니다. `currentUser`, `adminCount`도 함께 줍니다. 시스템 계정은 제외합니다. 서비스가 실행 중이 아니면 시작시키지 않고 `accounts-unavailable`(값의 `activatable`은 요청 시 시작 가능 여부)를, 형식이 어긋나거나 이름·uid가 중복되면 `accounts-unconfirmed`를 돌려줍니다.
- `account-tools`: 암호 변경·사용자 관리를 맡길 호스트 도구(`gnome-control-center user-accounts`, `systemsettings kcm_users`, `kcmshell6 kcm_users`, `lxqt-admin-user`, 터미널용 `passwd`)의 설치 여부와 고정 실행 인자, 맡는 작업(`password`, `users`)만 알려 줍니다. 아무것도 실행하지 않습니다.
- `account-password-open --confirm`: 자기 계정의 암호를 바꾸도록 `account-tools` 목록 중 창으로 여는 첫 번째 설치된 도구(`gnome-control-center user-accounts`, `systemsettings kcm_users`, `kcmshell6 kcm_users` 순, `PATH`의 절대 경로만)를 고정 인자로 엽니다. 이전·새 암호는 그 도구 안에서 PAM이 직접 묻고, 데몬은 암호를 인자·stdin·환경 변수 어디로도 받거나 넘기지 않습니다. 연 것만 `{"requested":true,"tool":ID,"outcome":"unverified"}`로 보고하며 암호가 실제로 바뀌었는지는 알 수 없습니다. 창 도구가 없으면 터미널을 대신 열지 않고 `password-tool-unavailable`(값 `terminal`: `passwd` 설치 여부, `command: ["passwd"]`)로 직접 연 터미널에서 `passwd`를 실행하라고 안내합니다. 실행에 실패하면 `password-tool-open-failed`입니다. 다른 사용자의 암호를 바꾸는 동사는 없습니다(AccountsService `SetPassword`는 데몬이 암호 해시를 다뤄야 하므로 만들지 않음). 그런 변경은 호스트 도구에서 직접 합니다.
- `account-admin USER grant|revoke --confirm`: AccountsService 사용자 객체의 `SetAccountType`(0 일반, 1 관리자)을 interactive authorization 플래그로 한 번 호출해 polkit 인증 창에 맡깁니다. 요청 직전에 `FindUserByName`으로 대상을, `ListCachedUsers`로 전체 목록을 새로 읽어(셸이 보여 준 목록으로 판단하지 않음) 판정합니다. UID 1000~60000의 일반 계정만 대상이며 루트·시스템·동적 계정은 `account-admin-system`입니다. 회수(`revoke`)는 대상이 `accounts`의 `lastAdmin`과 같은 기준으로 로그인할 수 있는 마지막 관리자이면(관리자가 한 명뿐이거나, 잠기지 않은 관리자가 대상 하나뿐) 자기 자신이라도 `last-admin`으로 거절합니다. 이미 원하는 상태면 요청하지 않고 `changed: false`를 돌려줍니다. 요청 뒤 같은 객체를 다시 읽어 바뀐 것이 보일 때만 `{"name","uid","admin","changed":true}`로 성공하며, 거절·취소는 `account-admin-denied`, 서비스 오류는 `account-admin-failed`, 확인하지 못하면 `account-admin-unconfirmed`(읽은 상태가 있으면 값으로 첨부)입니다. 같은 사용자의 동시 변경은 `XDG_RUNTIME_DIR`의 잠금 파일로 막고(`account-admin-busy`), 서비스가 실행 중이 아니면 시작시키지 않고 `accounts-unavailable`입니다. 관리자 그룹 변경은 그 뒤 시작하는 세션부터 적용되며 실행 중인 세션은 건드리지 않습니다.
- `keyring-status`: session bus의 Secret Service(`org.freedesktop.secrets`)가 없으면 `state: "absent"`(시작시키지 않음, `activatable` 포함), 있으면 컬렉션별 ID·표시 이름·`locked`와 `default` 별칭을 읽어 기본 컬렉션 기준 `locked`, `unlocked`, `no-default`를 돌려줍니다. 항목·속성·비밀값은 나열하거나 읽지 않습니다.
- `keyring-lock ID --confirm`: 표시된 컬렉션 하나만 잠그고 같은 서비스 소유자에서 다시 읽어 잠김을 확인합니다. 서비스가 확인 창을 요구하면 그 창을 닫고 `keyring-lock-prompt`로 거절하며, 결과를 확인하지 못하면 `keyring-lock-unconfirmed`, 여전히 열려 있으면 `keyring-lock-failed`입니다. `--confirm`이 없으면 요청으로 받지 않습니다. 잠금 해제는 만들지 않으며 서비스 자체의 암호 창에 맡깁니다.

이 helper는 암호를 받거나 바꾸지 않고, 사용자를 만들거나 지우지 않습니다. 관리자 권한은 확인한 `account-admin` 요청에서만 AccountsService에 맡깁니다. 인증은 호스트 도구와 PAM, AccountsService·polkit, 키 저장소 서비스가 직접 묻습니다. 사용자 전환은 아래 `session switch-user`입니다. 파싱과 판정(마지막 관리자, 대상 계정, 결과 확인)은 단위 테스트로 검사했고, `accounts.rs`에 암호·사용자 생성·삭제·세션 종료 호출이 없다는 것도 소스 검사 시험으로 고정했습니다. 실제 AccountsService·polkit 인증 창·logind·gnome-keyring·KeePassXC와 GNOME 46 이후 설정 패널 이름(`user-accounts`)은 실기기에서 확인하지 않았습니다.

### 사용자 전환

Rust `--helper`의 세션 동사에 다른 사람이 로그인할 수 있도록 로그인 관리자의 로그인 화면으로 넘기는 경로를 추가했습니다([session_switch.rs](../companion-shell/standalone/rust/src/session_switch.rs)). KWin 세션은 기존처럼 bridge.py가 담당하며 이 동사를 받지 않습니다. 셸 연결은 [제어 센터의 사용자 전환](#사용자-전환-제어-센터)에 있습니다.

- 경로: GDM(`org.gnome.DisplayManager`)이 실행 중이면 `/org/gnome/DisplayManager/LocalDisplayFactory`의 Introspect에 `org.gnome.DisplayManager.LocalDisplayFactory.CreateTransientDisplay`가 있을 때만 그 메서드로 새 로그인 화면을 요청합니다. GDM이 없고 `org.freedesktop.DisplayManager`(LightDM, SDDM)가 실행 중이면 이 세션에 알려진 `XDG_SEAT_PATH`(`/org/freedesktop/DisplayManager/SeatN` 형식만)의 `CanSwitch`가 참일 때 그 좌석의 `SwitchToGreeter`를 부릅니다. 다른 좌석을 추측하지 않고, 어느 서비스도 조회만을 위해 시작시키지 않으며, 그 밖의 로그인 관리자는 `switch-user-unsupported`입니다.
- `session switch-user --check`: 읽기 전용입니다. `{"available","manager":"gdm"|"display-manager"|null,"localSession","locker"}`를 돌려줍니다. `available`은 이 프로세스의 logind 세션이 활성·로컬이고 경로가 있을 때만 참입니다. `locker`는 swaylock 잠금 도구가 있는지이며, 셸 자체 잠금으로 전환할 수도 있으므로 `available`에 넣지 않습니다.
- `session switch-user --confirm`: 경로와 로컬 세션을 먼저 확인하고(없으면 잠그지도 않음) 기존 절전 전 잠금과 같은 방식(swaylock `--ready-fd` 준비 신호와 프로세스 생존 확인)으로 잠근 뒤, 같은 logind 세션과 같은 로그인 관리자 소유자인지 다시 확인하고 잠금이 살아 있을 때만 한 번 요청합니다. 잠금 도구가 없으면 `lock-unavailable`, 잠금을 확인하지 못하면 `switch-user-lock-unconfirmed`, 그 사이 세션이나 소유자가 바뀌면 `switch-user-changed`, 로그인 관리자가 거절하면 `switch-user-failed`, 10초 안에 답이 없으면 `switch-user-unconfirmed`입니다. 잠금 이후의 거절은 잠금을 풀지 않습니다. 성공은 `{"requested":true,"manager":...,"locked":true}`이며 실제 화면 전환까지 확인하지는 않습니다.
- `session switch-user-locked SHELL --confirm`: 셸이 이미 자체 잠금(LockRouter.qml)을 걸었을 때 `qs ipc ... lockState`가 `secure`(컴포지터가 확인한 잠금)인지 요청 전후로 확인한 뒤 같은 방식으로 요청합니다.
- 다른 사용자 세션 보호: 이 동사는 logind의 `ActivateSession`·`ActivateSessionOnSeat`로 남의 세션을 직접 열지 않고 `SwitchToUser`·`SwitchToGuest`도 쓰지 않습니다. 다음 세션은 로그인 화면에서 그 사람이 인증해야 열립니다. `session_actions.rs`, `session_end.rs`, `session_switch.rs`, `accounts.rs`에 다른 세션을 종료·강제 종료·활성화·잠그는 logind 호출이 없고, 유일한 `Terminate`는 `session logout --confirm`이 `own_session` 확인 뒤 호출하는 자기 세션뿐이라는 것을 `session_switch_tests.rs`의 소스 검사 시험으로 고정했습니다. 사용자 삭제 기능은 없습니다.

실제 GDM·LightDM·SDDM의 전환 동작, 세션 환경에 `XDG_SEAT_PATH`가 전달되는지, 전환 후 돌아왔을 때의 잠금 해제는 실기기에서 확인하지 않았습니다.

### Wi-Fi 핫스팟

독립 세션의 제어 센터 Wi-Fi 목록 아래 **핫스팟**에서 이 컴퓨터의 인터넷 연결을 Wi-Fi로 나눌 수 있습니다. 데몬(`--helper hotspot status|secret|start|stop`)이 시스템 버스의 NetworkManager에 직접 요청하며, 데몬이 없으면 카드를 표시하지 않습니다. Marshmallow는 고정 UUID의 프로필 하나("Marshmallow 핫스팟": `802-11-wireless` mode `ap`, `ipv4.method shared`, WPA2 개인용 RSN/CCMP, 자동 연결 끔)를 처음 켤 때 만들고 이후 재사용합니다. 이름이나 암호를 바꿀 때만 같은 프로필을 갱신하고, 끄기는 활성 연결만 해제해 NetworkManager가 이전 Wi-Fi에 다시 연결하게 합니다(프로필은 지우지 않음).

- 장치: WirelessCapabilities의 AP 플래그가 있는 Wi-Fi 장치만 사용하며, 없으면 `ap-unsupported`, 장치가 없으면 `no-device`, Wi-Fi가 꺼져 있으면 `wifi-off`로 이유를 표시하고 켜지 않습니다. 쉬고 있는 AP 가능 장치를 우선하고, 연결 중인 장치를 써야 하면 켜기 전에 지금 연결이 끊긴다고 경고하며 버튼도 "연결 끊고 켜기"로 바뀝니다.
- 이름과 암호: 기본 이름은 호스트 이름에서 만든 `Hotspot-<호스트>`(ASCII, 32바이트 이하)이고, 처음에는 데몬이 만든 12자 무작위 암호(`xxxx-xxxx-xxxx`, 혼동되는 0/o·1/l/i 제외)를 가린 채 채웁니다. **보기/숨김**으로 확인하고 바꿀 수 있으며, 이름은 UTF-8 1~32바이트, 암호는 인쇄 가능한 ASCII 8~63자만 보냅니다. 저장된 프로필이 있으면 암호 칸은 비어 있고(비워 두면 저장된 암호 유지), 사용자가 보기를 눌렀을 때만 `GetSecrets`로 읽습니다.
- 암호 처리: 시작 요청의 암호는 helper 프로세스의 일회용 환경 변수로만 전달되고, 데몬은 읽자마자 지운 뒤 AddConnection/Update 한 번에만 실어 보냅니다. NetworkManager 프로필(psk-flags 0) 외에 셸 설정, 명령 인자, 응답, 로그에 남기지 않습니다.
- 권한: 쓰기는 NetworkManager의 polkit 인증을 거칩니다. 거부되거나 인증 창을 닫으면 NetworkManager가 둘을 구분해 알려주지 않으므로 "권한이 확인되지 않아…"로 함께 알리고, 폼을 유지한 채 자동으로 다시 시도하지 않습니다.
- 범위 밖: 접속 기기 수(NetworkManager가 제공하지 않음), WPA3(SAE) 전용 핫스팟, 802.1X, 장치별 공공망 로그인 안내는 후속 작업입니다. 검증은 `hotspot_tests.rs`의 private dbus-daemon 모의 NetworkManager와 QML·JS 테스트이며, 실제 드라이버의 AP 모드·동시 동작(STA+AP)과 polkit 창은 실기기에서 확인이 필요합니다.

### 네이티브 작업 관리자 배포

독립 설치 번들은 네이티브 앱 코드·QML·디자인 토큰을 포함합니다. 배포판 시스템 Python(/usr/bin/python3)의 PySide6 Qt Quick/Controls2 런타임은 별도 준비해야 합니다. `python3 touch_session.py install --standalone --task-manager --apply`로 관리 런처를 선택적으로 설치하고, 기존 update/remove/recover로 관리합니다. 기존 독립 설치는 update 후 해당 install 옵션을 추가하세요. 수동 등록 및 수정된 런처는 보존되며 Plasma 번들은 변경하지 않습니다. `--session-bin-dir`를 함께 쓰는 설치(노트북 설치기)는 작업 관리자를 포함한 내장 앱 메뉴 항목도 같은 설치 기록으로 관리합니다. `--no-menu`는 등록을 끄고 이 선택을 설치 기록에 남기며, update에서는 설치기가 등록하고 수정되지 않은 항목만 제거합니다. `update --menu`로 다시 켭니다. 실행 중인 네이티브 앱은 종료 후 설치 변경을 적용하세요. 자세한 의존성과 제한: [네이티브 앱 README](../apps/native/README.ko.md).

### 시스템·펌웨어 업데이트 상태 조회 (읽기 전용)

제어 센터의 [시스템 업데이트](UPDATES.ko.md#운영체제와-펌웨어-업데이트-상태)는 항목을 펼치거나 다시 확인할 때 `marshmallow-daemon --helper system-updates`로 [패키지·보안·펌웨어 업데이트 수와 펌웨어 재시작 대기](../companion-shell/standalone/rust/src/system_updates.rs)를 읽습니다. 설치와 적용은 배포판 도구에 맡깁니다. [셸 번들 갱신](UPDATES.ko.md)과는 별개입니다.

`marshmallow-daemon --helper system-updates --details`는 [상세 조회](../companion-shell/standalone/rust/src/system_update_details.rs)용입니다. PackageKit·fwupd와 전원·재부팅 상태를 다음 JSON 한 줄로 출력합니다(`{"ok":true,"value":{"schemaVersion":1,...}}`, [OS-03·36](MODERN-OS-FOUNDATION.ko.md)).

- `packages`: 백엔드 이름·PackageKit 버전, 마지막 캐시 갱신 후 경과 시간(`cacheAgeSeconds`, 기록이 없으면 null), `GetUpdates` 결과의 개수와 종류별 집계(security·bugfix·enhancement·important·critical·low·normal·blocked), 중요도순 최대 200개 행(이름·버전·아키텍처·종류·심각도), 오프라인 업데이트 준비·예약 상태(`offline`). 보류(blocked) 항목은 개수에서 뺍니다.
- `firmware`: fwupd 버전, 서명 검증 없는 펌웨어 거부 여부(`onlyTrusted`), 새 릴리스가 있는 장치별 현재·새 버전, 긴급도, 원격 저장소 이름(`lvfs` 등), fwupd가 확인한 페이로드·메타데이터 서명(`trusted`), 차단 여부, AC 전원 필요·배터리 기준, 재부팅·종료 필요, 현재 전원으로 진행 가능한지(`power`: ok·connect-ac·battery-low), 재부팅을 기다리는 펌웨어(`pendingReboot`).
- `power`: UPower의 AC·배터리 여부와 배터리 잔량. `reboot`: `/run/reboot-required`(Debian·Ubuntu), 예약된 오프라인 업데이트, 대기 중인 펌웨어 중 보고된 이유. `pending: false`는 "보고된 이유 없음"이며 재부팅이 필요 없다는 보증이 아닙니다.
- 각 부분의 `state`는 `updates-available`, `up-to-date`, `unavailable`(서비스·인터페이스 없음), `permission-denied`, `timeout`, `failed`(서비스 오류 번호가 있으면 `serviceError`) 중 하나입니다. 한 서비스가 느리거나 없어도 다른 부분은 따로 답합니다. 전체는 약 25초 안에 끝나며 셸의 45초 제한보다 짧습니다.

캐시 갱신(`RefreshCache`), 다운로드, 설치, 예약은 하지 않습니다. PackageKit에는 `cache-age` 최댓값, `background=true`, `interactive=false` 힌트를 주어 네트워크와 인증 창을 쓰지 않게 하지만, 캐시가 아예 없는 백엔드는 첫 조회에서 메타데이터를 받을 수 있습니다. 시간 초과 시 이 조회가 만든 트랜잭션만 취소합니다. 요청할 때마다 PackageKit·fwupd를 D-Bus 활성화하므로 셸이 주기적으로 부르지 말고 사용자가 열 때만 부릅니다. fwupd의 원격 저장소 식별자는 표시하지만 패키지 저장소 이름, 장치 ID·시리얼, 머신 ID, 경로, 오류 문구는 출력하지 않습니다. 열거형 값(PackageKit `PkInfoEnum`·역할 번호, fwupd 장치·문제·릴리스 플래그)은 각 프로젝트의 공개 헤더 기준이며, 실제 PackageKit 백엔드(dnf·apt 등)와 fwupd 장치에서의 결과는 아직 확인하지 않았습니다. 해석 로직은 `system_update_details_tests.rs` 단위 테스트로 검사합니다.

## 반복 시작 실패 보호 및 진단 전용 안전 모드 (OS-08 1단계)

독립 셸의 `standalone/start.sh --run`은 현재 사용자 소유 Wayland 소켓의 식별자를 기준으로 같은 세션의 시작 요청을 직렬화합니다. 30초 이내 비정상 종료가 최근 120초 동안 3번 발생하면 다음 일반 실행은 종료 코드 76으로 거절합니다. 정상 종료, 의도적인 HUP/INT/TERM 종료 및 30초를 초과한 실행은 초기 실패 연속 기록을 해제합니다. 120초가 지난 실패 기록은 다음 조회에서 제외됩니다. 자동 재시작하지 않습니다.

```sh
sh companion-shell/standalone/start.sh --recovery-status
sh companion-shell/standalone/start.sh --safe-mode
sh companion-shell/standalone/start.sh --retry
```

- `--recovery-status`: 현재 Wayland 소켓의 ready/blocked/active와 최근 초기 실패 수를 JSON으로 조회합니다. active일 때 실패 수는 null입니다. 기록을 만들거나 수정하지 않습니다.
- `--safe-mode`: 기존 doctor의 읽기 전용 환경 점검만 실행합니다. TTY에서 Wayland 및 qs/데몬 없이 사용할 수 있습니다(진단 실패는 비정상 종료 코드). 그래픽 안전 셸이나 잠금 우회가 아닙니다. 설정, compositor, 데몬을 시작하거나 재설정하지 않습니다.
- `--retry`: 문제를 해결한 뒤 차단 상태에서도 일반 셸을 명시적으로 한 번만 시작합니다. 다시 실패하면 기록을 유지합니다.

기록은 사용자 전용 XDG_RUNTIME_DIR 아래 mm-start- 식별자 디렉터리의 1KiB 이내 JSON에 최근 최대 세 개의 monotonic 시간만 저장합니다. 개인 경로/명령/환경/창 제목은 수집하지 않습니다. no-follow, 소유권, 권한, 크기 및 schema 검증, 원자적 교체, 비차단 flock을 적용하며 손상 기록은 덮어쓰지 않습니다. 손상 시 새 세션에서 재시도하거나 해당 런타임 기록을 별도로 확인하세요. 보호 실행 중 다른 보호 시작은 코드 75로 거절합니다. 신호는 직접 실행한 자식에게만 전달하고 강제 종료하지 않습니다.

보호 범위는 독립 진입점의 정상적인 자식 종료 관측입니다. 진입점 사전 검사 실패, 프로세스 강제 종료로 보호기가 함께 사라진 경우, compositor 재생성, 직접 공용 start.sh/qs 실행 등은 집계하지 못합니다. 실제 compositor/Quickshell 충돌과 복구 UI는 후속 검증·구현 대상이며 기존 compositor supervisor, sleep guard, Plasma 진입점은 유지합니다.

## 최소 그래픽 복구 화면 (OS-08 2단계)

```sh
sh companion-shell/standalone/start.sh --recovery-ui
```

이미 실행 중인 Wayland compositor에서 일반 앱 창으로 엽니다. Python 3, PySide6 Qt Quick/Qt Quick Controls 및 Qt Wayland 플러그인이 필요합니다. Quickshell, Rust 데몬, 사용자 테마/설정, 셰이더, 플라스마 서비스에 의존하지 않습니다. 고정 딸기우유 기본 팔레트·48 논리 px 주요 조작 영역·소프트웨어 렌더링을 사용합니다. 인증 화면이나 화면 잠금을 대체하지 않습니다.

최근 초기 종료 수 및 보호 상태를 표시하고 2초마다 읽기 전용으로 새로 고칩니다. 환경 점검 버튼은 기존 doctor --json을 비동기로 한 번 실행합니다(15초 제한, 64KiB 결과 상한, 필수/선택/미확인 집계, plain text). 정상 검사와 필수 전제 누락을 구분하며, 형식 오류나 시간 초과는 터미널 진단을 안내합니다. 다른 셸이 실행 중이거나 세션/기록이 확인되지 않으면 재시도를 막습니다. 사용자가 체크박스를 확인하고 다시 실행 버튼을 눌렀을 때만 UI가 닫히고 기존 --retry 진입점으로 전달합니다. 실행 직전 소켓과 보호 상태를 다시 검사합니다. 창 닫기만으로 재시작하지 않습니다. 설치 번들에서는 UI 수명 동안 공유 잠금을 사용합니다. 자동 시작/설정 변경/로그 저장/강제 compositor 종료/권한 상승은 없습니다.

Qt Wayland 또는 compositor 자체가 없으면 그래픽 복구 화면을 실행할 수 없습니다. TTY에서 기존 `--safe-mode`를 사용하세요. 오류 시 그래픽 셸이 자동으로 전환되는 기능은 아직 없으며, 재시도 결과는 실행 터미널에서 확인합니다.

## 수동 설정 스냅샷 및 선택적 복원 (OS-08 3단계)

기존 Config의 .last-good 전체 복구와 별개로 여러 시점의 설정을 수동 보관합니다. 모든 마시멜로/Quickshell 창과 셸을 닫은 후 동일한 로그인 사용자의 터미널 또는 TTY에서 실행하세요. sudo 금지. XDG_CONFIG_HOME과 XDG_RUNTIME_DIR는 셸에서 사용한 것과 동일해야 합니다.

```sh
python3 -B companion-shell/standalone/settings_snapshots.py create
python3 -B companion-shell/standalone/settings_snapshots.py list
python3 -B companion-shell/standalone/settings_snapshots.py preview SNAPSHOT_ID appearance
python3 -B companion-shell/standalone/settings_snapshots.py restore SNAPSHOT_ID appearance --token PREVIEW_TOKEN --apply
```

SNAPSHOT_ID와 PREVIEW_TOKEN은 실제 create/list 및 preview JSON 결과로 대체합니다. 여러 그룹을 함께 선택할 수 있습니다.

| 그룹 | 선택 복원 대상 |
| --- | --- |
| appearance | 팔레트, 밝기 모드와 야간 시작/종료 시간, 글꼴 |
| accessibility | 글자 배율, 고대비, 투명도 줄이기 |
| graphics | 애니메이션 활성화, 움직임 줄이기, 페이드, 그래픽 품질, 배터리 그래픽 정책 |

현재 및 스냅샷의 schemaVersion이 모두 5인 유효 JSON일 때만 복원합니다. 저장된 그룹의 허용 필드만 복원하고, 없는 필드는 삭제하지 않습니다. 메모/할 일/잠금/전원/알림 정책 및 알 수 없는 필드는 복원 대상이 아닙니다. 선택하지 않은 JSON 값은 유지하며 파일 포맷/공백은 달라질 수 있습니다. 정밀도 손실 가능성이 있으면 거부합니다. 손상된 원본이나 미래 schema 전체 복원은 기존 .last-good 절차를 사용하세요.

스냅샷은 XDG_CONFIG_HOME(기본 ~/.config)의 marshmallow-settings-snapshots/에 파일 0600, 디렉터리 0700으로 보관합니다. **스냅샷에는 메모 등 개인 데이터가 포함된 전체 설정 원본이 들어갈 수 있으므로 공유하지 마세요.** 최대 32개, 각 4MiB. 기존 스냅샷을 자동 삭제하지 않으며 한도 도달 시 수동 보관 후 재시도합니다. list의 fileEligible는 파일 형태/권한/크기 검사이며 JSON 유효성 보장은 아닙니다. 미리보기에는 변경 필드 이름과 원본/스냅샷/그룹에 묶인 토큰만 출력합니다. 적용 직전 바뀐 파일은 거부하고, 원본을 바이트 그대로 새 스냅샷에 먼저 보관한 뒤 원자 교체합니다. .last-good 파일은 직접 수정하지 않습니다.

동일 XDG_RUNTIME_DIR의 보호된 독립 셸 시작은 공유 잠금, 스냅샷 생성/복원은 배타 잠금을 사용합니다. 직접 실행한 구형 qs/quickshell 프로세스는 같은 UID의 /proc comm으로 최선의 검사를 수행하지만 외부 실행/동일 UID 쓰기를 원자적으로 차단하지는 못합니다. 모든 셸을 종료한 오프라인 상황에서만 사용하세요. 이번 단계는 CLI이며 그래픽 복구 창의 스냅샷 조작 UI는 후속입니다.

## 복구 창에서 설정 스냅샷 관리 (OS-08 3단계 후속)

`standalone/start.sh --recovery-ui`의 설정 스냅샷을 펼쳐 현재 설정 보관 또는 목록 불러오기를 선택합니다. 보관 시점과 외형/접근성/그래픽 그룹을 직접 선택하고 복원 미리보기를 실행합니다. 미리보기에는 변경되는 필드 이름만 표시합니다. 확인 체크 후 복원 버튼을 눌렀을 때만 적용합니다. 그룹·목록·선택·세션 상태가 바뀌면 이전 미리보기와 확인은 무효화됩니다. 원본/스냅샷이 변경된 경우에도 기존 토큰 검증이 적용을 거절합니다.

CLI와 동일한 Store를 사용하므로 파일·스키마·권한·잠금·백업 상한 및 사전 원본 보존 규칙은 동일합니다. 현재 스냅샷 생성/복원은 모든 셸을 닫아야 합니다. 진단 또는 스냅샷 작업 진행 중에는 셸 재시작과 중복 작업을 금지합니다. 파일 작업은 단일 worker에서 실행하며 완료 전 창 닫기를 제한합니다. 외부 종료 시에도 worker 종료를 기다립니다. 커널 I/O 자체의 완료 기한은 보장하지 않습니다. 완료/실패 안내 후 명시적으로 목록을 다시 불러오세요. 개인 설정값이나 미리보기 토큰은 QML에 전달하지 않습니다. 현재 설정이나 스냅샷이 손상된 경우 기존 .last-good 복구 경로를 이용하세요. 일반 셸 재실행은 별도로 확인해야 합니다.

## 개인 파일 예약 백업과 다른 위치 복원 (60번)

선택한 개인 폴더를 외장 디스크 등 대상 폴더에 시각별 스냅샷으로 보관하는 CLI입니다. Python 표준 라이브러리만 사용하며 rsync 등 외부 도구, 권한 상승, 네트워크 전송은 없습니다. sudo 없이 일반 로그인 사용자로 실행하세요.

```sh
F=companion-shell/standalone/file_backup.py
python3 -B $F configure --source "$HOME/Documents" --source "$HOME/Pictures" \
    --target /run/media/$USER/BACKUP --schedule daily --keep 7   # --add-source/--remove-source, --require-mount
python3 -B $F config
python3 -B $F run                      # 지금 한 번 백업
python3 -B $F status                   # 마지막 성공·실패·누락, 다음 점검 기준, 스냅샷 목록 JSON
python3 -B $F status --check-timer     # 실제 사용자 타이머와 서비스 상태 조회(읽기 전용)
python3 -B $F install-timer            # systemd --user 유닛 파일만 작성
python3 -B $F remove-timer
```

**복원 전에 파일과 여유 공간을 확인하려면** 아래처럼 원본과 다른 위치에 만들 새 폴더를 `--check-to`로 지정하세요. 아직 복원하지 않습니다. 파일 대신 폴더를 지정하면 그 안의 파일을, 경로를 생략하면 모든 원본 폴더를 계산합니다.

```sh
python3 -B "$F" restore latest-complete "$HOME/Documents/보고서 1.txt" --check-to "$HOME/복원-확인"
```

- `selectedFiles`와 `selectedBytes`는 **선택한 파일 수와 논리 크기의 합**입니다. `snapshotFiles`와 `snapshotBytes`는 백업 전체의 기록입니다. `availableBytes`는 새 폴더의 상위 폴더(이미 있는 빈 폴더라면 해당 폴더)에서 일반 사용자가 쓸 수 있는 바이트 수입니다.
- `--check-to`는 공간이 부족해도 조회를 마치면 종료 코드 0입니다. **`spaceStatus`를 확인하세요.** `shortfall`이면 더 작은 폴더만 선택하거나 다른 저장 장치를 지정하세요. `unknown`이면 용량을 확인하지 못한 것이며 `availableBytes`는 null입니다. `estimate`도 공간을 예약하거나 복원 성공을 보장하지 않습니다. 실제 할당 단위, 폴더 정보, 사용자별 할당량과 다른 작업에 따라 쓰기가 실패할 수 있습니다.
- 복원 위치를 아직 정하지 않았다면 `--check-to 폴더` 대신 `--preview`를 쓰세요(`unchecked`). 두 미리보기 모두 폴더를 만들거나 파일을 복사하지 않습니다. 백업 이후 파일 내용이 손상됐는지까지 검사하지는 않습니다.

**미리 본 버전으로 복원하려면** 결과의 `created`(백업 시각, UTC)를 확인하고 아래 `SNAPSHOT_ID`를 `snapshot` 값으로 바꾸세요. `latest-complete`를 다시 쓰면 그사이 만들어진 다른 성공본이 선택될 수 있습니다.

```sh
python3 -B "$F" restore SNAPSHOT_ID "$HOME/Documents/보고서 1.txt" --to "$HOME/복원-확인"
```

- `--to`는 공간을 다시 확인합니다. 선택한 파일의 논리 크기가 사용 가능 용량보다 크면 폴더 생성·복사 전에 중단합니다. 용량을 알 수 없을 때는 복원을 시도합니다. 파일 시스템이 읽기 전용이거나 복원 위치에 쓸 권한이 없으면 `--check-to`와 `--to` 모두 거절합니다.
- `latest-complete`는 등록한 저장 장치에서 **현재 원본 폴더 목록과 일치하는 성공본**을 최신 ID부터 찾습니다. 폴더를 등록한 순서는 무관합니다. 더 최근의 불완전한 백업이나 성공 여부를 알 수 없는 구버전은 고르지 않습니다. 같은 폴더를 더 최근에 불완전하게 백업했다면 `newerPartial`에 그중 최신 ID가 표시됩니다. 해당 ID로 필요한 파일만 복원할 수도 있습니다. 선택한 성공본의 색인이나 파일이 누락되면 조용히 더 오래된 버전으로 바꾸지 않고 중단합니다.
- `status`의 `snapshots[].id`로 불완전한 사본의 남은 파일이나 예전 폴더의 파일도 직접 골라 복원할 수 있습니다. 이때 `result`는 원래 백업 결과이고, `currentSources`는 지금 설정한 원본 폴더 목록과의 일치 여부입니다.
- `--preview`, `--check-to`, `--to` 중 하나만 지정하세요. `latest-complete`에는 **아직 없는** 복원 폴더를 지정해야 합니다. 특정 ID를 지정할 때만 본인 소유의 빈 폴더도 허용합니다. 기존 파일은 덮어쓰지 않습니다.

**설정과 백업 결과 읽기**

- 설정: `$XDG_CONFIG_HOME/marshmallow/file-backup.json`(기본 ~/.config, 0600, 임시 파일 fsync 후 rename). 원본 폴더 최대 32개, 서로 포함 금지, 원본 폴더 자체가 심볼릭 링크면 실제 경로를 요구합니다. 대상이 원본 안에 있거나 원본이 대상 안에 있으면(심볼릭 링크 해석 후 포함) 설정과 실행 모두 거절합니다. 주기는 daily/weekly/manual, 보관 개수는 1~365.
- 상태: `$XDG_STATE_HOME/marshmallow/file-backup-state.json`(기본 ~/.local/state)에 마지막 성공/실패/누락 시각(UTC ISO), 마지막 결과·사유·스냅샷 ID와 설정 범위의 SHA-256 지문을 기록합니다. 범위가 달라진 뒤 첫 백업이 성공하기 전까지 이전 성공 시각 하나를 따로 보관할 수 있습니다. 파일 이름 목록은 기록하지 않습니다.
- **저장 장치나 원본 폴더를 바꿨다면 새로 백업하세요.** 예를 들어 디스크 A에 복사한 뒤 대상을 빈 디스크 B로 바꾸면, A에서 성공한 시각은 B의 성공 기록이 아닙니다. `status`의 `historyScope`는 현재 대상 경로·등록된 저장소 식별자·원본 폴더 목록이 모두 같을 때만 `current`입니다. 폴더 순서·보관 개수·예약 주기만 바꿔도 같은 범위입니다. 다른 범위이거나 범위가 없는 구버전 기록은 `prior`, 기록 없음은 `none`, 읽거나 검증할 수 없으면 `unknown`입니다. 현재 범위가 아니면 `lastSuccess`는 null입니다. 설정을 바꾸거나 상태를 조회해도 이전 사본은 지워지지 않습니다. 이 구분은 기록을 대조한 결과이지, 현재 디스크 연결이나 파일 무결성 확인이 아닙니다.
- 대상 연결 누락: 대상 폴더가 없거나, `--require-mount`인데 마운트 지점이 아니거나, 첫 백업 때 대상의 `marshmallow-backup/.backup-id`에 기록한 식별자가 맞지 않으면(디스크를 분리해 빈 마운트 지점만 남은 경우 포함) 백업 대상에는 쓰지 않습니다. 수동 `run`은 `{"result":"missing","reason":...}`을 출력하며, 누락 시각을 로컬 상태에 남기고 종료 코드 75로 끝납니다. 설정에서 대상을 바꾸면 식별자를 다시 등록합니다.
- 스냅샷: `대상/marshmallow-backup/snapshots/YYYYMMDDTHHMMSSZ[-N]/<폴더이름-해시8>/...`. 같은 초에 여러 번 실행하거나 시스템 시계가 뒤로 가도 새 ID는 이전 ID보다 뒤에 오도록 만듭니다. **실제 백업 시각은 ID가 아니라 `status`의 `snapshots[].created`(UTC)**를 확인하세요. 중단된 작업의 `.partial-*` 임시 폴더는 목록·복원 대상이 아니며 다음 실행 때 정리합니다.
- 직전 스냅샷과 크기·수정 시각(ns)·권한이 같으면 비공개 임시 폴더에 먼저 하드링크를 걸어 원본과 이전 사본을 대조합니다. 변경 없는 파일은 양쪽을 각각 한 번씩 끝까지 읽고 **내용이 같으며 파일과 경로가 그대로일 때만** 링크를 유지합니다. 이전 사본이 다르거나 읽을 수 없거나 링크를 만들 수 없으면 원본을 새로 복사합니다. 변경이 적을 때도 읽기 비용이 들며, 백업 뒤의 손상을 고치지는 않습니다. 하드링크된 사본 하나를 직접 수정하면 다른 사본도 바뀔 수 있으니 다른 위치에 복원해서 편집하세요. 파일 0600/0700, 폴더 0700으로 보관하며 원래 권한·수정 시각은 index.json에 남겨 복원 때 적용합니다. 심볼릭 링크는 따라가지 않으며 FIFO·소켓·장치 파일도 건너뜁니다. 이런 제외는 백업 오류로 세지 않습니다.
- **직전 백업의 색인(`index.json`)이 없거나 손상된 경우**: 이전 파일을 하드링크로 재사용하지 않고 원본에서 새로 복사합니다. 이때 수동 `run` 결과에 `previousIndexUnavailable: true`가 표시됩니다. 이전 사본을 고치지는 않습니다. 색인을 검증할 수 없는 사본은 이후에도 보관 개수에서 제외하고 자동으로 지우지 않으므로 평소보다 여유 공간이 더 필요할 수 있습니다.
- 직전 색인을 읽는 도중 디스크 입출력 오류가 나면 손상된 JSON으로 간주하지 않고 실패로 기록합니다. 복원은 백업 실행과 다릅니다. `latest-complete`로 고른 사본의 색인에 문제가 있으면 중단합니다. 특정 ID를 지정하면 색인이 없을 때도 남아 있는 파일을 구할 수 있지만, 깨진 JSON을 무시하거나 다른 버전으로 바꾸지는 않습니다.
- **불완전한 백업(`partial`)**: 읽지 못한 항목이나 복사 중 변경을 감지한 파일은 빼고, 정상적으로 복사한 파일은 해당 ID로 복원할 수 있습니다. `run` 결과의 `errorPaths`(최대 500개)와 `changedDuringCopy`(개수)를 확인하고, 읽기 권한을 점검하거나 편집을 마친 뒤 다시 백업하세요. 수동 `run`은 이때도 종료 코드 0이므로 JSON의 `result`를 확인하세요. `run --scheduled`는 종료 코드 2를 반환합니다. 같은 설정 범위의 마지막 성공 시각과 성공한 스냅샷 ID(`lastSuccess`, `lastSnapshot`)는 바뀌지 않습니다.
- **예약 실행 로그**: `run --scheduled`는 개인 파일 경로나 오류 상세 대신 `result`만 출력합니다. 표준 출력에는 `success`·`skipped`(종료 코드 0), `partial`(2), `missing`(75)이, 실행 실패 시 표준 오류에는 `{"result":"failure"}`(1)가 남습니다. 자세한 상태는 `status`로 확인하세요.
- `--keep`은 새 형식으로 만든 완전한 백업의 보관 개수입니다. 불완전한 백업은 완전한 백업을 밀어내지 않습니다. 읽지 못하는 파일이 하나라도 남아 있으면 모든 백업이 불완전해지므로, 불완전한 백업도 최근 것부터 보관 개수만큼 따로 남기고 그 뒤 완전한 백업이 보관 개수만큼 쌓이면 정리합니다. 저장 장치 오류로 읽을 수 없는 예전 백업은 개수에 넣거나 지우지 않으며 새 백업을 막지 않습니다. 예를 들어 색인이 온전한 경우 `--keep 1`이면 직전 성공본과 불완전한 백업을 함께 보관하다가 다음 성공 시 새 성공본만 남깁니다.
- 이전 형식에는 복사 중 변경 여부가 남아 있지 않습니다. 읽기 오류 기록이 있으면 `partial`, 없으면 `unknown`으로 표시합니다. 둘 다 목록에서 확인하고 복원할 수 있지만 보관 개수에 포함하거나 자동 삭제하지 않으므로 디스크 사용량이 늘 수 있습니다.
- 원본 폴더가 없거나 **새로 만드는 색인**이 크기 제한을 넘으면 새 스냅샷을 목록에 추가하지 않고 실패로 기록합니다. 같은 대상에 대한 동시 실행·복원은 `.lock` flock으로 거절합니다.
- `status`의 `alert`: `not-configured`, `prior`, `unknown`, `target-missing`, `partial`, `failed`, `never-run`, `overdue`(예정 시각 후 한 주기 이상 지남) 또는 null. `nextDue`는 마지막 성공 + 주기(첫 성공 전에는 현재 시각, manual이면 null)로 계산한 기준이며 실제 예약 시각이 아닙니다. `snapshots`는 대상이 연결되지 않았으면 null입니다.
- `timerInstalled`는 이전 버전과 같이 **타이머 파일 존재 여부만** 나타냅니다. `timer.state`는 현재 실행한 Python·스크립트 경로, XDG 설정과 주기를 기준으로 두 유닛을 대조합니다. `manual`은 수동, `timer-missing`·`service-missing`은 파일 누락, `service-mismatch`·`timer-mismatch`는 현 설치본과 불일치입니다. 폴더를 옮기기 전의 실행 경로인지 등을 먼저 확인하세요. `unit-unreadable`·`command-unavailable`은 파일 또는 실행 경로 확인이 필요합니다. 기본 `status`는 시스템 관리자에 연결하지 않아 파일이 맞아도 `not-checked`입니다.
- `status --check-timer`는 파일이 일치할 때만 `/usr/bin/systemctl --user show`로 서비스와 타이머를 조회합니다(각 2초 제한). `scheduled`는 현재 유닛이 로드되고 타이머가 활성화된 대기 상태이며 다음 발동 시각(`timer.nextTrigger`, UTC)을 확인한 경우입니다. **백업 자체의 성공은 `lastSuccess`로 따로 확인하세요.** `disabled`와 `inactive`는 각각 자동 시작이 꺼졌거나 동작 중이 아닌 상태, `not-loaded`·`unit-override`·`reload-needed`는 유닛 로드·재정의·재읽기 여부를 확인할 상태입니다. 사용자 관리자가 없거나 응답을 확인할 수 없으면 `unknown`이며 예약 실패로 단정하지 않습니다. `scheduled` 외에는 `timer.nextTrigger`가 null입니다. 조회는 파일을 고치거나 타이머를 시작·중지하지 않습니다.
- `restore`: 복원 폴더가 스냅샷/현재 설정의 원본 폴더 안이거나 백업 폴더 안이면 거절합니다. PATH는 원래 절대 경로(예: `$HOME/Documents/a.txt`) 또는 스냅샷 안 경로(`폴더이름-해시8/sub`)이며 생략하면 전체를 복원합니다. 결과 JSON의 `items[].diff`는 원본 현재 상태 기준 `added`(백업 뒤 생긴 항목), `removed`(백업에는 있으나 지금 없는 항목), `changed`(SHA-256 내용 또는 종류가 다름) 목록(각 최대 500개, `*Count`, `truncated`), `unchangedFiles`, `originalMissing`을 담습니다. 폴더는 `/`로 끝나고 `.`은 복원한 항목 자체입니다.
- 예약: `install-timer`는 daily/weekly일 때만 `$XDG_CONFIG_HOME/systemd/user/marshmallow-file-backup.{service,timer}`를 씁니다(OnCalendar, Persistent=true, RandomizedDelaySec=15min, oneshot·Nice·idle I/O, `run --scheduled`). 이 도구가 쓴 표시가 없는 같은 이름의 파일은 바꾸지 않습니다. systemctl은 실행하지 않으며 출력의 `nextSteps`(`systemctl --user daemon-reload`, `systemctl --user enable --now marshmallow-file-backup.timer`)를 직접 실행하세요. `remove-timer`는 타이머가 아직 enable 상태면 먼저 `systemctl --user disable --now marshmallow-file-backup.timer`를 안내하고 거절합니다. 유닛에는 실행한 파이썬과 이 파일의 절대 경로가 들어가므로 배포 폴더를 옮기거나 업데이트한 뒤 다시 실행하세요.

**백업에는 개인 파일 전체가 들어가며 암호화하지 않습니다.** 외장 디스크를 분실하면 내용이 노출될 수 있습니다. 독립 세션에서는 **설정 → 일반 → 파일 백업**을 펼쳐 예약 상태, 확인된 다음 실행 시각과 현재 설정의 마지막 성공 시각을 따로 볼 수 있습니다. ‘이전 기록만 있습니다’가 보이면 현재 폴더와 저장 장치로 다시 백업하세요. 설정 화면은 백업 디스크를 열지 않습니다. ‘확인 불가’는 예약이 꺼졌다는 뜻이 아닙니다. ‘다시 확인’은 정보만 읽으며, 저장 장치가 없었거나 최근 백업이 불완전하거나 실패한 경우의 안내를 확인할 수 있습니다. 백업 설정·실행·복원은 여전히 CLI를 사용하며 자동 알림은 제공하지 않습니다. 실제 외장 디스크 분리·재연결과 systemd 타이머 동작은 실기기에서 확인하지 않았습니다.

### 주변 Wi-Fi 이름·대역 필터

주변 Wi-Fi 찾기를 직접 실행하면 기존 연결 우선·신호 순서 및 이름/보안 종류별 대표 접속점 정책을 유지하면서, NetworkManager의 FREQ(MHz) 관측으로 2.4/5/6 GHz를 표시합니다. 이름이나 BSSID에서 대역을 추측하지 않으며 잘못된/상충하는 주파수는 미확인으로 둡니다. 이름 검색(NFKC·대소문자 무시)과 관측된 대역 필터로 현재 최대 40개 결과를 좁힐 수 있습니다. 별도 스캔을 실행하지 않으며, 필터로 가려진 다른 보안 종류도 저장 프로필 모호성 검사에서 제외하지 않습니다. 대역은 대표 접속점에 대한 관측이고 모든 AP/대역의 완전한 목록이나 특정 대역 고정 연결을 뜻하지 않습니다. 저장 프로필의 연결 정책, 암호 처리, BSSID 재검증은 기존 계약을 유지합니다. 닫기/재검색/라디오 끄기에서 필터를 초기화합니다. 실제 라디오 검증은 별도입니다.

근거: [NetworkManager nmcli](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nmcli.html).

### 창 목록의 앱·최소화 상태 필터

독립 세션 창 목록에서 **창 찾기**를 열면 제목 검색 외에 앱과 최소화 상태로 좁힐 수 있습니다. 앱 목록의 개수는 전체 창 기준이며, 표시 이름이 아니라 공급자가 전달한 정확한 앱 ID로 구분합니다. 이름을 알 수 없는 창은 '모든 앱'에서 확인합니다. 선택한 앱의 창이 모두 닫혀도 0개 선택을 유지하여 다른 앱의 창을 조용히 표시하지 않습니다. 최소화 여부가 실제 불리언으로 보고된 경우에만 상태 필터를 제공하며, '최소화 안 됨'과 '상태 미확인'은 서로 다릅니다. 상태 정보가 사라진 동안에도 선택한 조건을 임의로 바꾸지 않습니다. 제목·화면·작업 공간 조건과 함께 적용하며, 필터 변경 자체는 창 전환·최소화·닫기 요청을 보내지 않습니다. 창 찾기 닫기/Esc는 검색어·앱·상태 조건만 지우고 별도로 선택한 화면·작업 공간 조건은 유지합니다. 검색창에서 한글 조합 중 Enter·방향키는 창 활성화/초점 이동으로 가로채지 않습니다. 좁은 화면과 큰 글자에서는 선택 컨트롤을 세로로 배치합니다. 실제 컴포지터/물리 입력 검증은 별도입니다.

### 페어링된 블루투스 기기 관리

여러 페어링 기기가 있으면 이름·주소 검색으로 찾을 수 있습니다. 대소문자·전각 및 한글 조합형 차이를 정규화하며, 공백으로 나눈 검색어는 모두 일치해야 합니다. 주소는 콜론이 있는 형식 또는 콜론 없는 연속 문자열을 검색할 수 있습니다. 기존 연결 상태 필터와 함께 적용하며 연결된 기기를 먼저 표시합니다. 검색으로 원래 기기 이름이나 주소를 수정하지 않고 연결/해제 직전에 현재 목록과 상태를 다시 검증합니다. 검색어는 목록을 닫거나 Wi-Fi 목록으로 이동할 때 지웁니다.

제어 센터에서 읽을 수 있는 페어링 목록을 바탕으로 연결된 기기 수를 표시하고, 연결된 기기를 먼저 보여 줍니다(각 그룹의 공급자 순서 유지). 기기 목록의 전체/연결됨/연결 안 됨 필터에는 각 개수가 표시되며, 선택한 그룹이 비어도 임의로 조건을 풀지 않습니다. 목록을 닫거나 라디오를 전환/끄면 필터를 초기화합니다. 목록 미확인 또는 오래된 상태에는 연결 개수를 추측하지 않습니다. 독립 데몬의 BlueZ Device1.Icon 관측을 기존 페어링 분류와 공유하여 오디오/키보드/마우스/게임패드/휴대폰/컴퓨터 종류를 선택적으로 표시합니다. 종류가 없거나 모호하면 생략하고 이름으로 추측하지 않습니다. 이름이 같은 기기는 전체 목록을 기준으로 주소를 함께 표시합니다. 기존 연결/해제 요청 경로와 페어링/배터리 정책은 유지합니다. 보이는 현재 행의 주소/이름/연결 상태를 다시 검사하고, 오래된 상태·진행 중인 변경·페어링 중에는 새 연결 동작을 막습니다. 주소/이름/상태 검사와 실제 서비스 요청 사이의 상태 변화까지 원자적으로 차단하지는 않습니다. 기존 Plasma/이전 데몬은 관측 가능한 목록만 사용하며 추가 D-Bus 조회나 검색/연결을 실행하지 않습니다.

### 빠른 소리 출력 선택

제어 센터의 ‘소리 출력’에서 장치를 선택하면 목록을 유지하고 실제 기본 출력이 변경될 때까지 ‘출력 전환 중…’을 표시합니다. 일시적으로 기본 출력이 사라져도 기다리며 5초 안에 확인하지 못하거나 장치가 분리되면 재선택 안내를 표시합니다. 동일 숫자 ID가 재사용되어도 이전 선택을 다른 장치에 전달하지 않습니다. 전환 중 셸의 음량·음소거 조작을 잠시 막고 실제 출력 관측값을 유지합니다. 소리 장치 상세 패널 및 PipeWire 외부 앱의 정책까지 잠그는 기능은 아닙니다. 네이티브 출력 목록이 확인되면 기본 출력이 없는 상태에서도 선택할 수 있으며 PipeWire를 사용할 수 없는 기존 브리지 경로는 유지합니다. 실제 장치 및 Wayland 검증은 별도입니다.

### 앱 권한과 카메라 사용 관측 (데몬 helper)

`marshmallow-daemon --helper`에 세 동사를 추가했습니다. 셸 연결은 남았습니다. 응답은 기존 `{"ok":true,"value":...}` / `{"ok":false,"error":...,"message":...}` 봉투를 사용합니다.

- `app-permissions`: 세션 버스의 xdg-desktop-portal 권한 저장소(`org.freedesktop.impl.portal.PermissionStore`)에서 허용 목록의 표만 `List`·`Lookup`으로 읽어 앱 ID별로 정리합니다. 표는 `devices`(camera·microphone·speakers), `notifications`, `location`, `background`, `screenshot`, `wallpaper`, `screencast`·`remote-desktop`(공유 복원 토큰)입니다. 저장소가 없음(`unavailable`)·설치되었지만 실행 중이 아님(`inactive`, 조회만을 위해 시작하지 않음)·확인 불가(`unknown`)를 구분하고, 표마다 DB 파일 없음(`missing`)·비어 있음(`empty`)·읽기 실패(`unreadable`)·일부만 읽음(`partial`)을 표시합니다. 값은 yes/no/ask와 위치 정확도처럼 뜻이 알려진 경우만 허용·거부·묻기로 해석하고 나머지는 `unknown`입니다. 앱 ID가 빈 항목(포털이 이름을 알 수 없는 호스트 앱)은 `unidentified`로 따로 두고 철회 대상으로 제시하지 않으며, 형식이 맞지 않는 앱 ID는 개수만 셉니다. 화면 공유 복원 토큰은 출력하지 않고 해시 참조(`token-` + 16자)만 보여 줍니다.
- `app-permission-revoke TABLE ID APP_ID --confirm`: `--confirm`이 있을 때만, 허용 목록의 표와 그 표의 알려진 ID(복원 표는 위 해시 참조)와 역도메인 형식 앱 ID에 대해서만 실행합니다. 저장소 버전 2 이상(`DeletePermission`)이 필요하며, 직전 재조회에서 그 앱 항목이 있어야 하고 같은 저장소 소유자에게만 요청합니다. 해당 앱 항목 하나만 지우고 다시 읽어 사라진 것을 확인해야 완료로 응답합니다. 다른 앱 항목·표 전체·포털 설정은 바꾸지 않습니다. 이미 응답을 캐시한 포털은 다음 요청부터 반영할 수 있습니다.
- `device-usage`: 읽기 전용입니다. `/proc/*/fd`에서 `/dev/video*`를 열고 있는 같은 사용자 프로세스만 PID·이름·systemd 단위 이름의 앱 ID와 함께 보고합니다. PipeWire·WirePlumber가 연 경우는 중계(`relay`)로 표시하여 실제 앱을 식별하지 않습니다. 다른 사용자 프로세스·읽을 수 없는 프로세스·`hidepid`로 가려진 /proc가 있으면 `idle`로 단정하지 않고 `unverified`로 응답하며, 내 프로세스만 확인된 경우 `ownIdle`로 구분합니다. 마이크와 화면 공유는 PipeWire 연결이 필요하여 이 명령은 `unverified`(`pipewire-required`)로 응답합니다. [셸의 사용 중 표시](../companion-shell/PrivacyIndicator.qml)는 오디오 입력과 별도 [PipeWire 관측](../companion-shell/standalone/rust/src/media_privacy.rs)을 사용합니다. 단위 이름의 앱 ID는 같은 사용자가 바꿀 수 있는 표시용 정보입니다.

실제 포털 권한 저장소와 카메라 장치에서의 검증은 별도입니다.

### 마이크 입력 신호 테스트

제어 센터 → 소리 장치와 앱 음량 → 마이크 테스트에서 사용자가 시작한 경우에만 현재 기본 하드웨어 마이크의 입력 신호를 최대 10초 동안 읽습니다. PipeWire에서 확인한 object.serial을 대상으로 지정하고 자동 대체·재연결·이동을 요청하지 않는 스트림 속성을 사용합니다. 기본 입력 전환, 마이크 음소거/분리, 패널 닫기에서 중지하며 입력 설정과 음소거 상태를 바꾸지 않습니다. pw-record의 raw PCM을 작은 메모리 블록에서 피크 백분율로 변환하고 폐기합니다. 파일 저장·재생·음성 인식·네트워크 전송 없음. 0% 샘플과 수신 실패는 구분합니다. 숫자는 선형 full-scale 피크이며 감도/시스템 볼륨과 다르고, 0%만으로 물리적 고장을 판정하지 않습니다. 필요한 pw-record 옵션이 없는 환경은 실패 안내하며 다른 마이크로 재시도하지 않습니다. 외부 세션 정책 또는 PipeWire 서버 재시작과 대상 검증 사이까지 원자적으로 보장할 수는 없습니다. 실제 라우팅/장치 및 런타임은 별도 검증합니다.

참고: https://docs.pipewire.org/1.4/page_man_pw-cat_1.html (파일명 `-`는 raw 표준 출력), https://pipewire.pages.freedesktop.org/wireplumber/policies/linking.html

### 멀티 모니터 화면 식별

독립 세션의 제어 센터 → 기기 정보 → 연결된 화면에서 유효한 논리 화면이 2개 이상이면 **화면 식별**을 제공합니다. 논리 위치(x, y)와 이름으로 정렬한 번호를 배치도/상세 목록과 각 물리 출력의 임시 라벨에 동일하게 표시합니다. 사용자가 누를 때만 표시하며 5초 후 또는 식별 끝내기, 설정 닫기, 화면 설정 적용 시작, 화면 연결/위치/논리 크기 변경, 관측된 네이티브 잠금 상태 진입에서 해제합니다. 공급자의 단순 나열 순서가 바뀌어도 번호는 유지됩니다. 다른 화면에서 시작한 식별은 이전 화면의 닫기 요청으로 취소하지 않습니다. 라벨은 입력 영역이 없는 오버레이이며 키보드 포커스와 작업 영역을 점유하지 않습니다. 실제 배율·회전·해상도·출력 설정은 변경하지 않고, 기존 단일 관리 출력의 변경 및 15초 복구 정책을 유지합니다. Plasma 경로는 변경하지 않습니다. 실제 컴포지터의 레이어 배치 및 잠금/입력 동작 검증은 별도입니다.

### 작업 공간 배치 이름

Hyprland/Niri에서 작업 공간 배치를 기억한 뒤 **배치 이름 바꾸기**로 최대 32 UTF-16 코드 단위의 이름(예: 3D 작업, 개발)을 붙일 수 있습니다. 이름은 슬롯 번호 및 창 개수와 함께 표시합니다. 입력을 비우고 적용하면 기본 이름으로 돌아갑니다. 같은 슬롯에 다시 기억할 때는 이름을 유지하지만, 기억을 지우거나 연결/창/작업 공간 변경으로 배치가 무효화되면 이름도 지웁니다. 다른 슬롯이나 교체된 배치에 대한 오래된 이름 편집은 적용하지 않으며 복원 중에는 변경할 수 없습니다. 이름은 현재 연결의 메모리에만 존재하고 창 이동 권한, 배치 복원 내용, 파일 저장을 변경하지 않습니다.

## 자동 화면 회전 (TO-01)

`marshmallow-daemon --auto-rotate`는 시스템 버스의 iio-sensor-proxy(`net.hadess.SensorProxy`)에서 가속도계 방향을 받아 내장 패널(eDP·LVDS·DSI)을 함께 돌립니다. 방향은 `normal`→`normal`, `left-up`→`90`, `bottom-up`→`180`, `right-up`→`270`으로 바꾸고, 책상에 눕힌 `undefined`는 지금 회전을 유지합니다. 회전 명령은 `--outputctl`과 같은 컴포지터별 명령(마시멜로·Wayfire·Labwc는 `wlr-randr`, niri·Hyprland·KWin은 각자의 도구)을 쓰고, 바꾼 뒤 실제 회전을 다시 읽어 확인합니다. 확인되지 않으면 이전 회전을 다시 요청합니다.

- 켜진 출력이 내장 패널 하나일 때만 돌립니다. 외부 모니터가 켜져 있으면 `skipped`/`several-outputs`를 내고 아무것도 바꾸지 않습니다.
- 생성된 관리 세션에서만 돌리고, 수동 화면 변경이 출력 잠금을 쥐고 있으면(15초 확인 중) 2초 간격으로 최대 10번 다시 시도합니다.
- 잠긴 상태로 시작합니다. 셸이 표준 입력에 `unlock` 줄을 쓰면 가속도계를 요청(`ClaimAccelerometer`)하고 방향을 따르며, `lock` 줄을 쓰면 요청을 풀고(`ReleaseAccelerometer`) 지금 회전을 그대로 둡니다. 잠긴 동안에는 센서를 켜지 않고 `HasAccelerometer`만 읽습니다. 표준 입력이 닫히면 끝납니다.
- 가속도계가 없거나 iio-sensor-proxy가 없으면 `unavailable`을 냅니다. 분리형 기기처럼 나중에 생기거나 센서 서비스가 다시 시작되면 다시 확인합니다.
- 출력 기록은 `{"version":1,"kind":"auto-rotate","state":"locked|watching|unavailable|rotated|skipped|failed",...}` 한 줄씩입니다.

셸은 독립 관리 세션에서 이 도우미를 하나 띄워 두고(`standalone/AutoRotateState.qml`), 가속도계가 있다고 보고될 때만 제어 센터 "지금"에 **자동 회전** 타일을 보여 줍니다. 타일을 끄면 설정 `rotationLock`이 켜지고 도우미에 `lock`을 보내 지금 방향을 고정합니다. 이 설정은 기기 설정이라 외형 프로필로 내보내지 않습니다. 설정을 아직 읽지 못했거나 읽을 수 없으면 잠긴 것으로 봅니다. 도우미가 예기치 않게 끝나면 5초 뒤 다시 띄우고, 세 번 실패하면 그 셸 실행 동안은 멈춥니다.

실제 가속도계가 달린 태블릿·2-in-1에서의 동작은 아직 확인하지 않았습니다. 단위 테스트는 방향 변환, 내장 패널 판정, 외부 모니터·비관리 세션·출력 잠금 경합, 확인 실패 시 되돌리기를 검사합니다.

## 날짜·시간·언어·지역 helper

Rust 데몬의 `--helper`에 날짜·시간과 시스템 언어·지역 형식을 따로 조회하고 바꾸는 동사를 추가했습니다([locale_time.rs](../companion-shell/standalone/rust/src/locale_time.rs)). 응답은 다른 helper와 같은 `{"ok":true,"value":{...}}` / `{"ok":false,"error":코드,"message":...}` 봉투입니다. 제어 센터의 [날짜와 시간 카드](../companion-shell/SystemTimeCard.qml)는 [데몬의 `time-settings`](../companion-shell/standalone/rust/src/shell_helpers.rs)로 시간대·자동 동기화를 바꾸며 polkit 대화형 인증을 요청합니다. 세션 언어·시간 형식은 보기 전용이고 아래 언어·지역 변경 명령은 아직 셸에 연결하지 않았습니다. 시간 변경 요청이 겹치지 않도록 기존 `bridge.py` 경로와 같은 `$XDG_RUNTIME_DIR/marshmallow-time-settings.lock`을 씁니다.

| 동사 | 하는 일 | 값 |
| --- | --- | --- |
| `time-status` | timedate1의 Timezone·NTP·NTPSynchronized·CanNTP·LocalRTC·TimeUSec 읽기 | `timezone`(미설정은 null), `ntp`, `ntpSynchronized`, `canNtp`, `localRtc`, `timeUsec`, `sync`(`synchronized`·`waiting`·`manual`·`unavailable`) |
| `timezones` | 기존 `time-settings`와 같이 timedate1 `ListTimezones` 목록 | `zones`(정렬·중복 제거, 1024개 상한), `current` |
| `set-timezone ZONE --confirm` | 목록에 있는 시간대만 `SetTimezone(ZONE, interactive=true)`로 요청 | 다시 읽어 확인한 `time-status` 값 |
| `set-ntp on\|off --confirm` | CanNTP일 때만 `SetNTP(..., interactive=true)` | 위와 같음 |
| `locale-status` | locale1의 `Locale` 속성만 읽고 이 helper를 실행한 세션의 `LANG`·`LANGUAGE`·`LC_*`·`LC_ALL`과 비교, `locale -a` 목록 | `system`, `session`, `sessionLcAll`, 각각의 실제 메시지 언어·날짜 형식(`systemEffective`, `sessionEffective`), `differences`, `state`(`same`·`relogin`·`session-override`·`unknown`), `needsRelogin`, `userLocaleFile`, `available` |
| `set-system-locale LANG=.. [LC_TIME=..] --confirm` | `locale -a`에 있는 값만 `SetLocale(..., interactive=true)`로 요청 | `system`, `changed`, `kept`, `cleared`, `state`, `needsRelogin`(시스템 값을 바꿨으면 true) |

- 바꾸는 동사는 마지막 인자 `--confirm`이 없으면 `confirm-required`로 거절하고 아무것도 호출하지 않습니다. 시간대 이름·로캘 이름은 순수 함수로 검증하며(`locale_time_tests.rs`), 시간대는 서비스가 제공한 목록에 있어야 합니다.
- 권한은 polkit이 결정합니다. 메시지에 대화형 인증 허용 플래그를 붙이고 마지막 인자를 true로 보내 독립 세션의 polkit 에이전트가 묻게 합니다. /etc를 직접 쓰거나 다른 도구로 재시도하지 않습니다. 인증 취소·거절은 `time-denied`/`locale-denied`, 서비스 오류는 `*-write`, 120초 안에 답이 없거나 다시 읽은 값이 요청과 다르면 `*-unconfirmed`이며, 관측한 값이 있으면 `value`에 붙입니다. 성공은 설정을 다시 읽어 요청 값이 보일 때만입니다.
- locale1의 `SetLocale`은 넘기지 않은 변수를 지우므로, 요청에 없는 기존 `LC_*`는 그대로 다시 보내고(`kept`) `LANG`이 다른 언어로 바뀌면 이전 언어의 우선순위 목록인 `LANGUAGE`만 지웁니다(`cleared`).
- 재로그인 판단: 실행 중인 세션은 로그인 때의 환경을 유지하므로 시스템 값을 바꾼 뒤에는 `needsRelogin: true`입니다. 조회할 때는 `LANGUAGE`와 각 범주를 프로그램이 해석하는 값(LC_ALL → 범주 → LANG)으로 비교하며, 세션에 `LC_ALL`이 있거나 `~/.config/locale.conf`가 있으면 새 로그인만으로 바뀌지 않을 수 있어 `session-override`로 구분합니다(파일 내용은 읽지 않습니다).
- 키보드 배치(X11Layout·VConsoleKeymap 등)와 입력기는 이 helper가 읽지도 바꾸지도 않습니다. 같은 locale1 객체라도 `Locale` 속성만 `Get`합니다.

검증 범위: 파싱·비교·인자 검사는 단위 테스트로, timedate1·locale1 쓰기는 private dbus-daemon의 모의 서비스(`private_bus_` 테스트, `--ignored`)로 확인합니다. 실제 systemd-timedated/localed와 polkit 에이전트의 인증 대화, 배포판별 `locale -a` 표기, 재로그인 후 실제 세션 환경은 실기기에서 확인해야 합니다.

## 전원·온도 센서 읽기

같은 작업을 설정만 바꿔 비교할 수 있도록 Rust 데몬에 읽기 전용 helper 두 개를 두었다(`power_thermal.rs`). 전원 프로필·센서·한도는 바꾸지 않으며 프로필 변경은 셸의 `PowerPolicy.js` 몫으로 남는다. 프레임 시간은 컴포지터 몫이라 여기서 재지 않는다.

- `marshmallow-daemon --helper power-sensors`: `{"ok":true,"value":{...}}` 한 줄. `upower`는 시스템 배터리(Type 2, PowerSupply)마다 상태와 EnergyRate(W)·Energy/EnergyFull(Wh)·TimeToEmpty/TimeToFull(초)를 담고, 마우스·헤드셋 배터리는 뺀다. UPower가 없으면 `state:"absent"`, 시스템 버스를 읽지 못하면 `"unreadable"`이며 UPower를 일부러 시작하지 않는다. `powerSupplies`는 `/sys/class/power_supply`의 기기 자체 배터리(scope=Device 제외)별 `power_now`, 없거나 응답하지 않으면 `current_now × voltage_now`(방향 부호는 크기만 사용)와 상태, `lineOnline`은 배터리가 아닌 전원 중 하나라도 online=1인지(없으면 null), `thermalZones`는 `thermal_zone*/temp`·`type`, `hwmon`은 `hwmon*/temp*_input`·`name`·`label`, `rapl`은 `/sys/class/powercap/intel-rapl*:*`의 `energy_uj`(누적, J)와 `max_energy_range_uj`이다.
- 값마다 `{"state":"ok","value","unit","source"}` 또는 `{"state":"zero","value":0,...}`(실제로 읽은 0), `{"state":"absent"}`(파일·속성 없음), `{"state":"unreadable","reason":"permission"|"io"|"format"|"range"}`(권한 없음, ENODATA 같은 읽기 오류, 숫자가 아님, 영하 40도 미만·150도 초과·1000 W 초과 같은 믿기 어려운 값), `{"state":"unknown","reason":...}`(UPower의 예상 시간 0은 "추정 없음"이므로 `no-estimate`)를 쓴다. `source`는 `sysfs:thermal/thermal_zone0/temp`, `upower:BAT0/EnergyRate`처럼 읽은 곳이다. 센서 종류 자체가 없으면 빈 목록이다. 커널 5.10 이후 RAPL `energy_uj`는 대개 root 전용이라 일반 사용자에게는 `unreadable`/`permission`으로 보인다.
- `marshmallow-daemon --helper power-sample [--seconds N]`: 기본 5초, N은 1~60(그 밖은 `power-sample-seconds` 거절). 시작 시점과 그 뒤 1초마다 sysfs를 읽어(N+1개 표본, `samples`) 방전 중인 배터리 전력 합의 평균(`batteryDischarge`, 방전 표본 수 `dischargingSamples`; 배터리는 있으나 방전하지 않으면 `unknown`/`not-discharging`), RAPL 영역별 평균 전력(연속 표본 차분, 카운터가 한 번 돌아간 경우 `max_energy_range_uj`로 보정), 모든 온도 센서의 최고값과 그 출처(`maxTemperature`), 실제 경과 시간(`elapsedSeconds`)을 돌려준다. 측정 중 절전으로 부팅 시계와 단조 시계가 1초 넘게 벌어지면 결과를 버리고 `power-sample-interrupted`로 거절한다. 표본은 UPower가 아니라 sysfs만 읽는다(UPower 값은 갱신 주기가 길다).
- 검증: `power_thermal_tests.rs`가 임시 폴더의 가짜 sysfs 트리로 경로·단위 변환·상태 분류, 주변기기 배터리 제외, 자연 순서 정렬, RAPL 한 번 돌아감, 방전·충전이 섞인 표본 평균, 절전 감지, 인자 범위를 검사한다. sysfs 루트는 테스트에서만 바꾸며 명령 인자로는 열려 있지 않다. 실제 노트북의 UPower·배터리 드라이버·hwmon·RAPL 값과 권한, 셸 연결(측정 화면)은 남아 있다.

## 선택 폴더 파일 검색과 결과 재확인

데몬의 `--helper folders`에 선택한 폴더만 검색하는 `search-in`과 표시한 결과를 다시 확인하는 `recheck`를 추가했습니다. 셸 검색 화면 연결은 남아 있습니다.

- `folders search-in 검색어 --in 폴더 [--in 폴더 ...]`: 1~20개 폴더만 검색합니다. 각 폴더는 링크를 해석한 실제 경로가 홈 폴더 안이고 읽을 수 있어야 하며, 아니면 `search-scope` 오류와 해당 폴더(`value.folder`)로 거절합니다. 같은 실제 폴더는 한 번만 검색하고 `scopes[].requested`에 요청한 경로를 함께 적습니다. 검색 안에서는 기존처럼 링크를 따라가지 않고 숨김 항목과 다른 파일 시스템으로 들어가지 않습니다.
- 검색 결과(`search`, `search-all`, `search-all-open`, `search-in`)에는 기존 필드에 더해 `scopes`(폴더별 `searched`/`partial`/`notSearched`/`failed`), `skippedFolders`(`permission`, `unreadable`, `hidden`, `depth`, `otherFileSystem`, `notScanned` 개수), `truncated`와 `truncatedBy`(`results` 40개 초과, `entries` 4096개 확인 한도, `time` 3초 한도)가 있습니다. 각 행에는 `check`와 파일의 `size`, `modified`(초)가 붙습니다.
- `folders recheck 폴더 경로 check [경로 check ...]`: 한 검색 폴더 아래 결과 최대 40개를 링크를 따라가지 않고 다시 확인해 `present`(그대로), `changed`(크기·수정 시각·종류가 바뀌었거나 같은 이름에 다른 파일), `moved`(같은 폴더 안 다른 이름에 바뀌지 않은 같은 파일, `movedTo`), `missing`(없음 또는 상위 폴더가 사라짐), `unknown`(확인 못 함)을 돌려줍니다. 이름을 바꾸면서 내용도 바꾼 파일, 다른 폴더나 숨김 이름으로 옮긴 파일은 `missing`입니다. inode 재사용은 생성 시각을 지원하는 파일 시스템에서만 구분합니다.
- 미리보기와 열기는 기존 `preview-result`/`open-result`가 파일 상태를 다시 검사하며, `recheck`는 그 전에 목록을 갱신하는 용도입니다. 모두 읽기 전용입니다.
