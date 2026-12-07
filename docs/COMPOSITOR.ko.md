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

**시작하지 않고 설정 점검:** `marshmallow-compositor --check-config [--config PATH]`는 TOML 구문과 액션/키 조합을 검사합니다. `--list-bindings`는 같은 설정으로 계산한 실제 적용 예정 키 조합과 액션 ID를 헤더 `keys<TAB>action`의 TSV로 출력합니다(사용자 덮어쓰기와 기본 바인딩 비활성화 반영). 두 모드는 Wayland 소켓이나 GPU를 열지 않고 autostart/spawn 명령을 실행하거나 출력하지 않습니다. 명시한 파일이 없거나 설정이 잘못되면 종료 코드 2로 실패하며 기본값으로 조용히 대체하지 않습니다. 기본 경로에 파일이 없으면 기본 설정을 검사합니다. 실행 중인 컴포지터의 상태를 조회하거나 실제 XKB 키맵 설치/기기 동작을 검증하는 기능은 아닙니다. 이후 셸 단축키 안내를 실제 사용자 설정과 동기화할 때 사용할 수 있습니다.

**공간 방향 창 탐색:** Super+Alt+H/J/K/L은 각각 현재 창의 왼쪽/아래/위/오른쪽에 있는 창으로 포커스를 이동합니다(i3 계열의 공간 탐색 방식). 현재 작업 공간의 표시 중인 창만 후보로 사용하며, 크기·위치는 그대로 유지합니다. 같은 행/열에서 투영 영역이 겹치거나 맞닿은 창을 우선하고 그 안에서 창 중심이 가까운 쪽을 선택합니다. 대각선 창만 있으면 그쪽도 탐색하며 동점은 가장 위의 창이 우선합니다. 화면 끝에서 반대편으로 순환하지 않고 후보가 없으면 키 입력을 기존 경로로 전달합니다. 잠금·단축키 억제·레이어 포커스·전체화면·활성 grab 중에는 창을 변경하지 않습니다. `focus-left`, `focus-down`, `focus-up`, `focus-right` 동작을 TOML에서 원하는 키로 변경할 수 있습니다. 기존 Alt+Tab과 스냅 단축키는 유지합니다.

**1/3·2/3 스냅:** Super+Alt+1~5는 왼쪽·가운데·오른쪽 1/3 및 왼쪽·오른쪽 2/3에 배치합니다. Super+Ctrl+1~5는 위·가운데·아래 1/3 및 위·아래 2/3에 배치합니다. 울트라와이드에서는 세 열, 세로 화면에서는 세 행을 만들거나 2/3 주 작업 창과 1/3 보조 창으로 나눌 수 있습니다. 앱의 최소/최대 크기 제한, 독/상단바의 exclusive zone, 출력 변경 후 재배치, 같은 위치 재입력 시 원래 일반 창 복원 정책을 기존 스냅과 공유합니다. 3등분 축의 경계는 floor(길이×번호/3)로 계산하여 홀수 크기에서도 틈이나 중복 없이 이어집니다. 축이 3px 미만이면 거절합니다. 사용자 액션은 `snap-column-first`, `snap-column-middle`, `snap-column-last`, `snap-column-first-two`, `snap-column-last-two` 및 같은 접미사를 쓰는 `snap-row-*`입니다. 기존 드래그 스냅은 그대로 유지하며 이 동작은 자동 타일링이 아닙니다.

