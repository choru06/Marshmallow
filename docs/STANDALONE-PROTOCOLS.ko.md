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

디스플레이 변경 실험 도구(outputctl)는 잠금 획득 뒤 출력 상태가 처음 조회한 값과 같은지 다시 검사합니다. 잠금 파일은 심볼릭 링크나 다른 사용자 소유 파일을 거부합니다. KEEP 확인은 새 입력만 받으며 15초 절대 시간 제한과 정확한 줄 형식을 사용합니다. 확인 이후에도 출력 상태와 KWin ID를 재검증하고, 실패하면 기존 복구를 시도합니다. 단일 출력·관리 세션·TTY 제한은 유지합니다. 강제 종료(SIGKILL) 또는 동일 커넥터에 다른 물리 출력이 연결되는 경우의 복구는 보장하지 않습니다.

표준 wl_output v4 전용 이벤트 피드(--displays)를 별도로 추가했습니다. Wayfire 및 ext-toplevel 등에서도 창 관리 권한과 무관하게 연결된 디스플레이 정보를 읽을 수 있습니다. 창 스냅샷의 ext-toplevel 계약은 그대로 유지합니다. 표준 피드에서 출력 토폴로지를 받고, 현재 모드가 일치할 때만 Hyprland/Niri의 세부 배율 데이터를 우선합니다. 창 프로토콜 연결 실패는 디스플레이 피드에 영향을 주지 않으며, 데몬 종료 시에는 모든 캐시가 사라집니다. 이벤트 대기 방식으로 동작하고 연결 실패에만 백오프 재접속합니다.

wl_output v4가 한 번도 확인되지 않았거나 구형 출력 프로토콜이 혼재하는 경우에는 독립 피드의 토폴로지를 신뢰하지 않습니다. 이때 기존 컴포지터별 데이터를 유지합니다. 독립 피드는 최신 정수 버퍼 배율을 우선하며 모드가 일치하는 네이티브 분수 UI 배율만 결합합니다.
