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