**작업 공간별 지속형 자동 타일링:** Super+Shift+T로 현재 작업 공간의 균등 타일링 모드를 켜거나 끕니다(기본 꺼짐, 세션 내 작업 공간별 독립 설정). TOML의 `auto_layout_workspaces = [1, 3]`으로 시작 시 특정 작업 공간만 자동 모드로 열 수 있습니다(1~9, 중복 금지). 창 1개는 사용 가능 영역 전체, 2~4개는 가능한 경우 기존 균등 배치를 유지합니다. 5~16개는 빈 영역 없이 적응형 그리드에 배치합니다. 가로 화면은 행, 세로 화면은 열을 우선하며, 나머지 창은 각 행/열을 가득 채웁니다. 크기 제약이 맞지 않으면 창의 순서는 바꾸지 않고 다른 행/열 개수와 반대 방향도 검사합니다. 창 생성·닫힘·최소화·복원·작업 공간 전환·출력 변경 및 앱의 최소/최대 크기 힌트 커밋 변경에서 재계산합니다. 일반 프레임·버퍼 커밋에서 크기 힌트가 그대로이면 재배치하지 않고, 잠금/grab 중에는 기존 지연 정책을 유지합니다. 포커스를 바꾸어도 처음 매핑한 순서대로 위치를 유지합니다. 17개 이상 또는 모든 후보 배치에서 크기 제약이 맞지 않으면 새 배치를 적용하지 않으며 이후 창 수/출력 변경 시 다시 시도합니다. 최대화·전체화면 창이 있는 동안은 자동 배치를 보류하며 잠금·레이어 포커스·활성 grab·단축키 억제 중에는 실행하지 않습니다. 같은 영역 재적용은 기존 복원 기억을 유지합니다. 모드를 끄면 기존 배치는 남고, 개별 스냅/복원·드래그·명시적 일회성 배치를 수행하면 해당 공간의 자동 모드가 종료됩니다. Super+Alt+R로 표시 중인 스냅 창을 원래 크기로 복원할 수 있습니다. 사용자 액션은 `toggle-auto-layout`이며 `snap-fill`은 사용 가능 영역 전체를 차지하는 스냅(전체화면과 다름)으로 따로 지정할 수 있습니다. 단일 출력에서 최대 16창을 지원하며 기존 일회성 균등 배치는 2~4창 그대로입니다. 사용자 지정 `snap-grid-2-3-1-2` 액션은 3열 중 2번째, 2행 중 첫 번째 영역에 한 창을 스냅합니다(인덱스 1부터, 각 축 최대 16분할). 영구 세션 저장·연속 스크롤형 타일링·분할 트리·셸 제어 UI는 아직 없습니다.

