# 마시멜로 전용 Wayland 컴포지터

마시멜로는 지금까지 Hyprland·Niri·Wayfire·Labwc·KWin 위에서 컴포지터별 어댑터로 동작했습니다([독립 세션](STANDALONE.ko.md), [프로토콜](STANDALONE-PROTOCOLS.ko.md), [컴포지터 평가](COMPOSITOR-EVALUATION.ko.md)). 터치·태블릿 중심의 떠 있는 창 데스크톱, 독·상단 막대·시트·말랑한 움직임을 끝까지 제어하기 위해 **차기 주력 컴포지터로 사용할 전용 Wayland 컴포지터 `marshmallow-compositor`**를 자체 개발하고 있습니다. Rust와 [Smithay](https://github.com/Smithay/smithay) 0.7을 쓰고, 검증된 부분은 기존 컴포지터에서 이식합니다.

지금은 **0단계**입니다. 현재 Wayland 세션 안의 창(winit)이나 창 없는 headless 모드로 실행하며, 마시멜로 셸(`MARSHMALLOW_COMPOSITOR=ext-toplevel`)과 일반 앱을 띄울 수 있습니다. 실제 TTY·DRM·좌석(seat)은 1단계에서 다룹니다. 아직 `touch_session.py`·`manage.py` 설치 번들에는 포함되지 않습니다.

> **참고**: [컴포지터 평가](COMPOSITOR-EVALUATION.ko.md)의 외부 컴포지터 5종(Hyprland·Niri·Wayfire·Labwc·KWin)은 과도기 독립 세션을 위한 호환 어댑터이며, 1~6단계가 완성됨에 따라 `marshmallow-compositor`를 기본 전용 컴포지터로 전환하는 것이 제품 목표입니다.

## 라이선스와 이식 규칙

- **`compositor/`만 GPL-3.0-or-later입니다.** 셸(`companion-shell/`), Rust 데몬, `apps/`와 나머지 저장소는 MIT 그대로입니다. 저장소 최상위 [LICENSE](../LICENSE)는 MIT이며, 컴포지터의 전문은 [compositor/LICENSE](../compositor/LICENSE)에 있습니다. 모든 컴포지터 소스 파일의 첫 줄은 `SPDX-License-Identifier: GPL-3.0-or-later`입니다.
- **경계:** `compositor/`의 코드는 MIT 부분으로 복사하거나 링크하지 않습니다. 컴포지터는 MIT 코드에 의존할 수 있지만 반대는 안 됩니다. 셸·데몬과 컴포지터는 별도 프로세스이며 Wayland 프로토콜과 소켓으로만 대화합니다. 데몬에 컴포지터 인식이 필요하면 데몬 크레이트 안에 MIT로 새로 씁니다.
- **가져올 수 있는 코드:** MIT/BSD 계열(Smithay와 예제 anvil·smallvil, Wayfire, sway, wlroots, Hyprland — BSD-3-Clause 고지 유지)과 GPL-3.0 호환 코드(niri GPL-3.0-or-later, cosmic-comp GPL-3.0, KWin 중 GPL-2.0-or-later 파일). 파일마다 SPDX 머리말을 먼저 확인합니다.
- **가져올 수 없는 코드:** GPL-2.0-only(labwc 등)와 라이선스가 불분명하거나 호환되지 않는 코드.
- **클린룸 규칙:** 가져올 수 없는 코드의 동작이 필요하면 (1) 구현하는 동안 그 소스를 열거나 읽지 않습니다. 이미 읽은 적이 있으면 보고하고 그 기억으로 해당 기능을 쓰지 않습니다. (2) 프로토콜 XML·명세, 공식 문서, man 페이지, 프로그램을 실행해 관찰한 동작만 근거로 씁니다. (3) 동작 설명이 필요하면 `docs/`에 "무엇을 하는지"만 담은 평문 명세를 쓰고(코드 구조는 쓰지 않음) 그 명세로 구현합니다. (4) [PROVENANCE.md](../compositor/PROVENANCE.md)에 "clean-room"과 근거 문서를 기록합니다.
- 가져온 조각은 모두 [compositor/PROVENANCE.md](../compositor/PROVENANCE.md)에 저장소·커밋·파일·라이선스·변경 내용과 함께 적고, 원래 저작권 고지를 보존합니다. 0단계는 Smithay v0.7.0의 anvil·smallvil(MIT)만 사용했습니다.

## 구조

```
compositor/
  Cargo.toml, Cargo.lock      패키지·실행 파일 marshmallow-compositor, rust-version 1.80.1
  LICENSE, PROVENANCE.md      GPL-3.0 전문, 출처 기록
  compositor.example.toml     설정 예시 (단위 테스트가 파싱을 확인)
  src/main.rs                 인자 → 설정 → 백엔드 → State → 타이머·자동 시작 → 이벤트 루프
  src/cli.rs                  명령줄 옵션 (순수, 테스트)
  src/config.rs               TOML 설정·키 조합 해석·바인딩 검색 (순수, 테스트)
  src/wm/stack.rs             쌓임 순서·최소화 (순수, 테스트)
  src/wm/focus.rs             키보드 포커스 정책 (순수, 테스트)
  src/wm/geometry.rs          배치·계단식·도달 가능 영역·크기 조절 계산 (순수, 테스트)
  src/state.rs                Smithay 프로토콜 상태, 소켓, 클라이언트 신뢰 판정
  src/shell.rs                wm 규칙을 Space·xdg 상태·포커스·외부 창 목록에 적용
  src/handlers/               compositor·xdg·layer·lock 및 나머지 프로토콜 핸들러
  src/grabs.rs                이동·크기 조절 포인터 grab
  src/input.rs                키 바인딩·포인터·스크롤·터치 라우팅
  src/render.rs               렌더러 제네릭 장면 구성, 프레임 콜백, PNG 캡처
  src/backend/mod.rs          Backend 열거형, render_frame, take_screenshot
  src/backend/winit.rs        중첩 창, GLES, dmabuf
  src/backend/headless.rs     창 없음, pixman CPU 렌더링, 16 ms 프레임 타이머
  src/spawn.rs                자식 프로세스 실행 (WAYLAND_DISPLAY 지정)
  tests/headless.rs           실제 Wayland 클라이언트로 하는 블랙박스 프로토콜 시험
```

**백엔드 경계.** 나머지 코드는 `Backend`의 `seat_name`·`schedule_redraw`·`update_cursor`와 `State::render_frame`·`take_screenshot`만 씁니다. 장면 구성(`render::scene_elements`)과 캡처는 `Renderer + ImportAll (+ Offscreen + ExportMem)`에 대해 제네릭이라 GLES와 pixman이 같은 코드를 씁니다. 1단계의 `Backend::Udev`는 출력마다 DRM 컴포지터·손상 추적기를 갖고 vblank마다 `render_frame`을 출력별로 부르는 형태로 추가합니다.

**창 관리.** 쌓임 순서의 기준은 `wm::Stack`이고 Smithay `Space`는 매번 이 순서로 다시 맞춥니다. 렌더·적중 시험 순서는 같습니다: 커서 → (잠금 중이면 잠금 화면만) → overlay 레이어 → 맨 위 창이 전체화면이면 그 창 → top 레이어 → 창들 → bottom → background.

- 새 창: 첫 버퍼 커밋 때 사용 가능 영역(레이어 exclusive zone을 뺀 영역) 가운데에 놓고, 같은 자리에 창이 있으면 32 px씩 계단식으로 내립니다. 영역보다 크면 영역 왼쪽 위에 둡니다.
- 클릭·탭하면 올리고 포커스. Super+왼쪽 끌기는 이동, Super+오른쪽 끌기는 가까운 모서리로 크기 조절. 클라이언트의 move/resize 요청도 처리합니다(포인터만, 터치 grab은 2단계).
- 최대화는 사용 가능 영역을 채우고, bar·dock의 exclusive zone이 바뀌면 다시 맞춥니다. 전체화면은 출력 전체이며 top 레이어 위에 그립니다. 최소화하면 Space에서 빼고 스택에 남깁니다. 활성화 요청(xdg-activation)이나 `restore-minimized`로 되돌립니다.
- 키보드 포커스 우선순위: 잠금 중에는 잠금 화면만 → top·overlay의 `exclusive` 레이어(위쪽 층·최근 것 우선) → 사용자가 누른 `on_demand` 레이어 → 맨 위 창. bottom·background의 exclusive는 포커스를 빼앗지 않습니다.
- 잠금: `ext-session-lock`을 받으면 다음 프레임부터 잠금 화면(없으면 검은 화면)만 그린 뒤 `locked`를 보냅니다. 잠금 클라이언트가 죽어도 잠금은 유지됩니다. 잠금 중 키 바인딩은 `quit`만 동작합니다.
- 샌드박스(security-context) 클라이언트는 layer-shell·session-lock·데이터 제어·입력기·가상 키보드·외부 창 목록 전역을 볼 수 없습니다.

## 실제로 광고하는 프로토콜

중첩 컴포지터 안에서 `wayland-info`를 클라이언트로 실행해 확인한 36개 전역(버전)입니다. headless 모드에는 `zwp_linux_dmabuf_v1`만 빠집니다(35개).

| 범주 | 전역 |
| --- | --- |
| 기본 | `wl_compositor` 5, `wl_subcompositor` 1, `wl_shm` 2, `wl_output` 4, `zxdg_output_manager_v1` 3, `wl_seat` 9(키보드·포인터·터치), `zwp_linux_dmabuf_v1` 5(winit만, 기본 피드백 포함) |
| 셸 | `xdg_wm_base` 6(팝업 grab 포함), `zxdg_decoration_manager_v1` 1(항상 클라이언트 장식), `zwlr_layer_shell_v1` 4, `xdg_activation_v1` 1, `zxdg_exporter_v2`/`zxdg_importer_v2` 1, `xdg_toplevel_icon_manager_v1` 1, `xdg_toplevel_tag_manager_v1` 1, `xdg_system_bell_v1` 1 |
| 클립보드 | `wl_data_device_manager` 3, `zwp_primary_selection_device_manager_v1` 1, `zwlr_data_control_manager_v1` 2, `ext_data_control_manager_v1` 1 |
| 표시 | `wp_viewporter` 1, `wp_fractional_scale_manager_v1` 1, `wp_presentation` 2, `wp_single_pixel_buffer_manager_v1` 1, `wp_alpha_modifier_v1` 1, `wp_content_type_manager_v1` 1, `wp_cursor_shape_manager_v1` 2 |
| 입력기 | `zwp_text_input_manager_v3` 1, `zwp_input_method_manager_v2` 1, `zwp_virtual_keyboard_manager_v1` 1, `zwp_keyboard_shortcuts_inhibit_manager_v1` 1 |
| 세션 | `ext_session_lock_manager_v1` 1, `ext_idle_notifier_v1` 2, `zwp_idle_inhibit_manager_v1` 1, `ext_foreign_toplevel_list_v1` 1, `wp_security_context_manager_v1` 1 |

**광고하지 않는 것:** `relative-pointer`, `pointer-gestures`, `pointer-constraints`(winit은 상대 이동·제스처를 주지 않아 의미 없음 → 1단계 libinput과 함께), `tablet-v2`(2단계), `fifo`·`commit-timing`(장벽 신호 처리 전에는 클라이언트를 멈출 수 있음), `linux-drm-syncobj`(DRM 필요), `wlr-screencopy`·`ext-image-copy-capture`(4단계), `wlr-foreign-toplevel-management`, `ext-background-effect`(5단계), XWayland(3단계).

## 빌드와 실행

```sh
~/.cargo/bin/cargo build --locked --manifest-path compositor/Cargo.toml \
    --target-dir ~/.cache/mm-compositor-target -j4
~/.cargo/bin/cargo test --locked --manifest-path compositor/Cargo.toml \
    --target-dir ~/.cache/mm-compositor-target -j4
```

필요한 시스템 라이브러리(우분투 이름): `pkg-config libwayland-dev libxkbcommon-dev libpixman-1-dev libegl-dev xkb-data`. EGL·GL 드라이버는 winit 실행 시에만 필요합니다. `Cargo.lock`은 rust-version 1.80.1에 맞춰 해석했습니다. 다시 만들 때는 `CARGO_RESOLVER_INCOMPATIBLE_RUST_VERSIONS=fallback cargo generate-lockfile`을 씁니다.

```sh
B=~/.cache/mm-compositor-target/debug/marshmallow-compositor
$B --spawn kitty                                  # 현재 세션 안의 창
$B --backend headless --exit-after 5 \
   --screenshot /tmp/shot.png --screenshot-after 3 # 창 없이 PNG만
```

옵션: `--backend winit|headless`, `--config PATH`, `--socket NAME`, `--size WxH`, `--spawn CMD`(반복, `sh -c`), `--no-autostart`, `--exit-after 초`, `--screenshot PATH`, `--screenshot-after 초`(기본 3). 로그는 표준 오류로 나가며 기본 필터는 `warn,marshmallow_compositor=info`, `RUST_LOG`로 바꿉니다. 자식 프로세스는 이 컴포지터의 `WAYLAND_DISPLAY`를 받고 `DISPLAY`는 지워집니다.

설정은 `$XDG_CONFIG_HOME/marshmallow/compositor.toml`입니다([예시](../compositor/compositor.example.toml)). 기본 바인딩은 Super+Q 닫기, Super+Shift+E 종료, Super+Return kitty, Super+M 최소화, Super+Shift+M 복원, Super+Up 최대화 전환, Super+F 전체화면 전환, Alt+Tab 다음 창, Alt+Shift+Tab 이전 창 전환, Super+D 바탕 화면 보기/복원, Super+Left/Right 좌우 화면 분할, Super+Down 일반 창 복원입니다. 창 전환은 0단계에서 별도 미리보기 없이 즉시 보이는 창의 쌓임 순서를 순환합니다. 최소화된 창은 복원하지 않으며 잠금·단축키 억제·레이어 포커스 중에는 창을 변경하지 않습니다. `cycle-windows`와 `cycle-windows-reverse` 동작을 사용자 키 조합에 지정할 수 있습니다. Super+D는 현재 보이는 창을 한꺼번에 숨기고 다시 누르면 그때 숨긴 창만 기존 쌓임 순서로 복원합니다. 원래 최소화된 창, 닫힌 창, 따로 복원하거나 다시 최소화한 창은 일괄 복원하지 않으며 새로 연 창은 유지합니다. 잠금·단축키 억제·포인터/키보드 grab(이동·크기 조절·팝업 메뉴) 중에는 동작하지 않습니다. `toggle-desktop` 동작으로 키를 변경할 수 있습니다. 좌우 스냅은 독·상단바 영역을 뺀 공간을 정확히 반으로 나누며 홀수 폭은 오른쪽에 1px 더 배정합니다. 같은 방향을 다시 누르거나 Super+Down으로 이전 일반 창 크기·위치를 복원하고, 반대 방향은 기존 복원 위치를 유지한 채 이동합니다. 최대화와 전체화면 진입 시 스냅을 해제하며 전체화면 중에는 스냅하지 않습니다. 스냅 창은 드래그하면 일반 창으로 돌아오고 크기 조절은 복원 후 가능합니다. 앱의 최소/최대 크기가 반쪽과 맞지 않으면 스냅하지 않으며 출력 변경 시 맞지 않게 된 창은 일반 창으로 복원합니다. `snap-left`, `snap-right`, `restore-floating`으로 사용자 키를 지정할 수 있습니다.

**상하 절반 스냅:** Super+Alt+Up/Down은 화면 방향과 무관하게 사용 가능 영역의 위·아래 절반에 창을 배치합니다. `snap-top`, `snap-bottom`으로 단축키를 변경할 수 있습니다. 기존 Super+Up 최대화와 Super+Down 일반 창 복원은 유지합니다. 좌우·모서리 배치와 같은 크기 제한·원래 일반 창 복원 정책을 따릅니다. 중첩 실행에서는 호스트가 단축키를 먼저 처리할 수 있습니다.

**모서리 및 드래그 스냅:** Super+Shift+Left/Right는 위쪽 두 모서리, Super+Ctrl+Left/Right는 아래쪽 두 모서리에 배치합니다. `snap-top-left`, `snap-top-right`, `snap-bottom-left`, `snap-bottom-right`로 키를 변경할 수 있습니다. 기존 Super+왼쪽 드래그 또는 앱의 제목 표시줄 이동 요청으로 창을 출력 좌우 끝에 놓으면 반쪽, 네 모서리에 놓으면 4분할합니다. 출력의 끝 24 논리 px 및 모서리 64 논리 px(작은 출력은 축소)를 사용하고 24px 이상 이동한 뒤 마지막 버튼을 놓을 때만 적용합니다. 세로형 출력(높이 > 너비)의 위·아래 중앙은 가로 폭 전체를 쓰는 위·아래 절반으로 배치합니다. 가로형·정사각형 출력에서는 기존 자유 이동을 유지하며 드래그 중 실제 배치 가능 영역을 중립적인 흑백 이중 외곽선과 반투명 내부로 미리 표시합니다. 같은 후보 계산을 드롭에 재사용하고, 잠금·취소·초점 상실·창 숨김·해제 시 즉시 제거합니다. 미리보기는 셸의 상단/오버레이 레이어와 전체화면 창 아래, 일반 창 위에 표시되며 입력을 받지 않습니다. GLES·pixman 공통 렌더 경로를 사용하고 텍스처 할당이나 페이드 애니메이션을 추가하지 않습니다. 자유 이동만 원하면 TOML 최상위에 `drag_snap = false`를 설정할 수 있습니다(키보드 스냅 유지). 배치 크기는 exclusive zone을 뺀 영역을 기준으로 하고 홀수 높이는 아래쪽에 1px 더 배정합니다. 제한에 맞지 않거나 창이 닫히거나 숨겨지면 스냅하지 않습니다. 드래그 전 일반 창의 크기·위치를 복원 기억에 사용하며, 스냅 창의 버퍼가 아직 이전 크기여도 복원 크기를 잃지 않습니다.

**작업 공간:** Super+1~9는 번호별 작업 공간으로 전환하고 Super+Shift+1~9는 선택된 창만 이동합니다(현재 작업 공간 유지). 번호를 처음 선택하면 빈 작업 공간으로 사용할 수 있고 새 창은 현재 작업 공간에 열립니다. Alt+Tab, 최소화 복원, Super+D는 작업 공간별로 독립 동작합니다. 잠금·단축키 억제·활성 포인터/키보드 grab 중에는 전환/이동하지 않습니다. 기존 활성화 토큰 정책을 통과한 창 활성화는 필요할 때 해당 작업 공간으로 이동합니다. 설정 액션은 `workspace-1`~`workspace-9`, `move-to-workspace-1`~`move-to-workspace-9`입니다. 0단계는 단일 출력, 세션 내 9개 번호형 작업 공간만 지원하며 표준 `ext-workspace-v1` 프로토콜로 9개 번호와 현재 활성 작업 공간을 이벤트로 제공합니다. 셸의 상단바 왼쪽 칩에 현재 번호를 표시하고 눌러 기존 창 찾기에서 전환할 수 있습니다. 활성화는 manager.commit에서 기존 잠금·grab·단축키 억제 정책을 적용하며 요청 접수와 실제 활성 상태를 구분합니다. 창별 소속은 별도 `marshmallow_window_workspace_manager_v1` 확장이 foreign-toplevel 고유 식별자로 연결합니다. 완전한 소속 스냅샷에 한해 창 찾기 필터가 활성화됩니다. 창 이동은 신뢰하는 로컬 Wayland 세션에서만 `workspace_window_control = true`를 명시적으로 설정하면 활성화되며, 연결된 모든 클라이언트가 요청할 수 있으므로 기본값은 false입니다. 소스 작업 공간을 다시 검증하고 최소화 상태를 보존하며 요청 후 관찰된 상태만 반영합니다. 동적 생성·삭제·세션 복원은 후속 단계입니다. 중첩 실행에서는 호스트 컴포지터가 Super 또는 Alt+Tab 조합을 먼저 가져갈 수 있습니다. 설정이 잘못되면 경고를 남기고 기본값으로 시작합니다.

### 중첩 컴포지터에서 마시멜로 셸 띄우기

데몬은 이미 표준 `ext-foreign-toplevel-list`를 읽는 `ext-toplevel` 모드(창 목록 읽기 전용)를 지원하므로 데몬 수정은 필요하지 않았습니다. 실제 사용자 설정을 건드리지 않도록 임시 디렉터리를 씁니다. 소켓 경로가 108바이트를 넘지 않게 `XDG_RUNTIME_DIR`은 짧은 경로로, 호스트 소켓은 절대 경로로 줍니다.

```sh
I=~/.local/share/marshmallow-standalone/0.1.0/companion-shell
RT=$(mktemp -d /tmp/mmrt.XXXX); T=$(mktemp -d)
env -u DISPLAY XDG_CURRENT_DESKTOP=marshmallow XDG_RUNTIME_DIR=$RT \
    WAYLAND_DISPLAY=$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY \
    XDG_CONFIG_HOME=$T/cfg XDG_STATE_HOME=$T/state XDG_CACHE_HOME=$T/cache XDG_DATA_HOME=$T/data \
    MARSHMALLOW_STANDALONE=1 MARSHMALLOW_DAEMON=$I/bin/marshmallow-daemon MARSHMALLOW_COMPOSITOR=ext-toplevel \
    dbus-run-session -- $B --exit-after 30 --screenshot $T/shell.png --screenshot-after 18 \
    --spawn "$I/standalone/start.sh --run > $T/shell.log 2>&1" \
    --spawn "sleep 8; kitty -o remember_window_size=no"
```

## 검증 기록 (0단계)

**실행한 것**

- 빌드: `cargo build --locked` 경고 0. 단위 테스트 68개(cli·config·spawn·wm), headless 프로토콜 시험 5개 통과.
- headless 프로토콜 시험(`tests/headless.rs`, 사설 `XDG_RUNTIME_DIR`의 실제 바이너리 + wayland-client): xdg toplevel의 configure·키보드 포커스·activated 상태·`ext-foreign-toplevel-list` 제목, exclusive zone 40 px 막대가 있을 때 최대화 configure가 1280×760인지, 세션 잠금 시 `locked`·잠금 화면 포커스·해제 후 창으로 복귀, `--screenshot` PNG(가운데 창 빨강, 위쪽 막대 파랑, 뒤집힘 없음), `--exit-after`.
- 중첩(winit, 호스트 KDE Plasma Wayland, 배율 1.2): kitty 실행과 캡처, `wayland-info` 전역 36개, 마시멜로 독립 셸(설치본 0.1.0, `ext-toplevel` 모드)이 layer-shell 막대·위젯·배경을 그리고 kitty가 그 위 가운데에 뜨는 캡처, 셸 IPC `lockForSleep`로 `ext-session-lock` 잠금 화면이 뜨고 상태가 `secure`가 되는 캡처, fcitx5가 `zwp_input_method_v2`를 만들고 kitty에 포커스가 갈 때 `activate`·`content_type`을 받는 것.

**실행하지 않았거나 확인하지 못한 것**

- 실제 TTY·DRM·libinput·libseat(0단계 범위 밖), 다중 출력, 실제 터치 기기, 태블릿, XWayland.
- 한글 조합 입력 자체(키 입력을 주입하지 않음 — 입력기 활성화까지만 확인), 클립보드 복사·붙여넣기, 끌어 놓기, 팝업 grab의 실제 클릭 시나리오, 사람이 하는 이동·크기 조절.
- Rust 1.80.1 툴체인으로의 빌드(로컬에 없음 — CI의 `msrv` 작업이 확인), clippy(로컬에 구성 요소 없음), CI 워크플로 자체의 실행.
- 셸 첫 실행(캐시가 빈 상태)의 26초 캡처에서는 셸이 보이지 않았습니다. 이후 같은 조건으로 캡처한 4회(창 포함·`wayland-info` 실행 후·잠금 화면)에서는 모두 보였고, 첫 실행의 원인은 확인하지 못했습니다.

## 단계별 계획

| 단계 | 내용 | 주로 참고·이식할 곳 |
| --- | --- | --- |
| 1 | DRM/KMS·libinput·libseat 세션, 다중 출력·핫플러그, 분수 배율, 출력 설정 | Smithay anvil `udev.rs`(MIT), niri의 tty·출력 관리(GPL-3.0-or-later), cosmic-comp의 kms(GPL-3.0), wlroots 출력 상태 처리(MIT, 개념) |
| 2 | 터치 제스처, 태블릿, 화면 회전 | niri의 터치·제스처 처리(GPL-3.0-or-later), cosmic-comp(GPL-3.0), Wayfire의 제스처 플러그인(MIT), Hyprland 제스처(BSD-3-Clause) |
| 3 | XWayland | Smithay `xwayland`·anvil `shell/x11.rs`(MIT), niri의 xwayland-satellite 연동 방식(GPL-3.0-or-later), cosmic-comp(GPL-3.0) |
| 4 | screencopy·포털·화면 공유 | niri의 screencopy·PipeWire 캐스트(GPL-3.0-or-later), cosmic-comp(GPL-3.0), wlroots/sway의 프로토콜 구현(MIT, 개념) |
| 5 | 셸 통합: 최소화·스냅·작업 공간 IPC로 어댑터 대체, 셸이 그리는 창 장식, blur/background-effect, 창↔독 모핑 애니메이션 | 마시멜로 고유 설계, Hyprland의 애니메이션·블러(BSD-3-Clause), Wayfire 효과(MIT), niri 애니메이션(GPL-3.0-or-later) |
| 6 | 로그인 세션(세션 파일, 로그인 관리자 연동) | sway·Wayfire의 세션 파일(MIT), niri 세션 스크립트(GPL-3.0-or-later) |

KWin은 파일별로 GPL-2.0-or-later인 것만, labwc(GPL-2.0-only)는 클린룸으로만 참고합니다.

## 1단계의 주요 위험

1. **DRM 출력 관리와 렌더 루프 재구성.** 지금은 출력 하나와 winit 페이싱에 기대고 있고 버퍼 나이를 쓰지 않습니다. 출력별 vblank 일정, 손상 추적, 다중 GPU·modifier 협상, 핫플러그 시 창·레이어·잠금 화면 재배치를 한꺼번에 바꿔야 하며, 잘못되면 화면 찢김·멈춤이 실기기에서만 드러납니다.
2. **세션·VT 전환과 잠금의 안전성.** libseat 일시 정지·재개 중 장치 재열기, 잠금 상태에서의 VT 전환, 잠금 클라이언트 사망 시 처리가 실제 보안 경계가 됩니다. 중첩 환경에서는 시험할 수 없어 별도 가상 머신·실기기 시험 경로가 필요합니다.
3. **입력 장치와 분수 배율.** libinput의 상대 이동·제스처·터치·태블릿이 들어오면서 포인터 제약, 제스처 충돌, 좌표 변환(회전·배율 1.25 등)과 Qt 셸의 분수 배율 렌더 품질을 함께 맞춰야 합니다. 한글 입력기와 키 반복·단축키 억제의 상호작용도 이 단계에서 실제 키보드로 처음 확인합니다.


## 사용자 정의 스냅 영역

큰 모니터에서 주 작업 창·도구·참고 자료를 원하는 비율로 배치할 수 있도록 `[snap_zones]`에서 선택형 영역을 정의합니다. 기본 스냅과 별개로 동작하며 기본 키는 추가하지 않습니다.

```toml
[snap_zones]
main = [0, 0, 7000, 10000]
tools = [7000, 0, 10000, 5000]
reference = [7000, 5000, 10000, 10000]
[[binding]]
keys = "Super+Alt+1"
action = "snap-zone-main"
[[binding]]
keys = "Super+Alt+2"
action = "snap-zone-tools"
[[binding]]
keys = "Super+Alt+3"
action = "snap-zone-reference"
```

좌표는 독·패널을 뺀 사용 가능 영역에 대한 왼쪽·위·오른쪽·아래 **끝점**(0~10000; 7000=70%)입니다. 인접 영역은 같은 끝점을 공유하면 홀수 논리 픽셀에서도 틈이나 중복이 생기지 않습니다. 영역끼리 겹치거나 여백을 남기는 설계도 허용합니다. 최대 32개 영역, 이름은 소문자 ASCII·숫자·하이픈·밑줄 1~32자입니다. 존재하지 않는 이름과 잘못된 영역은 설정 오류입니다.

기존 스냅 경로를 사용하므로 같은 영역의 단축키를 다시 누르거나 Super+Down으로 일반 창을 복원합니다(이름이 달라도 좌표가 같으면 같은 영역으로 판단). 기존 절반·사분면 스냅과 전환해도 최초 자유 창의 위치·크기를 유지합니다. 화면 크기나 패널 영역이 바뀌면 재계산하고, 영역이 너무 작거나 앱의 크기 힌트에 맞지 않으면 배치를 거부하거나 일반 창으로 복원합니다. 잠금·단축키 억제·입력 grab·전체화면 제한은 기존 스냅과 같습니다. **이번 단계는 키보드 기반 단일 출력 스냅**이며 그래픽 영역 편집기·드래그 영역 선택·창 자동 채우기는 포함하지 않습니다.


### Shift 드래그로 사용자 정의 영역 선택

설정 파일의 **최상위**(다른 TOML 테이블보다 앞)에 `drag_snap_zones = true`를 지정하고 하나 이상의 `[snap_zones]` 영역을 정의하면, 창 이동 중 Shift만 누른 상태에서 포인터가 가리키는 영역을 기존 스냅 미리보기로 표시합니다. Shift를 누르거나 떼면 포인터가 정지한 상태에서도 미리보기가 바뀝니다. Shift를 누른 채 마지막 마우스 버튼을 놓으면 표시한 영역으로 스냅합니다. Shift를 먼저 떼면 기존 가장자리 스냅으로 돌아갑니다. Ctrl·Alt·Super를 함께 누른 경우도 일반 스냅 모드입니다. 기본값은 꺼짐이며 `drag_snap = false`는 두 모드 모두 끕니다.

최소 24 논리 픽셀 이동 후에만 후보가 생깁니다. 패널·독이나 영역 사이 빈 곳, 크기 제약이 맞지 않는 영역에서는 일반 창으로 남으며 다른 영역/가장자리로 자동 대체하지 않습니다. 영역이 겹치면 화면에서 가장 작은 사각형, 같은 면적이면 이름의 사전순이 우선합니다. 인접 영역의 공유 경계는 오른쪽/아래쪽 영역에 속합니다(반열린 구간). 미리보기와 최종 드롭은 같은 후보 함수와 기존 복원 경로를 사용합니다. 잠금·포커스 상실·이동 취소로 미리보기를 제거하며 단축키 억제 중에는 사용자 정의 영역을 선택하지 않습니다. 현재는 마우스 이동 grab과 단일 논리 출력에서 지원합니다. 터치 전용 모드와 영역 전체를 보여주는 별도의 오버레이 편집기는 후속 범위입니다.


### 그래픽 영역 편집기 (빠른 도구 → 창 배치)

영역 그리기에서 미리보기 위에 사각형을 그리거나 영역 추가로 기본 영역을 생성한 뒤, 이름 및 좌·상·우·하 끝점을 퍼센트(소수 둘째 자리까지)로 편집합니다. 영역 수정/삭제 후 프로필 저장을 선택하면 `$XDG_CONFIG_HOME/marshmallow-snap-zones.toml`(기본 `~/.config`)에 전용 프로필을 원자적으로 저장합니다. 다른 편집기에서 먼저 저장한 경우 기존 파일을 덮어쓰지 않습니다. 다시 읽기는 현재 초안을 버립니다. 기본 설정 경로로 실행하는 자체 컴포지터가 시작 시 및 실행 중 프로필을 읽습니다. 별도 `--config` 경로와 비어 있지 않은 `[snap_zones]`가 있는 수동 설정에서는 프로필을 읽지 않으며 `drag_snap=false`도 유지됩니다. 프로필은 Shift 드래그용이며 키보드 단축키는 기존 수동 설정에서 정의합니다. 현재 실행 중인 컴포지터를 자동 종료하거나 재시작하지 않습니다.


### 작업 목적별 배치 프리셋

창 배치 편집기에 **3D 작업·개발·일상** 세 슬롯과 기본 예시를 제공합니다. 기본 예시로 초안 교체는 70:30 작업/도구/참고 배치, 60:40 편집기/브라우저/터미널 배치, 50:50 좌우 배치를 불러옵니다. 각 슬롯에 현재 초안을 독립적으로 복사하거나 명시적으로 덮어쓸 수 있습니다. 저장한 슬롯을 불러오는 동작은 활성 프로필을 덮어쓰지 않습니다. 초안을 확인하고 **프로필 저장**을 선택하면 실행 중인 자체 컴포지터의 다음 안전한 시점에 적용됩니다. 슬롯은 기존 활성 TOML과 별도의 `marshmallow-snap-zones-{creative,development,everyday}.toml` 파일에 저장되며, 이전 단일 프로필 파일은 마이그레이션 없이 그대로 사용합니다. 각 슬롯의 revision을 검사하므로 다른 편집기가 먼저 저장한 변경을 덮어쓰지 않습니다. 오류가 있는 슬롯은 자동으로 초기화하지 않고 나머지 슬롯과 활성 배치는 계속 사용할 수 있습니다. 빈 영역 목록을 슬롯에 저장하는 것도 허용합니다. 수동 설정 우선순위와 명시적 `--config` 격리는 이전과 같습니다.


### 실행 중 활성 배치 변경

기본 설정 경로에서 설정이 유효하거나 파일이 없고 기본값을 사용할 때, 직접 정의한 스냅 영역이 없으며 `drag_snap`이 켜진 경우에만 활성 편집기 프로필을 관찰합니다. 전용 백그라운드 읽기 스레드가 약 1초 간격으로 최대 8 KiB의 활성 파일을 확인하고, 이벤트 루프는 파일 I/O 없이 최신 유효한 영역만 반영합니다. 저장 슬롯 파일은 관찰하지 않습니다. 잠금 또는 입력 grab/이동 미리보기 중에는 적용을 미루고, 이후 새 저장이 기존 대기 변경을 대체합니다. 잘못된 파일은 마지막 정상 배치를 유지하고, 삭제 또는 유효한 빈 프로필은 편집기 영역을 해제합니다. 기존 스냅 창은 이동·크기 변경하지 않으며 새 드래그부터 규칙이 적용됩니다. 수동 단축키·기존 설정·자동 시작은 변경하지 않습니다. 시작 시 수동 영역을 지정했거나 별도 `--config`를 사용하면 모니터를 시작하지 않습니다. 수동 설정 파일 전체를 다시 읽는 기능과의 통합은 별도입니다.


### 스냅 어시스트: 빈 영역 추천과 선택 배치

창을 스냅한 뒤 **Super+Alt+A**로 추천을 시작하거나 다음 후보로 순환합니다. 주황색 윤곽은 이동할 자유 창의 현재 위치, 흰색 윤곽은 대상 영역입니다. **Super+Alt+Enter**로 승인하면 선택한 창만 스냅하고 키보드 포커스를 옮기며, **Super+Alt+Esc** 또는 마우스 클릭으로 취소합니다. `auto_snap_assist = true`(최상위 설정, 기본 false)는 성공한 스냅 직후 추천을 표시합니다. 자동 이동은 하지 않습니다. `snap-assist-next`, `snap-assist-accept`, `snap-assist-cancel` 액션으로 키를 변경할 수 있습니다.

현재 작업 공간의 비최소화 자유 창만 후보입니다. 이미 스냅된 창의 요청 영역과 겹치는 영역은 제외하며, 자유 창의 일시적인 겹침은 예약으로 보지 않습니다. 대상은 현재 스냅 종류의 반대 절반·다른 사분면 또는 현재 사용자 정의 프로필 영역입니다. 큰 영역 우선, 같은 영역에서는 위쪽 z-order부터 추천하며 최대 32개 후보 창을 검사합니다. 크기 제한에 맞지 않는 후보는 제외합니다. 변경된 포커스·영역·창 위치·크기 제한·잠금·grab에서는 추천을 무효화하고 승인 직전 다시 검증합니다. 기존 창은 이동시키지 않고 승인한 창의 최초 자유 위치를 유지합니다. 현재 단일 출력의 키보드 기반 윤곽 미리보기이며, 창 제목/썸네일 목록과 포인터·터치로 직접 선택하는 별도 셸 UI는 미포함입니다.


### 스냅 어시스트 창 썸네일 선택

추천 영역 안에 현재 페이지의 실제 Wayland 창 내용을 비율 유지 축소한 카드(최대 6개)를 표시합니다. 카드가 작으면 열·행 수가 줄어들며 96×80 논리 픽셀 미만에서는 기존 윤곽 및 키보드 선택만 유지합니다. 주황색 강조는 현재 키보드 후보이며 Super+Alt+A로 다음 후보/페이지/영역을 순환할 수 있습니다. 마우스 왼쪽 클릭 또는 단일 터치 탭을 카드 안에서 완료하면 해당 창을 배치합니다. 카드 밖 이동, 복수 접점, 다른 버튼, 잠금·포커스 상실·후보 무효화는 선택을 취소합니다. 일반 앱에는 카드 선택 press/release를 전달하지 않습니다. 상위 shell layer의 입력은 우선합니다. 썸네일은 기존 surface buffer를 재사용하며 별도 화면 캡처 파일, IPC, 썸네일 텍스처 캐시는 만들지 않습니다. 실제 창과 썸네일의 렌더 ID를 분리하고 대상 카드 경계로 클리핑합니다. 현재 단일 출력에서 창 내용으로 식별하는 방식이며 제목·검색·접근성 UI와 실제 기기 입력 검증은 후속 범위입니다.


### 스냅 그룹: 함께 배치한 창을 한 작업 단위로 관리

스냅 어시스트에서 창을 선택해 배치할 때 기존 스냅 창과 선택한 창을 같은 그룹으로 기록합니다. 그룹의 창을 기준으로 다른 빈 영역을 채우면 같은 그룹에 추가됩니다. 최대 32개 그룹, 그룹당 32개 창을 세션 메모리에서 관리하며 창을 자동 실행하거나 재시작 후 복원하지 않습니다.

| 기본 키 | 동작 |
| --- | --- |
| Super+Alt+G | 현재 작업 공간의 보이는 그룹 순환 및 함께 올리기 |
| Super+Alt+M | 포커스된 창의 그룹 최소화 |
| Super+Alt+R | 현재 작업 공간에서 마지막으로 그룹 최소화한 창 묶음 복원 |
| Super+Alt+Shift+G | 포커스된 그룹 해체(창의 배치 유지) |

액션 이름은 각각 `snap-group-next`, `snap-group-minimize`, `snap-group-restore`, `snap-group-dissolve`입니다. 그룹 전환은 보이는 멤버의 기존 z-order를 보존하며 다른 그룹/작업 공간에 영향을 주지 않습니다. 그룹 최소화는 현재 보이는 멤버만 숨기고, 개별적으로 이미 최소화한 창은 그룹 복원 대상이 아닙니다. 개별 최소화/복원은 그룹 숨김 소유권을 해제합니다. show-desktop의 숨김 묶음은 독립입니다. 창 종료·unmap·작업 공간 이동·새 스냅·자유 창 복원·최대화·전체화면은 해당 창을 그룹에서 제거합니다. 남은 창이 하나면 그룹은 해체되며 숨겨진 창은 기존 개별 복원으로 복구할 수 있습니다. 잠금·입력 grab·터치 시퀀스·단축키 억제·레이어 키보드 포커스에서는 그룹 액션을 실행하지 않습니다. 이번 단계는 키보드 기반 그룹 관리이며 Alt+Tab 변경, 작업 표시줄 그룹 UI 및 영구 그룹 저장은 포함하지 않습니다.


### 직접 배치한 창 그룹 만들기 및 작업 공간 이동

**Super+Alt+J**로 현재 포커스된 스냅 창에서 시작해 양의 길이의 공유 변으로 연결된 같은 작업 공간의 가시 스냅 창을 그룹화합니다. 모서리만 닿거나 겹치는 영역, 자유 창·최소화 창·이미 다른 그룹에 속한 창은 제외합니다. 후보가 충돌하면 위쪽 z-order를 우선하고 선택된 영역과 겹치는 후보는 건너뜁니다. 그룹을 자동 합치거나 기존 창을 재배치하지 않습니다. 최대 32개 그룹/멤버 제한은 그대로입니다.

**Super+Alt+Shift+1~9**는 포커스 그룹 전체를 지정 작업 공간으로 옮깁니다. 해당 작업 공간으로 자동 전환하지 않습니다. 대상 작업 공간의 기존 창은 건드리지 않으며, 이미 배치된 창과 영역이 겹칠 수 있습니다. 모든 멤버의 소속을 사전 검증한 뒤 일괄 이동하고 상대 z-order, 스냅 위치·크기·복원 기억, 최소화 상태, 그룹 소유 숨김 묶음을 유지합니다. 원래 작업 공간의 show-desktop 묶음에서는 제거합니다. 기존 Super+Shift+숫자 개별 이동은 그룹에서 분리하는 동작을 유지합니다. 액션 이름은 `snap-group-create`, `snap-group-move-to-workspace-1`~`snap-group-move-to-workspace-9`입니다. 잠금 및 grab 등 기존 그룹 작업 제한을 따릅니다. 단일 출력의 세션 내 그룹이며 영구 저장과 그래픽 그룹 편집은 별도입니다.


### 스냅 그룹 세션 저장 및 복원 (선택형)

최상위 설정에 `snap_group_session = true`를 지정하고 기본 설정 경로로 자체 컴포지터를 시작합니다. 포커스 그룹의 모든 창이 보이며 앱 ID가 전체 세션에서 각각 고유할 때 **Super+Alt+Shift+S**로 한 그룹을 저장합니다. 저장 파일은 `$XDG_CONFIG_HOME/marshmallow/snap-group-session.toml`(기본 ~/.config)이며 기존 저장본을 교체합니다. 창 제목·문서 경로·명령·프로세스 ID는 기록하지 않고 앱 ID와 상대 스냅 영역, 작업 공간 번호, 상대 z-order만 저장합니다. 파일은 32 KiB 이하, 최대 32개 멤버, 0600 임시 파일과 원자적 교체를 사용합니다. 앱 ID는 구문 안전성을 위한 16진수 인코딩이며 암호화가 아닙니다. 명시적 --config 세션에는 적용하지 않습니다.

재시작 후 사용자가 필요한 앱을 직접 실행하고 저장했던 작업 공간에 가시 자유 창으로 둔 다음 **Super+Alt+Shift+R**을 누릅니다. 앱 ID의 정확한 일치가 각각 단 하나여야 하며, 다른 작업 공간/최소화/기존 그룹/최대화·전체화면 창은 건드리지 않습니다. 모든 후보와 크기 제한, 기존 스냅 영역 충돌, 그룹 용량을 검증한 다음에만 배치합니다. 복원 시 현재 해상도의 사용 가능 영역에서 상대 좌표를 재계산하며, 자유 창의 복원 위치는 현재 세션의 배치에서 기록합니다. 앱 ID는 클라이언트가 제공하는 값으로 신원 인증 수단은 아닙니다. 자동 실행, 문서 복원, 여러 저장 슬롯, 다중 창 동일 앱 식별, 자동 복원은 미포함입니다. 파일 읽기/저장은 명시적 단축키 실행 시에만 동기적으로 수행합니다. 결과는 컴포지터 로그에서 확인합니다. 비활성화해도 파일은 남으므로 삭제하려면 해당 파일을 직접 삭제합니다.


### 이름 있는 작업 그룹 프로필 및 명시적 앱 실행

기존 익명 저장 슬롯과 단축키를 유지하면서 최대 16개의 별도 이름을 `snap_group_profiles = ["creative", "dev"]`로 선언합니다(최상위 설정). 이름은 소문자 ASCII·숫자·하이픈·밑줄 1~32자로 제한됩니다. `snap-group-save-profile-creative`, `snap-group-launch-profile-creative`, `snap-group-restore-profile-creative` 등의 액션을 원하는 키에 연결합니다. 각각 `snap-group-session-creative.toml`처럼 독립 파일을 사용하며, 기존 익명 파일을 변경하지 않습니다. `snap_group_session = true`와 기본 설정 경로가 필요합니다. 별도 기본 단축키는 추가하지 않습니다.

앱 실행은 프로필별 수동 허용 목록에서만 가져옵니다. 예를 들어 `[snap_group_launch.creative]` 아래에 `"org.blender.Blender" = ["blender"]` 및 `"org.kde.krita" = ["krita"]`를 지정합니다(실제 앱 ID 확인 필요). 저장 파일은 앱 ID 및 배치만 갖고 실행 명령을 해석하지 않습니다. 실행 액션을 명시적으로 요청하면 저장 작업 공간, 전체 배치 충돌, 기존 창의 가시성·크기, 중복 ID 및 미매핑 중인 일치 창을 검사하고, 없는 앱만 실행합니다. 필요한 앱 중 하나라도 허용 목록에 없으면 전체 요청을 거부합니다. 동일 ID의 실행 요청은 프로필을 바꾸더라도 30초 동안 재시도하지 않습니다. argv는 사용자가 신뢰하는 compositor.toml의 설정에서만 읽으며 자동 shell 해석은 하지 않습니다. 실행 실패나 앱이 늦게 매핑되는 경우는 로그를 확인하세요. 실행 완료를 보장하지 않으며 앱이 열린 후 복원 단축키를 따로 눌러야 합니다. 이미 알려진 미매핑 창의 앱 ID가 저장 멤버와 같으면 저장/복원도 보류합니다. 자동 실행/복원, 문서 복구, 창 여러 개를 가진 동일 앱의 식별, GUI 프로필 선택기는 포함하지 않습니다.


### 셸의 작업 환경 관리자 (빠른 도구 → 작업 환경)

기본 설정과 저장본을 읽는 전용 명령 `marshmallow-compositor --group-profiles`을 제공합니다. 다른 실행 옵션과 함께 사용할 수 없으며 Wayland 연결, 파일 쓰기, 앱 실행 없이 JSON만 출력합니다. 자체 컴포지터 바이너리를 PATH에 등록해야 셸에서 조회할 수 있습니다. 관리자에서 익명 슬롯과 선언된 최대 16개 프로필의 저장 상태, 작업 공간, 앱 ID, 배치 비율 미리보기, 앱별 실행 허용 여부 및 실제 설정에서 유효한 단축키를 확인합니다. 실행 argv는 공개하지 않습니다. 잘못된 파일은 확인 필요 상태로 표시하고 조회 오류 시 이전 목록을 지웁니다. 새로고침은 기본 경로 설정만 읽으며 실행 중인 컴포지터의 설정/적용 상태를 보증하지 않습니다. 별도 --config 세션은 대상이 아닙니다.

저장·실행·복원은 기존 컴포지터 단축키로 수행합니다. 패널을 닫고 원하는 그룹에 포커스를 둔 뒤 저장하고, 저장된 작업 공간에서 실행 및 복원을 순서대로 요청합니다. 관리자 버튼은 해당 단축키를 복사할 뿐 입력을 합성하거나 명령을 실행하지 않습니다. 기본 비활성화 설정 및 기존 권한 경계를 유지합니다. 셸에서 직접 조작하는 권한 제한 IPC, 실행 중인 세션의 확인 응답, 자동 복원 및 GUI에서 이름 선언/수정은 후속 범위입니다.


### 작업 환경 관리자 직접 제어 (명시적 허용)

최상위 `snap_group_control = true`와 기존 `snap_group_session = true`를 설정하고 기본 경로로 자체 컴포지터를 시작하면 전용 Wayland 그룹 제어 글로벌을 제공합니다. 기본값은 꺼짐입니다. security-context가 없는 일반 Wayland 클라이언트에만 요청을 허용하며, 셸 실행 파일 자체를 인증하는 권한은 아닙니다. 이 설정을 켜면 동일 세션의 다른 비격리 클라이언트도 제한된 요청을 할 수 있습니다. 별도 --config 세션에는 제공하지 않습니다.

빠른 도구 → 작업 환경에서 프로필을 고르고 **현재 세션 확인**을 누르면 실제 작업 공간, 저장 대상 그룹(셸 아래 최상위 가시 창의 그룹), 저장 파일 개정값을 조회합니다. 저장/실행/복원 중 하나를 선택하고 다시 확인해야 요청합니다. 저장 시 그룹 멤버·앱 ID·영역·쌓임 순서가 바뀌었거나 작업 공간이 바뀌면 거부합니다. 컴포지터가 재시작되어 세션 표식이 달라졌거나 저장본이 조회와 달라진 경우도 거부하며, 손상된 저장본은 이 UI로 덮어쓰지 않습니다. 개정값은 낙관적 변경 검출용이지 인증 또는 암호학적 서명은 아닙니다. 일반 사용자 설정 변경과 동시 파일 교체 사이에 완전한 파일 CAS를 보장하지는 않습니다.

잠금, 키보드/포인터/터치 grab, 단축키 억제, 이동·선택 진행 중에는 거부합니다. GUI의 명시적 대상 토큰으로 셸 레이어 포커스를 허용하되 기존 키보드 경로의 정책은 유지합니다. 복원은 기존 레이어 포커스를 강제로 빼앗지 않습니다. 실행 요청은 기존 프로필별 argv 허용 목록과 30초 재시도 제한을 사용하며 임의 실행 명령을 받지 않습니다. 응답은 저장 완료 또는 배치·실행 요청 수를 나타내고 실제 앱 매핑/크기 응답을 보장하지 않습니다. 응답 타임아웃 후 자동 재시도하지 않습니다. `marshmallow-compositor --group-control inspect NAME` 및 `--group-control save|launch|restore NAME WORKSPACE TARGET REVISION EPOCH`은 현재 WAYLAND_DISPLAY의 전용 프로토콜만 사용합니다. 빈 슬롯 이름은 CLI에서 `-`입니다. 이전 단축키와 읽기 전용 조회는 계속 지원됩니다.


### 작업 환경 원클릭 자동 복원

이름 있는 저장 프로필에 실행 허용 목록이 등록되어 있고 제어 IPC가 켜져 있을 때, 저장했던 작업 공간에서 **현재 세션 확인 → 작업 환경 자동 복원 → 확인**을 선택합니다. 없는 앱 실행을 한 번만 요청하고 셸이 약 0.9초 간격으로 서버 상태를 확인합니다. 서버는 동시에 한 복원 작업만 유지하고 최대 30초, 마지막 유효 확인 후 최대 6초 동안만 작업을 보존합니다. 모든 앱 ID가 고유한 가시 자유 창으로 확인되고 같은 실제 창 식별자가 700ms 이상 유지되면 기존 전체 배치 사전 검증을 다시 실행한 뒤 복원합니다. 준비 개수와 앱 실행 요청 개수를 구분하여 표시합니다.

작업 공간 전환이나 잠금은 서버의 대기 작업을 즉시 폐기합니다. 저장본 변경, 중복 앱 ID, 창 상태·크기 충돌, 입력 grab 등 안전 조건 위반 시 다음 확인에서 중단합니다. 프로필 파일은 해시뿐 아니라 파싱한 스냅샷 전체를 비교합니다. 취소 버튼은 아직 진행 중인 배치 요청을 폐기하고 이미 시작한 앱은 종료하지 않습니다. 패널을 닫거나 다른 탭/프로필로 이동하면 이후 상태 확인을 중단합니다. 이미 전송된 마지막 확인이 처리되어 배치가 완료됐을 수 있으며 이를 되돌리지는 않습니다. 자동 재실행이나 자동 작업 공간 전환은 하지 않습니다. 앱 ID는 인증된 신원이 아니고, 나중에 새 창이 나타날 가능성까지 보장하지 않습니다. 실제 창 크기 ACK도 별도입니다.

기존 IPC execute에 `auto-start`, `auto-poll`, `auto-cancel`을 추가했습니다. 시작 응답의 job 표식을 후속 요청의 TARGET으로 전달하고 같은 세션 epoch/프로필/작업 공간/개정값을 유지합니다. 폴링은 서버의 명시적 요청 처리에서만 배치를 진행하며 이벤트 루프 타이머는 만료된 작업 제거만 수행합니다. 기존 opt-in 및 비격리 클라이언트 권한 범위를 그대로 사용합니다.


### 통합 작업 공간 Overview

빠른 도구 → 작업 공간에서 현재 세션의 9개 작업 공간별 창 수, 최소화 창 수와 스냅 그룹 수를 조회합니다. 작업 공간을 선택하면 최대 8개 창씩 페이지를 표시하며, 현재 사용 가능 영역에 맞춘 상대 배치 미리보기와 창 제목·앱 ID·그룹 소속을 확인할 수 있습니다. 비활성 공간의 자유 창은 보관된 위치를 사용하며, 스냅 창은 요청된 배치 영역을 사용합니다. 알 수 없거나 화면 밖 위치는 미리보기에서 제외됩니다. 캡처 또는 실시간 썸네일이 아니며 페이지별 배치만 표시합니다. 같은 페이지 안에서 그룹 번호를 부여합니다. 저장 프로필 이름도 표시하고 작업 환경 관리자로 이동할 수 있습니다.

작업 공간 전환, 개별 창 전환/최소화 복원, 그룹의 가시 창 전환은 명시적 확인 후 실행합니다. 그룹의 개별 최소화 창은 유지합니다. 세션 표식, 원래 작업 공간 및 창의 소속·제목·앱 ID·최소화·그룹 구성 표식을 검증하고 잠금, grab, 자동 복원 진행 중에는 제어를 거부합니다. 기존 snap_group_control 및 snap_group_session opt-in을 재사용하며 셸 인증 범위는 변경하지 않습니다. Wayland 프로토콜 버전 2의 overview/navigate 요청을 추가했고 버전 1의 프로필 요청을 유지합니다. 현재 기본 설정 세션, 단일 출력, 명시적 새로고침 기반이며 연속 실시간 미리보기, 드래그 이동, 창 검색 및 프로필 직접 선택은 후속 범위입니다.


### Overview에서 창·그룹 이동

창 배치 미리보기 또는 목록의 창/그룹 이동 손잡이를 보이는 다른 작업 공간 버튼에 드래그하여 놓고 확인합니다. 스크롤 때문에 두 대상이 동시에 보이지 않을 때, 키보드 또는 터치 사용자에게는 창 이동/그룹 이동 버튼과 목적지 선택 목록을 제공합니다. 같은 공간 드롭, 화면 밖 드롭, 드래그 취소는 이동 요청을 만들지 않습니다. 기존 그룹의 창 하나를 이동하면 그룹에서 분리되며, 그룹 이동은 최소화된 멤버까지 함께 옮깁니다. 활성 작업 공간은 그대로 유지하고 목적지가 활성 공간이면 가시 멤버만 Space에 매핑합니다. 대상 작업 공간의 기존 창이나 디스크에 저장한 프로필은 자동 변경하지 않습니다. 그룹 이동은 모든 멤버의 기존 스냅 크기 조건이 현재 영역에 맞는지 사전 검사합니다. 개별 창은 기존 단일 출력 스냅/복원 정책을 적용하므로 크기 조건이 바뀌면 일반 창으로 복귀할 수 있으며 영역 충돌은 자동 해결하지 않습니다.

프로토콜 v3의 relocate 요청은 활성 공간과 실제 출발 공간을 구분하고 목적지 및 이전 대상 표식을 검사합니다. v1/v2 호환을 유지하며 오래된 서버에서는 이동 UI를 숨깁니다. 명시적 확인 후 서버에서 동일 세션·작업 공간·대상 구성·잠금/grab/자동 복원 여부를 재검증합니다. 이동에는 별도 권한 추가가 없고 기존 opt-in을 사용합니다. 드래그 중 자동 스크롤은 제공하지 않습니다.


### 전체 작업 공간 창 검색 (빠른 도구 → 창 검색)

Overview의 전체 작업 공간 창 검색 버튼 또는 빠른 도구의 창 검색 탭을 엽니다. 프로토콜 v4 검색 요청은 현재 세션에서 모든 9개 공간의 매핑된 창을 대상으로 앱 ID와 제목을 검색합니다. 대소문자 무시, 정확/접두/단어/부분 일치, 구분자 제외, 한글 완성형 음절의 호환 초성(예: ㅂㄹㄷ → 블렌더), 3자 이상 제한된 영문·숫자 약어 순서 일치를 지원합니다. 여러 검색어는 AND 조건이며 같은 스냅 그룹의 다른 멤버 제목/앱 ID로도 찾을 수 있습니다. 직접 일치를 그룹 간접 일치보다 높게, 동점이면 현재 작업 공간·최소화 제외·상위 z-order를 우선합니다. Unicode 정규화 및 일반 오타 교정은 아닙니다. 128자/8단어, 각 검색 필드 256자, 페이지당 8개 창으로 제한합니다. 빈 검색어는 필터에 맞는 전체 창을 정렬합니다.

모든/지정 작업 공간 및 최소화 제외/최소화/그룹 소속/개별 창 필터, 250ms 입력 디바운스, 이전/다음 페이지, 키보드 방향키로 결과 선택 및 Enter로 확인 대화, 명시적 작업 공간·창·그룹 전환과 목적지 선택 이동을 제공합니다. 같은 페이지의 새로고침은 가능한 경우 이전 선택을 유지합니다. IME 조합 중에는 요청하지 않고, 입력·필터·페이지 변경 및 탭 이탈 시 이전 응답/확인 상태를 폐기합니다. 기존 epoch·창 표식 및 출발/활성 작업 공간 검증과 opt-in 정책을 재사용합니다. 실제 창 제목을 검색하지만 디스크 저장/검색 기록/외부 요청은 하지 않습니다. 로컬 CLI argv를 사용하므로 같은 사용자 권한의 프로세스 조회에서 검색어가 일시적으로 보일 수 있습니다. v1~3 클라이언트는 그대로 지원하며 v4 미지원 서버에서는 조회 오류를 안내합니다. 별도 전체 화면 검색, 프로필 자체 검색 및 일반 오타 교정은 미포함입니다.


### 통합 검색 및 셸 명령 팔레트 (빠른 도구 → 통합 검색)

창 검색과 작업 환경 프로필, 9개 작업 공간, 12개 내장 도구를 한 화면에서 탐색합니다. 모든 종류 또는 종류별 필터를 선택할 수 있습니다. 창은 기존 Wayland v4 검색의 상위 8개 결과를 표시하며 고급 창 검색으로 같은 검색어를 전달할 수 있습니다. 프로필은 기본 설정의 읽기 전용 목록을 사용하고 이름 및 저장 멤버 앱 ID, 상태, 작업 공간으로 찾습니다. 셸 도구 및 작업 공간은 고정된 내부 경로를 검색하며 컴포지터 조회가 불가능해도 작동합니다. 로컬 검색은 대소문자 무시, 접두/부분/구분자 제외, 한글 초성, 다중 단어 AND를 지원합니다. 서로 다른 검색 엔진 점수를 섞지 않고 각 결과의 순서를 유지합니다.

방향키로 선택하고 Enter 또는 열기 버튼으로 이동합니다. 프로필은 관리자에서 정확한 이름을 다시 확인하며 없는 프로필은 다른 슬롯으로 자동 대체하지 않습니다. 작업 공간 결과는 해당 공간의 Overview를 열 뿐 자동 전환하지 않습니다. 창 또는 그룹 전환은 별도 확인을 거쳐 기존 서버의 세션/창 표식 검사를 사용합니다. 검색어 및 클라이언트 문자열에서 실행 명령을 만들지 않으며, 실행 중인 앱·파일·설정의 임의 명령 실행 기능은 추가하지 않습니다. IME 조합, 탭 숨김, 오래된 검색 결과 및 프로필 조회 응답을 보호하고 원래의 명시적 권한 설정을 유지합니다. 저장 프로필은 기본 설정을 읽은 결과이며 현재 세션에 적용되었는지 보장하지 않습니다.

Overview에 개별 저장 프로필 열기 버튼을 추가해 정확한 슬롯을 관리자에서 확인합니다. 창·그룹 이동 시 세로 스크롤 영역의 상하 가장자리에서 최대 16 논리 픽셀/16ms의 속도로 자동 스크롤합니다. 뷰포트 바깥이나 중앙에서는 정지하며 놓거나 취소하면 스크롤도 멈춥니다. 목적지 확인 및 서버 검증은 그대로 유지됩니다.