**가로 페이지형 타일링(초기 뷰포트):** Super+Shift+V로 현재 작업 공간의 페이지형 모드를 켜거나 끕니다. 시작 설정은 `viewport_workspaces = [2]`이며 기존 `auto_layout_workspaces`와 중복 지정할 수 없습니다. 최대 16창을 안정적인 순서로 페이지당 1~3열에 배치하며 마지막 페이지의 남는 공간은 창으로 가득 채웁니다. 기본 2열이며 `viewport_columns = 3`으로 시작 밀도를 지정할 수 있습니다. Super+Ctrl+V로 현재 작업 공간의 선호 열 수(1→2→3→1)를 바꾸고 모드를 껐다 켜도 세션 중 유지합니다. Super+Ctrl+Shift+L/H로 포커스 창의 상대 너비를 1~8 단계(기본 4)로 늘리거나 줄이고 Super+Ctrl+Shift+V로 기본값으로 복원합니다. 인접 타일의 내부 경계에서 24 논리 픽셀 이내를 Super+마우스 오른쪽 버튼으로 드래그하면 두 창의 합산 가중치를 보존하며 논리 픽셀 단위로 실시간 변경합니다(1단계당 65,536 내부 단위, 기존 키보드 조절 단계 유지). 출력 크기가 바뀌어도 조절 비율을 기억합니다. 극단적으로 큰 출력에서는 가장 가까운 표현 가능한 경계를 선택합니다. 창 크기 제한을 넘지 않고 세 번째 창과 다른 페이지의 할당 영역을 유지합니다. `viewport_boundary_resize = false`로 끌 수 있습니다. 이동 중 포커스·창 목록·힌트·출력이 변하면 조절을 중단하고 마지막 유효 배치를 유지합니다. 같은 페이지의 다른 창은 남은 공간을 상대 비율에 따라 나누며, 각 창의 선호 너비는 작업 공간 이동과 모드 전환 뒤에도 세션 중 기억합니다. 수동 요청이 크기 힌트를 위반하거나 현재 페이지 구성을 바꾸거나 실제 너비를 바꾸지 못하면 적용하지 않습니다. 자동 배치 시 현재 밀도의 페이지별 선호 비율→균등 폭 순으로 검사하고, 어느 페이지도 유효한 배치를 만들 수 없을 때는 더 적은 열을 검사합니다. 다른 페이지의 제약으로 현재 페이지의 정상적인 가변 폭을 잃지 않습니다. Super+Ctrl+H/L 또는 Alt+Tab 등 기존 포커스 이동에 따라 현재 창의 페이지를 표시합니다. Super+Ctrl+Page_Up/Page_Down은 실제 배치의 이전/다음 페이지로 이동하고 가능한 경우 같은 열을 유지합니다. 끝에서는 순환하지 않습니다. 페이지 이동만 필요한 창은 크기 configure를 다시 요청하지 않습니다. 다른 페이지의 창은 최소화하지 않고 화면 밖에 유지하며 렌더·포인터 히트 테스트에서 명시적으로 제외합니다. 표시 페이지의 창·팝업·서브서피스도 할당된 타일 영역을 넘으면 잘라 표시하며, 같은 영역으로 포인터 입력을 제한합니다. 소수 배율에서는 인접한 타일의 공통 경계 좌표를 반올림합니다. 기존 플로팅·균등 모드 및 레이어 셸에는 이 정책을 적용하지 않습니다. 모드를 끄거나 수동 배치/이동, 최대화/전체화면으로 전환하면 뷰포트 배치를 복원합니다. 17창 이상 또는 전체 계획 불가 시 안전하게 모드를 종료하고 일반 위치를 복원합니다. 키보드로 인접 페이지를 이동할 때 180ms ease-out 가로 전환을 적용합니다. `viewport_animation_ms = 0`으로 모션을 끄거나 1~500ms로 조절할 수 있습니다. 화면에 걸친 두 페이지의 실제 타일 영역만 렌더링하고 입력도 동일한 오프셋을 사용합니다. 포인터·터치 grab 중에는 전환을 일시 정지하며 배치 자체가 바뀌면 즉시 안정적인 배치로 전환합니다. 스와이프 이벤트를 제공하는 입력 백엔드에서는 세 손가락 가로 제스처로 화면을 직접 이동시킬 수 있습니다. 한 번의 가로 제스처로 실제 존재하는 여러 페이지를 연속 탐색할 수 있으며, 손을 떼면 이동 거리와 최근 같은 방향 속도를 기준으로 가까운 페이지에 정착합니다. 속도 예측은 최대 한 페이지 폭으로 제한하며 끝 페이지 밖으로 이동하지 않습니다. 경계에서 방향을 반대로 바꾸면 즉시 움직입니다. 작은 이동·취소·수직 제스처는 기존 페이지로 돌아옵니다. `viewport_swipe = false`로 비활성화할 수 있고, 모션 감소(0ms) 설정에서는 중간 이동 표시 없이 끝에서만 페이지를 전환합니다. 두 손가락 스크롤은 기존 클라이언트에 전달됩니다. winit/headless는 실제 터치패드 스와이프 이벤트를 제공하지 않으므로 libinput 물리 백엔드 통합 검증이 필요합니다. 페이지에 정착하지 않는 자유 스크롤 및 다중 출력은 아직 구현하지 않습니다. 별도 자유 폭 스트립 모드는 아래를 참고하세요. 타일 위치 교환은 기존 균등 모드에서만 동작합니다.

**창 생명주기 애니메이션:** `window_animation_ms = 160`(기본값, 0~500ms)으로 생성/복원 페이드 인과 자동 배치가 꺼진 작업 공간의 최소화 페이드 아웃을 조절합니다. 최소화 순간 입력/포커스에서 즉시 제거하고, 아직 살아 있는 창 내용만 원래 창 범위 안에서 다른 창 아래에 짧게 표시합니다. 복원과 최소화를 빠르게 반복해도 현재 불투명도부터 반대 방향으로 전환합니다. 전체 화면, 잠금, 작업 공간 전환, 바탕화면 표시, 출력 영역 변경은 안전 우선으로 즉시 처리하며, 표면 제거 시 실제 입력과 프로토콜 상태는 즉시 정리합니다. 자동 타일링의 최소화는 재배치 충돌을 피하기 위해 즉시 적용합니다. 자동 배치가 꺼진 작업 공간에서는 컴포지터 종료 단축키 또는 루트 null-buffer 커밋 직전에 창 내용을 독립 오프스크린 텍스처로 복사합니다. 실제 창이 제거된 뒤에만 복사본을 페이드 아웃하며 중심 기준 88%까지 축소합니다. GLES는 GPU 텍스처, 헤드리스는 Pixman 소유 이미지를 사용하고 종료된 Wayland 버퍼/창 참조는 보관하지 않습니다. 캡처는 논리 픽셀 해상도, 최대 32MiB씩 전체 3개(픽셀 저장소 기준 최대 96MiB), 준비 캡처는 500ms 이내입니다. 복사 완료를 동기적으로 확인하므로 느린 GPU에서는 종료 요청 시 지연이 발생할 수 있으며, 잠금·작업 공간·출력 변경 시 즉시 폐기합니다. 직접 destroy로 사전 캡처 기회가 없거나 화면 밖/자동 타일링/전체 화면/캡처 실패 시 즉시 종료합니다. 생성/복원 확대 및 자동 타일링 종료 전환은 아직 지원하지 않습니다. 모든 모션을 끄려면 `window_animation_ms = 0`과 `viewport_animation_ms = 0`을 함께 설정합니다.

**자유 폭 연속 스트립(초기 구현):** Super+Shift+B로 현재 작업 공간에서 활성화/해제하거나 `strip_workspaces = [3]`으로 시작할 수 있습니다. 균등 및 페이지형 시작 목록과 중복 지정할 수 없습니다. 창을 페이지에 맞춰 나누지 않고 안정적인 순서로 가로로 이어 붙입니다. 각 창의 기본 폭은 사용 가능 너비 / 선호 열 수(기본 2)이며, Super+Ctrl+Shift+L/H/V로 독립 너비를 조절/복원합니다. 다른 창은 너비가 바뀌지 않고 위치만 이동합니다. 앱의 크기 제한을 만족하는 범위에서 폭을 조정하며, 전체 높이를 수용할 수 없는 창 또는 17개 이상은 기존 안전 복원 정책을 따릅니다. Super+Ctrl+H/L, Super+Alt+H/L 및 Alt+Tab으로 포커스 창을 화면에 최소 거리로 드러내며 가능한 경우 기존 슬라이드 애니메이션을 적용합니다. 창이 화면보다 좁으면 끝에 여백이 남을 수 있습니다. Super+Shift+V는 기존 페이지형 모드로 전환합니다. 세 손가락 가로 스와이프로 실제 스트립 픽셀 범위 내에서 직접 스크롤합니다. 손을 떼면 최근 속도를 최대 한 화면 폭까지 예측하고 이동 방향의 창 중심에 따라 대상을 선택합니다. 해당 창이 완전히 보이는 범위에서 예측 위치를 유지하며, 첫/끝 경계에서는 첫/마지막 창에 정착합니다. 짧은 이동·수직 제스처·취소는 원위치로 복귀하고 기존 `viewport_swipe` 및 모션 감소 설정을 공유합니다. 포커스 창의 왼쪽 또는 오른쪽 경계 24 논리 픽셀 이내에서 Super+오른쪽 버튼 드래그로 독립 너비를 정밀 조절합니다. 반대쪽 경계와 다른 창들의 너비를 고정합니다. 오른쪽 경계 조절은 스크롤 원점을 유지하고, 왼쪽 경계 조절은 오른쪽 경계 및 뒤쪽 창들의 위치를 유지하도록 원점을 조절합니다. 앱의 크기 제한, 스트립 범위와 포커스 전체 표시 조건 때문에 반대쪽 경계를 고정할 수 없는 요청은 제한합니다. Super+Shift+왼쪽 버튼 드래그는 포커스 창의 순서를 놓는 순간 변경합니다. 8 논리 픽셀 이상의 가로 이동 이후, 작업 영역 양끝 48 논리 픽셀(작은 출력은 1/4 폭)에서 최대 900 논리 픽셀/초로 자동 스크롤합니다. 포인터가 창 중심을 지나는 기준으로 삽입 위치를 결정하며 나머지 창 순서·너비·복원 정보를 보존합니다. 작업 영역 밖에서 놓거나 창 목록·출력·포커스·크기 힌트가 바뀌면 취소합니다. 일반 Super+왼쪽 버튼 이동은 기존 플로팅 전환 동작을 유지합니다. `strip_pointer_reorder = false`로 끌 수 있습니다. Super+Alt+Shift+H/L은 인접 창의 순서를 교환하되 각각의 너비·힌트·포커스·복원 위치를 유지합니다. 페이지 전용 이동, 포커스와 무관한 임의 위치 유지, 다중 출력은 별도 구현 대상입니다. 드래그가 활성화되면 원래 창 크기를 나타내는 반투명 윤곽과 실제 삽입 경계 표시가 나타납니다. 자동 스크롤 중에도 드롭 판정과 동일한 좌표를 사용하며, 작업 영역 밖이나 취소된 요청에는 표시하지 않습니다. 드래그 중 실제 창의 surface tree를 한 번만 반투명 고스트로 렌더링하고, 삽입 구간의 이웃 창들은 기존 시간 기반 슬라이드로 공간을 미리 비웁니다. 빠른 방향 반전에서도 현재 보간 위치에서 새 목표로 이동합니다. 클라이언트 configure나 실제 순서는 드래그 중 변경하지 않고 놓을 때 확정합니다. 놓는 순간에는 각 창의 마지막 시각 위치를 실제 확정 위치에 대한 오프셋으로 변환해 부드럽게 정착합니다. 유효한 취소는 원래 순서와 스크롤 위치로 복귀하며, 잠금·출력 변경·창 목록 변경처럼 기존 위치가 더 이상 유효하지 않으면 즉시 미리보기를 폐기합니다. 정착 중 렌더링과 포인터 히트 테스트가 동일한 오프셋을 사용하며 클라이언트 포인터/터치 grab 중에는 애니메이션을 일시 정지합니다. 모션 감소(0ms)는 즉시 이동으로 처리합니다.

**타일 위치 교환과 순서 탐색:** 지속형 자동 타일링이 켜진 작업 공간에서 Super+Alt+Shift+H/J/K/L로 현재 창과 왼쪽/아래/위/오른쪽의 가장 가까운 타일 위치를 교환합니다. 실제 클라이언트 버퍼 크기가 아니라 컴포지터가 할당한 영역을 기준으로 대상을 선택하고, 두 창의 크기 조건을 만족하며 교환 뒤 재배치에서도 같은 그리드가 유지되는 경우에만 적용합니다. 두 창의 원래 일반 창 복원 기억, 포커스 및 z-order는 그대로 유지하고 배치 순서만 교환합니다. Super+Ctrl+H/L은 배치 순서 기준 이전/다음 창으로 포커스를 이동합니다. 화면 끝에서는 순환하지 않습니다. 숨긴 창과 다른 작업 공간 창은 제외합니다. 사용자 액션은 `swap-tile-left/down/up/right`, `focus-tile-previous/next`입니다. 이 순차 탐색은 페이지형 뷰포트에서도 사용되며 연속 스크롤 자체는 제공하지 않습니다.

**한 번에 자동 배치:** Super+Alt+T로 현재 작업 공간의 표시 중인 창 2~4개를 균등 배치합니다. 두 창은 화면 방향에 맞는 절반, 세 창은 열/행 3등분, 네 창은 사분면을 사용합니다. Super+Ctrl+T는 두 창을 절반으로, 세 창 중 가장 위의 창은 화면 절반에 두고 나머지 두 창을 반대편 사분면에 배치합니다. 가장 위에 있는 창부터 왼쪽/위쪽 영역을 사용하며 크기 제한이 맞지 않는 창이 하나라도 있으면 전체 요청을 거절합니다. 같은 배치 재실행은 이미 맞는 창을 복원하지 않습니다. Super+Alt+R은 현재 작업 공간에 표시 중인 스냅 창을 모두 원래 일반 창 위치·크기로 복원합니다(개별 스냅 포함; 최대화만 된 창 및 숨긴 창은 제외). 잠금·단축키 억제·레이어 포커스·grab·전체화면 중에는 동작하지 않으며 기존 창 순서와 포커스를 유지합니다. TOML 액션 `tile-visible`, `tile-main-stack`, `restore-snapped`로 키를 바꿀 수 있습니다. 이것은 명시적으로 요청할 때 배치하는 기능으로 새 창을 자동 추가하는 영구 타일링 트리는 아닙니다.

**상하 절반 스냅:** Super+Alt+Up/Down은 화면 방향과 무관하게 사용 가능 영역의 위·아래 절반에 창을 배치합니다. `snap-top`, `snap-bottom`으로 단축키를 변경할 수 있습니다. 기존 Super+Up 최대화와 Super+Down 일반 창 복원은 유지합니다. 좌우·모서리 배치와 같은 크기 제한·원래 일반 창 복원 정책을 따릅니다. 중첩 실행에서는 호스트가 단축키를 먼저 처리할 수 있습니다.

**모서리 및 드래그 스냅:** Super+Shift+Left/Right는 위쪽 두 모서리, Super+Ctrl+Left/Right는 아래쪽 두 모서리에 배치합니다. `snap-top-left`, `snap-top-right`, `snap-bottom-left`, `snap-bottom-right`로 키를 변경할 수 있습니다. 기존 Super+왼쪽 드래그 또는 앱의 제목 표시줄 이동 요청으로 창을 출력 좌우 끝에 놓으면 반쪽, 네 모서리에 놓으면 4분할합니다. 출력의 끝 24 논리 px 및 모서리 64 논리 px(작은 출력은 축소)를 사용하고 24px 이상 이동한 뒤 마지막 버튼을 놓을 때만 적용합니다. 세로형 출력(높이 > 너비)의 위·아래 중앙은 가로 폭 전체를 쓰는 위·아래 절반으로 배치합니다. 가로형·정사각형 출력에서는 기존 자유 이동을 유지하며 드래그 중 실제 배치 가능 영역을 중립적인 흑백 이중 외곽선과 반투명 내부로 미리 표시합니다. 같은 후보 계산을 드롭에 재사용하고, 잠금·취소·초점 상실·창 숨김·해제 시 즉시 제거합니다. 미리보기는 셸의 상단/오버레이 레이어와 전체화면 창 아래, 일반 창 위에 표시되며 입력을 받지 않습니다. GLES·pixman 공통 렌더 경로를 사용하고 텍스처 할당이나 페이드 애니메이션을 추가하지 않습니다. 자유 이동만 원하면 TOML 최상위에 `drag_snap = false`를 설정할 수 있습니다(키보드 스냅 유지). 배치 크기는 exclusive zone을 뺀 영역을 기준으로 하고 홀수 높이는 아래쪽에 1px 더 배정합니다. 제한에 맞지 않거나 창이 닫히거나 숨겨지면 스냅하지 않습니다. 드래그 전 일반 창의 크기·위치를 복원 기억에 사용하며, 스냅 창의 버퍼가 아직 이전 크기여도 복원 크기를 잃지 않습니다.

**작업 공간 빠른 탐색:** Super+Alt+Page Up/Down으로 이전·다음 번호로 전환하며 Shift를 추가하면 현재 창만 해당 번호로 보냅니다. 첫/마지막 번호에서는 순환하지 않으며 후보가 없으면 앱에 키 입력을 전달합니다. Super+grave(백틱)로 마지막으로 떠난 작업 공간으로 돌아가며 다시 누르면 두 공간을 오갈 수 있습니다. 성공한 모든 공간 전환(프로토콜 요청 포함)이 이 기록을 갱신하며 창 이동이나 실패한 요청은 갱신하지 않습니다. 기록은 세션 안에서만 유지합니다. 액션은 `workspace-previous`, `workspace-next`, `move-to-workspace-previous`, `move-to-workspace-next`, `workspace-last`입니다.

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
