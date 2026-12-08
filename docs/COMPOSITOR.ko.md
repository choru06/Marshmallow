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

### 실행 중 설정 적용

기본 **Super+Shift+R** 또는 `reload-config` 바인딩으로 시작 때 선택한 `--config` 파일
(없으면 기본 경로)을 다시 읽습니다. 읽기와 TOML 파싱은 한 개의 백그라운드 작업에서
처리하며 추가 요청은 마지막 한 개만 보관합니다. 새 요청이 있으면 이전 결과를 적용하지
않고 파일을 다시 읽습니다. 파일 읽기·파싱·XKB 키맵 생성에 실패하거나 파일이 사라지면
현재 설정을 유지합니다. 일반 파일 심볼릭 링크는 지원하고, FIFO·장치·디렉터리와 1 MiB
초과 파일은 거절합니다. 잠금 중 새 요청을 받지 않으며 이미 요청한 결과는 잠금 해제와
눌린 키·포인터·터치 grab 종료를 기다린 뒤 적용합니다.

키보드 배열·반복 설정, 바인딩, 드래그 스냅과 창 작업 공간 제어 설정을 적용합니다.
반복 값만 바뀌면 키맵을 다시 만들지 않습니다. `autostart`는 다음 시작에 사용할 데이터만
바꾸며 프로그램을 다시 실행하지 않습니다. 출력·백엔드 선택은 재시작이 필요합니다.
실제 키맵 교체는 XKB의 Caps Lock·Num Lock·현재 배열 상태를 초기화할 수 있습니다.
적용 결과와 오류는 기존 컴포지터 로그에 남습니다. `repeat_rate` 범위는 0~1000 Hz
(0은 반복 없음), `repeat_delay`는 0~60000 ms이며 NUL이 포함된 XKB 문자열은 거절합니다.

활성화 토큰, 패널 매핑과 리사이즈 응답의 개선·비교 근거·검증 범위는
[입력·상태 품질 개선 기록](COMPOSITOR-INTERACTION-QUALITY.ko.md)을 확인하세요.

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

**실시간 창·작업 공간 한눈에 보기:** Super+Tab으로 전체 세션에 매핑된 창을 탐색합니다(최소 하나). 위쪽 번호 1~9를 클릭·탭하거나 숫자 키로 다른 작업 공간을 미리 둘러볼 수 있습니다. 밝은 테두리/색상은 탐색 중인 번호, 아래 흰색 표시는 실제 활성 작업 공간, 어두운 번호는 빈 공간입니다. 보이는 창을 먼저, 최소화 창을 뒤에 표시하며 금색 하단 표시로 최소화 창을 구분합니다. 실제 활성 작업 공간의 보이는 창은 실시간, 다른 작업 공간 및 최소화 창은 마지막 커밋 버퍼의 미리보기입니다. 창 카드 선택 후 Enter 또는 클릭·탭으로 해당 작업 공간으로 전환하고 필요할 경우 그 창만 복원합니다. 빈 작업 공간은 중앙 화살표 버튼 또는 Enter로 진입합니다. 취소하기 전에는 실제 작업 공간·창 위치·크기·최소화 상태·z-order가 변경되지 않습니다. 가로 화면은 최대 3열, 세로 화면은 최대 2열, 페이지당 최대 6개입니다. Tab/Shift+Tab으로 순차 선택, 방향키는 카드의 실제 행·열 방향으로 이동, Page Up/Down이나 아래 화살표 버튼으로 페이지 이동, 아래 페이지 표시 영역을 클릭하여 원하는 페이지로 직접 이동(여러 페이지에서 현재 위치와 전체 페이지 수 표시), Escape·빈 배경·Super+Tab으로 취소합니다. 카드를 마우스 또는 한 손가락으로 위쪽 다른 작업 공간 번호에 끌어 놓거나 Shift+1~9를 누르면 선택된 창만 그 작업 공간으로 이동합니다. 12 논리 픽셀 이상 드래그하면 원본 카드와 유효한 대상 번호를 민트색으로 표시하고 실제 창 미리보기(최대 220×148 논리 픽셀)가 손가락/마우스를 따라다닙니다. 원래 카드에는 자리 표시자만 남겨 동일한 표면을 중복 렌더링하지 않습니다. 놓기 전에는 이동하지 않습니다. 이동하면 Overview를 닫고 실제 활성 작업 공간은 유지합니다. 최소화 창의 최소화 상태와 다른 창의 상태를 보존하고 같은 번호·빈 배경·다른 카드 위 드롭 및 취소/혼합 입력은 무시합니다. 외부 클라이언트 제어 설정과 별개의 로컬 사용자 조작입니다. 창 카드 아래에 실제 제목(제목이 없으면 앱 ID)을 표시합니다. 검색창 또는 Ctrl+F, / 키를 누르면 모든 작업 공간에서 제목·앱 ID를 대소문자 구분 없이 검색하며 공백으로 나눈 모든 검색어가 일치해야 합니다. 검색 결과 카드에는 작업 공간 번호도 표시합니다. Enter로 선택 창 활성화, Backspace로 마지막 문자 삭제, Ctrl+Backspace로 검색어 삭제, Esc로 검색 종료(한 번 더 누르면 Overview 닫기). 검색 중 숫자는 입력 문자이며 Ctrl+Shift+1~9로 선택 창을 이동할 수 있고, 작업 공간 탭으로 탐색 모드로 복귀합니다. 검색 밖에서는 정확히 Shift+숫자, 검색 중에는 정확히 Ctrl+Shift+숫자만 창 이동을 허용합니다. Alt/Super 등 추가 수정 키가 붙은 조합 및 Ctrl/Alt+Enter로는 창을 활성화하거나 이동하지 않습니다. 나눔스퀘어라운드 글꼴로 한글·라틴 문자를 표시하되 IME/복합 문자 shaping은 지원하지 않습니다. 720×480 이상 논리 출력에서는 위쪽 작업 공간 번호가 배치 미니맵으로 확장됩니다. 현재 공간의 실제 창 위치·크기와 다른 공간의 마지막 저장 위치를 화면 비율에 맞춘 도형으로 표시하고, 선택된 창은 분홍색, 최소화 창은 별도 금색 막대로 표시합니다. 미니맵 전체가 클릭·드롭 대상으로 작동하며 공간당 앞쪽 최대 12개 창의 도형만 그립니다(창 텍스처를 중복 렌더링하지 않음). 작은 출력은 기존 번호 탭으로 자동 복귀합니다. 창 카드 우측 상단의 최소화/복원 버튼(−/□) 또는 Ctrl+M으로 선택 창의 최소화 상태를 전환합니다. Overview를 닫지 않고 기존 검색어·탐색 공간·선택 창을 유지하며, 다른 작업 공간을 활성화하지 않습니다. 닫기(X) 또는 Ctrl+Q는 첫 입력에서 빨간 확인 상태만 표시하고 4초 안에 같은 창의 두 번째 입력에서만 정상 xdg_toplevel.close 요청을 전송한 뒤 Overview를 닫습니다. 4초가 지나면 유휴 상태에서도 확인 표시가 자동 해제되며 다시 두 번 조작해야 합니다. Escape 또는 다른 카드·탐색·검색·메타데이터 변경으로 확인을 취소합니다. 앱의 저장 확인을 우회하거나 프로세스를 종료하지 않습니다. 작은 카드(104×88 미만)에서는 버튼을 숨기고 닫기 확인을 비활성화합니다. Overview 첫 진입 때 현재 작업 공간의 실제 창 위치·크기에서 카드 안의 최종 미리보기까지 180ms 동안 이동·축소합니다. Escape/다시 토글 또는 창 선택 시 표시된 카드 중 실제로 보이는 창은 현재 데스크톱 위치까지 역방향으로 이동합니다. 다른 공간의 선택 창은 해당 공간 전환 후 실제 배치로 이동합니다. 이는 렌더링 좌표 변환일 뿐 창 배치·configure를 바꾸지 않습니다. 진입·종료 시 하위 표면/팝업의 클리핑 경계도 출력과 카드 사이에서 함께 보간하며, 중간에 종료하면 현재 경계부터 역방향으로 전환합니다. 분수 배율에서는 실제 데스크톱의 루트 표면 위치와 전환 시작/종료 위치의 반올림을 맞춥니다. 새 키/버튼/터치·스크롤 입력, 잠금, 레이어 포커스, 출력 또는 창 목록 변경 시 종료 전환을 즉시 완료합니다. 모션 설정을 끄면 두 전환 모두 즉시 처리됩니다. 전환 중에는 실제 배경 레이어를 유지하고 어두운 보라색 디밍과 카드 UI(번호·제목·버튼·검색창)의 투명도를 함께 보간합니다. 페이지 밖의 현재 공간 창과 패널은 진입 중 페이드아웃, 종료 중 페이드인합니다. 종료 화면은 이전 카드의 도형·텍스트만 재사용하며 숨겨진 클라이언트 화면을 재렌더링하지 않습니다. 안정 상태에서는 배경을 88% 어둡게 유지합니다. 전체 화면의 오프스크린 복제 없이 개별 렌더 요소를 알파 합성하므로 중첩 UI의 정확한 그룹 크로스페이드는 아닙니다. Overview 카드·작업 공간 탭·검색창·관리 버튼·페이지 버튼에 안티앨리어싱 라운딩을 적용합니다. 카드와 드래그 미리보기에는 부드러운 외곽 그림자와 선택 상태별 얇은 테두리를 표시합니다. 장식만 최대 512×512의 작은 premultiplied 텍스처로 고정 32슬롯(슬롯당 최근 2개 상태)에 캐시하므로 포인터 이동이나 투명도 변화 때 재생성하지 않으며, GLES/Pixman 공통 경로에서 import 실패 시 기존 솔리드 렌더링으로 대체합니다. 실제 클라이언트 표면에 라운딩 마스크를 적용하거나 배경을 실시간 블러하는 기능은 아닙니다. 검색 중에는 결과 수를 검색어와 별도로 표시하고 검색창 우측 X로 검색어만 지울 수 있습니다(작은 출력은 Ctrl+Backspace). 결과가 없으면 명시적 안내를 표시합니다. 안정된 Overview에서 페이지 밖의 현재 공간 창과 가려진 패널에는 기본 1초 throttle을 강제 적용하여 기존 primary output 기록 때문에 불필요하게 렌더링하지 않도록 합니다. 실제 미리보기와 전환 중 보이는 표면은 기존 frame callback을 유지합니다. 유휴 상태의 Overview 또는 잠금 중에는 250ms 주기의 경량 callback 검사로 가려진 창의 대기 중인 frame 요청을 처리합니다(기존 1초 throttle 적용, 추가 화면 렌더링 없음). 잠금 프레임 렌더링 실패 시 잠금 완료 응답을 보내지 않고 재시도합니다. 잠금 화면 위로 이전 앱의 커서/드래그 아이콘이 표시되지 않으며 현재 잠금 클라이언트의 커서만 허용합니다. 창 확정/이동 및 빈 작업 공간 진입은 최종 배치가 확정될 때까지 실제 키보드/포인터 포커스를 비워 두어 이전 창이나 전환 중의 다른 창에 불필요한 enter 이벤트를 보내지 않습니다. 호스트 포커스 상실 시 합성 release한 키만 늦은 release 필터의 대상으로 기록합니다. 같은 키의 새 press는 기록을 지우고 정상 전달하며, 일반 release마다 전체 pressed-key set을 복제하지 않습니다. Overview는 앱의 숨김/사용자 정의 커서 대신 자체 커서를 사용합니다. 창 카드 위에서는 Grab, 드래그 중 Grabbing, 검색 중 검색창에는 Text, 버튼·작업 공간 탭에는 Pointer, 빈 배경에는 Default를 표시하며 종료 시 일반 앱 커서 정책을 복원합니다. Overview에서 작업 공간 탭 위의 휠/가로 스크롤은 인접 공간을 탐색(실제 전환하지 않음)하고, 카드 영역의 세로 휠은 여러 페이지일 때 페이지를, 한 페이지일 때 선택 창을 이동합니다. Enter 또는 클릭으로만 활성화합니다. 검색창·관리 버튼 및 드래그 중에는 스크롤을 소비하되 탐색하지 않습니다. 휠 v120 또는 연속 스크롤 누적량에 따라 단계 이동하며, 방향/영역/입력 방식 변경·350ms 이상 간격·새 키/누름 시 누적을 초기화합니다. 방향키 탐색은 현재 페이지의 실제 카드 배치를 우선하고, 페이지 끝에서는 인접 페이지의 가까운 행/열로 이어집니다. 첫·마지막 페이지에서 순환하지 않으며 실제 작업 공간을 전환하지 않습니다. 미니맵 탭 사이 여백도 스크롤에 대해서는 연속된 탐색 영역이지만 클릭/드롭 영역은 기존 탭 안으로 제한됩니다. Overview가 열린 동안 일반 앱 창이 매핑·언매핑·종료되면 창 목록을 즉시 갱신합니다. 기존 검색어와 탐색 중인 작업 공간, 살아 있는 선택 창의 identity를 유지하며 선택 창이 사라지면 남은 결과로 선택을 보정합니다. 이전 클릭·드래그 및 종료 확인은 무효화합니다. 마지막 창이 사라지거나 잠금/레이어 포커스/실제 작업 공간 변경이 발생하면 기존 취소 정책을 유지합니다. 기존 Alt+Tab은 유지합니다. 잠금·레이어 포커스·입력 grab·단축키 억제·창 목록/상태/작업 공간 변경 시 취소합니다. 모달 동안 실제 클라이언트 키보드 포커스를 제거하고 입력 release를 소비합니다. `toggle-overview`로 키 재지정 가능. 진입·페이지·작업 공간 탐색 시 썸네일이 180ms 동안 자연스럽게 확대됩니다. 카드의 입력 영역은 고정되고 애니메이션이 끝나면 추가 프레임 요청을 멈춥니다. 모션을 줄이려면 `overview_animations = false`를 설정합니다. 현재 Overview는 단일 출력에서 동작합니다. 앱 아이콘과 실제 다중 출력·터치 장치 검증은 후속 작업입니다.

**상하 절반 스냅:** Super+Alt+Up/Down은 화면 방향과 무관하게 사용 가능 영역의 위·아래 절반에 창을 배치합니다. `snap-top`, `snap-bottom`으로 단축키를 변경할 수 있습니다. 기존 Super+Up 최대화와 Super+Down 일반 창 복원은 유지합니다. 좌우·모서리 배치와 같은 크기 제한·원래 일반 창 복원 정책을 따릅니다. 중첩 실행에서는 호스트가 단축키를 먼저 처리할 수 있습니다.

**모서리 및 드래그 스냅:** Super+Shift+Left/Right는 위쪽 두 모서리, Super+Ctrl+Left/Right는 아래쪽 두 모서리에 배치합니다. `snap-top-left`, `snap-top-right`, `snap-bottom-left`, `snap-bottom-right`로 키를 변경할 수 있습니다. 기존 Super+왼쪽 드래그 또는 앱의 제목 표시줄 이동 요청으로 창을 출력 좌우 끝에 놓으면 반쪽, 네 모서리에 놓으면 4분할합니다. 출력의 끝 24 논리 px 및 모서리 64 논리 px(작은 출력은 축소)를 사용하고 24px 이상 이동한 뒤 마지막 버튼을 놓을 때만 적용합니다. 세로형 출력(높이 > 너비)의 위·아래 중앙은 가로 폭 전체를 쓰는 위·아래 절반으로 배치합니다. 가로형·정사각형 출력에서는 기존 자유 이동을 유지하며 드래그 중 실제 배치 가능 영역을 중립적인 흑백 이중 외곽선과 반투명 내부로 미리 표시합니다. 같은 후보 계산을 드롭에 재사용하고, 잠금·취소·초점 상실·창 숨김·해제 시 즉시 제거합니다. 미리보기는 셸의 상단/오버레이 레이어와 전체화면 창 아래, 일반 창 위에 표시되며 입력을 받지 않습니다. GLES·pixman 공통 렌더 경로를 사용하고 텍스처 할당이나 페이드 애니메이션을 추가하지 않습니다. 자유 이동만 원하면 TOML 최상위에 `drag_snap = false`를 설정할 수 있습니다(키보드 스냅 유지). 배치 크기는 exclusive zone을 뺀 영역을 기준으로 하고 홀수 높이는 아래쪽에 1px 더 배정합니다. 제한에 맞지 않거나 창이 닫히거나 숨겨지면 스냅하지 않습니다. 드래그 전 일반 창의 크기·위치를 복원 기억에 사용하며, 스냅 창의 버퍼가 아직 이전 크기여도 복원 크기를 잃지 않습니다.

**작업 공간:** Super+1~9는 번호별 작업 공간으로 전환하고 Super+Shift+1~9는 선택된 창만 이동합니다(현재 작업 공간 유지). 번호를 처음 선택하면 빈 작업 공간으로 사용할 수 있고 새 창은 현재 작업 공간에 열립니다. Alt+Tab, 최소화 복원, Super+D는 작업 공간별로 독립 동작합니다. 잠금·단축키 억제·활성 포인터/키보드 grab 중에는 전환/이동하지 않습니다. 기존 활성화 토큰 정책을 통과한 창 활성화는 필요할 때 해당 작업 공간으로 이동합니다. 설정 액션은 `workspace-1`~`workspace-9`, `move-to-workspace-1`~`move-to-workspace-9`입니다. 0단계는 단일 출력, 세션 내 9개 번호형 작업 공간만 지원하며 표준 `ext-workspace-v1` 프로토콜로 9개 번호와 현재 활성 작업 공간을 이벤트로 제공합니다. 셸의 상단바 왼쪽 칩에 현재 번호를 표시하고 눌러 기존 창 찾기에서 전환할 수 있습니다. 활성화는 manager.commit에서 기존 잠금·grab·단축키 억제 정책을 적용하며 요청 접수와 실제 활성 상태를 구분합니다. 창별 소속은 별도 `marshmallow_window_workspace_manager_v1` 확장이 foreign-toplevel 고유 식별자로 연결합니다. 완전한 소속 스냅샷에 한해 창 찾기 필터가 활성화됩니다. 창별 소속 확장은 native 세션과 같은 보안 컨텍스트 필터를 사용합니다. 격리된 클라이언트의 창도 로컬 Overview에 표시되며, 소속 확장은 보안 컨텍스트가 없는 클라이언트에만 공개합니다. 이 클라이언트의 창 이동 요청은 `workspace_window_control = true`로 명시적으로 허용할 수 있으며 기본값은 false입니다. 소스 작업 공간을 다시 검증하고 최소화 상태를 보존하며 요청 후 관찰된 상태만 반영합니다. 동적 생성·삭제·세션 복원은 후속 단계입니다. 중첩 실행에서는 호스트 컴포지터가 Super 또는 Alt+Tab 조합을 먼저 가져갈 수 있습니다. 설정이 잘못되면 경고를 남기고 기본값으로 시작합니다.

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


## 자유 창 위치 정렬 (크기 유지)

**Super+Ctrl+C**는 현재 포커스된 일반 창을 독·상단바의 exclusive zone을 제외한 사용 가능 영역의 중앙으로 옮깁니다. 크기를 바꾸는 기존 스냅과 달리 클라이언트에 크기 configure를 보내지 않습니다. 양쪽 축 중 창이 영역보다 큰 축은 왼쪽/위쪽에 맞춰 제목줄에 접근할 수 있도록 합니다. 중앙의 홀수 여백은 오른쪽/아래쪽에 1px 더 남깁니다.

추가 단축키는 `place-floating-top-left`, `place-floating-top`, `place-floating-top-right`, `place-floating-left`, `place-floating-center`, `place-floating-right`, `place-floating-bottom-left`, `place-floating-bottom`, `place-floating-bottom-right` 중 하나를 `[[binding]]`에 지정하면 됩니다. 중앙 이외의 기본 키는 기존 사용자 및 타일링 단축키와의 충돌을 피하기 위해 지정하지 않습니다. 잠금, 단축키 억제, 입력 grab, 레이어 포커스, 숨김, 스냅·최대화·전체화면 상태에서는 적용하지 않습니다. 스냅 창은 먼저 기존 일반 창 복원 동작으로 복원합니다. 0단계 단일 출력만 대상으로 합니다. 키보드 중심 배치와 터치 중심 사용을 함께 발전시킬 기준은 [OS 경험 통합 계획](DESKTOP-EXPERIENCE.ko.md)을 참고하세요.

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

각 영역의 좌표 배열에는 독·패널을 뺀 사용 가능 영역에 대한 왼쪽·위·오른쪽·아래 **끝점** 네 개가 필요합니다. 끝점의 범위는 0~10000이며 7000은 70%입니다. 인접 영역은 같은 끝점을 공유하면 홀수 논리 픽셀에서도 틈이나 중복이 생기지 않습니다. 영역끼리 겹치거나 여백을 남기는 설계도 허용합니다. 최대 32개 영역, 이름은 소문자 ASCII·숫자·하이픈·밑줄 1~32자입니다. 존재하지 않는 이름과 잘못된 영역은 설정 오류입니다.

기존 스냅 경로를 사용하므로 같은 영역의 단축키를 다시 누르거나 Super+Down으로 일반 창을 복원합니다(이름이 달라도 좌표가 같으면 같은 영역으로 판단). 기존 절반·사분면 스냅과 전환해도 최초 자유 창의 위치·크기를 유지합니다. 화면 크기나 패널 영역이 바뀌면 재계산하고, 영역이 너무 작거나 앱의 크기 힌트에 맞지 않으면 배치를 거부하거나 일반 창으로 복원합니다. 잠금·단축키 억제·입력 grab·전체화면 제한은 기존 스냅과 같습니다. 단일 출력에서 단축키와 아래의 Shift 드래그로 사용자 정의 영역을 선택할 수 있습니다.


### Shift 드래그로 사용자 정의 영역 선택

설정 파일의 **최상위**(다른 TOML 테이블보다 앞)에 `drag_snap_zones = true`를 지정하고 하나 이상의 `[snap_zones]` 영역을 정의하면, 창 이동 중 Shift만 누른 상태에서 포인터가 가리키는 영역을 기존 스냅 미리보기로 표시합니다. Shift를 누르거나 떼면 포인터가 정지한 상태에서도 미리보기가 바뀝니다. Shift를 누른 채 마지막 마우스 버튼을 놓으면 표시한 영역으로 스냅합니다. Shift를 먼저 떼면 기존 가장자리 스냅으로 돌아갑니다. Ctrl·Alt·Super를 함께 누른 경우도 일반 스냅 모드입니다. 기본값은 꺼짐이며 `drag_snap = false`는 두 모드 모두 끕니다.

최소 24 논리 픽셀 이동 후에만 후보가 생깁니다. 패널·독이나 영역 사이 빈 곳, 크기 제약이 맞지 않는 영역에서는 일반 창으로 남으며 다른 영역/가장자리로 자동 대체하지 않습니다. 영역이 겹치면 화면에서 가장 작은 사각형, 같은 면적이면 이름의 사전순이 우선합니다. 인접 영역의 공유 경계는 오른쪽/아래쪽 영역에 속합니다(반열린 구간). 미리보기와 최종 드롭은 같은 후보 함수와 기존 복원 경로를 사용합니다. 잠금·포커스 상실·이동 취소로 미리보기를 제거하며 단축키 억제 중에는 사용자 정의 영역을 선택하지 않습니다. 현재는 단일 논리 출력에서 마우스 이동 grab으로 배치합니다.


### 작업 목적별 배치 프리셋

빠른 도구 → 창 배치에서 **3D 작업·개발·일상** 세 슬롯과 기본 예시를 사용할 수 있습니다. **기본 예시로 초안 교체**를 선택하면 각각 70:30 작업/도구/참고 배치, 60:40 편집기/브라우저/터미널 배치, 50:50 좌우 배치를 불러옵니다. 현재 초안을 슬롯에 복사하거나 기존 슬롯을 명시적으로 덮어쓸 수 있습니다. 저장한 슬롯을 불러오면 초안이 바뀝니다. 활성 배치에 적용하려면 초안을 확인하고 **프로필 저장**을 선택하세요. 실행 중인 자체 컴포지터가 다음 안전한 시점에 적용합니다.

슬롯은 기존 활성 TOML과 별도의 `marshmallow-snap-zones-{creative,development,everyday}.toml` 파일에 저장되며, 이전 단일 프로필 파일은 마이그레이션 없이 그대로 사용합니다. 다른 편집기가 먼저 저장하면 덮어쓰기가 거부됩니다. **슬롯 상태 새로고침**이나 해당 슬롯 불러오기로 최신 상태를 확인할 수 있습니다. 오류가 있는 슬롯은 자동으로 초기화하지 않고 나머지 슬롯과 활성 배치는 계속 사용할 수 있습니다. 빈 영역 목록도 슬롯에 저장할 수 있습니다. 수동 설정 우선순위와 명시적 `--config` 격리는 이전과 같습니다.


### 그래픽 영역 편집기 (빠른 도구 → 창 배치)

영역 그리기에서 미리보기 위에 사각형을 그리거나 영역 추가로 기본 영역을 생성한 뒤, 이름 및 좌·상·우·하 끝점을 퍼센트(소수 둘째 자리까지)로 편집합니다. 영역 수정/삭제 후 프로필 저장을 선택하면 `$XDG_CONFIG_HOME/marshmallow-snap-zones.toml`(기본 `~/.config`)에 전용 프로필을 원자적으로 저장합니다. 다른 편집기에서 먼저 저장한 경우 기존 파일을 덮어쓰지 않습니다. 다시 읽기는 현재 초안을 버립니다. 기본 설정 경로로 실행하는 자체 컴포지터가 시작 시 및 실행 중 프로필을 읽습니다. 별도 `--config` 경로와 비어 있지 않은 `[snap_zones]`가 있는 수동 설정에서는 프로필을 읽지 않으며 `drag_snap=false`도 유지됩니다. 프로필은 Shift 드래그용이며 키보드 단축키는 기존 수동 설정에서 정의합니다. 현재 실행 중인 컴포지터를 자동 종료하거나 재시작하지 않습니다.


### 실행 중 활성 배치 변경

기본 설정 경로에서 유효한 설정이나 기본값을 사용하고 본체 TOML에 수동 영역이 없으면, 시작할 때 유효한 편집기 프로필을 불러온 뒤 클라이언트 연결을 받습니다. `drag_snap`이 켜져 있으면 백그라운드 스레드가 약 1초 간격으로 최대 8 KiB의 활성 파일을 확인합니다. 이벤트 루프는 파일 I/O 없이 최신 관측값을 처리합니다. 저장 슬롯 파일은 관찰하지 않습니다. 세션 잠금, 포인터·키보드·터치 grab 또는 활성 창 이동 중에는 적용을 미루고, 새로 관측한 파일이 대기 중인 변경을 대체합니다. 잘못된 파일은 마지막 정상 배치를 유지합니다. 파일을 삭제하거나 유효한 빈 프로필을 저장하면 편집기 영역을 해제하고 본체 TOML의 `drag_snap_zones` 값을 복원합니다. 진행 중인 드래그는 시작한 규칙으로 끝나며, 다음 드래그부터 적용할 수 있습니다.

`Super+Shift+R`로 전체 설정을 재적용하면 새 본체 TOML의 수동 영역과 `--config` 지정 여부에 따라 같은 백그라운드 작업에서 편집기 프로필을 함께 검증합니다. 재적용 요청이 진행되는 동안 주기적 관측값 반영을 미룹니다. 설정, 프로필 또는 키맵 검증에 실패하면 현재 설정과 기존 감시를 유지하며, 그때까지 관측한 값은 폐기해 다음 주기의 새 읽기부터 반영합니다. 재적용이 성공하면 이전 감시를 종료합니다. 적용된 설정에 수동 영역이 없고 `drag_snap`이 켜져 있으면 기본 설정 경로에서 새 감시를 시작합니다.


### 스냅 어시스트: 빈 영역 추천과 선택 배치

창을 스냅한 뒤 **Super+Alt+A**로 추천을 시작하거나 다음 후보로 순환합니다. 주황색 윤곽은 이동할 자유 창의 현재 위치, 흰색 윤곽은 대상 영역입니다. **Super+Alt+Enter**로 승인하면 선택한 창만 스냅하고 키보드 포커스를 옮기며, **Super+Alt+Esc** 또는 카드 밖 클릭으로 취소합니다. `auto_snap_assist = true`(최상위 설정, 기본 false)는 성공한 스냅 직후 추천을 표시합니다. 자동 이동은 하지 않습니다. `snap-assist-next`, `snap-assist-accept`, `snap-assist-cancel` 액션으로 키를 변경할 수 있습니다.

현재 작업 공간의 비최소화 자유 창만 후보입니다. 이미 스냅된 창의 요청 영역과 겹치는 영역은 제외하며, 자유 창의 일시적인 겹침은 예약으로 보지 않습니다. 대상은 현재 스냅 종류의 반대 절반·다른 사분면 또는 현재 사용자 정의 프로필 영역입니다. 큰 영역 우선, 같은 영역에서는 위쪽 z-order부터 추천하며 최대 32개 후보 창을 검사합니다. 크기 제한에 맞지 않는 후보는 제외합니다. 변경된 포커스·영역·창 위치·크기 제한·잠금·grab에서는 추천을 무효화하고 승인 직전 다시 검증합니다. 기존 창은 이동시키지 않고 승인한 창의 최초 자유 위치를 유지합니다. 단일 출력에서 키보드 윤곽 미리보기와 아래의 카드 선택을 사용할 수 있습니다.


### 스냅 어시스트 창 썸네일 선택

추천 영역 안에 현재 페이지의 실제 Wayland 창 내용을 비율 유지 축소한 카드(최대 6개)를 표시합니다. 카드가 작으면 열·행 수가 줄어들며 96×80 논리 픽셀 미만에서는 기존 윤곽 및 키보드 선택만 유지합니다. 주황색 강조는 현재 키보드 후보이며 Super+Alt+A로 다음 후보/페이지/영역을 순환할 수 있습니다. 수정 키를 누르지 않고 마우스 왼쪽 클릭을 하거나 단일 터치 탭을 카드 안에서 완료하면 해당 창을 배치합니다. 카드 밖 이동, 복수 접점, 다른 버튼, 잠금·포커스 상실·후보 무효화는 선택을 취소합니다. 일반 앱에는 카드 선택 press/release를 전달하지 않습니다. 상위 shell layer의 입력은 우선합니다. 썸네일은 기존 surface buffer를 재사용하며 별도 화면 캡처 파일, IPC, 썸네일 텍스처 캐시는 만들지 않습니다. 실제 창과 썸네일의 렌더 ID를 분리하고 대상 카드 경계로 클리핑합니다. 카드마다 표면 요소를 48개까지 그립니다. 현재 단일 출력에서 창 내용으로 식별하는 방식이며 제목·검색·접근성 UI와 실제 기기 입력 검증은 후속 범위입니다.

## 앱별 초기 작업 공간 규칙

KWin의 창 규칙과 같은 작업 환경 분리를 위해 `compositor.toml`에 선택적으로 `[app_workspaces]`를 추가할 수 있습니다. 예시는 다음과 같습니다.

```toml
[app_workspaces]
"blender" = 3
"org.example.Editor" = 2
```

키는 실제 클라이언트가 제공한 `xdg_toplevel.app_id`와 대소문자를 포함해 정확하게 일치해야 합니다(표시 제목·실행 파일 이름과 다를 수 있음). 값은 1~9이며, 최대 128개 규칙·각 ID 최대 256 UTF-8 바이트입니다. 잘못된 값·중복·빈 ID는 기존 설정 파서의 오류 처리 경로를 따릅니다. 기본 설정에는 규칙이 없습니다.

첫 버퍼 매핑 시에만 적용하고, 다른 작업 공간으로 지정된 창은 현재 화면에 한 프레임도 매핑하지 않으며 작업 공간이나 키보드 포커스를 자동 전환하지 않습니다. 규칙을 활성화한 경우 부모가 지정된 대화상자는 부모의 작업 공간을 우선합니다(부모가 매핑되지 않았으면 현재 작업 공간). 이후 app ID 변경은 기존 창을 이동시키지 않습니다. 창을 사용자가 옮기는 기존 기능 및 활성화 정책은 그대로 유지합니다. 창이 실제로 unmap되고 다시 매핑되면 새 매핑으로 간주합니다. 이 규칙은 배치 힌트일 뿐 보안 권한이나 앱 신원을 인증하지 않습니다. 외부 창 이동 권한을 활성화하지 않습니다. 현재 단일 출력 0단계 기능이며 이후 자동 타일링/멀티 출력 브랜치와 통합 검증해야 합니다.

Overview의 실제 중첩 입력 경로는 CI의 `nested-overview` 작업에서 격리된 Xvfb/XTEST와 Mesa 소프트웨어 GLES로 검증합니다. 일반 `cargo test`에서는 이 테스트를 건너뛰며, 개인 데스크톱에서 입력을 주입하지 않습니다. 호스트 포커스 상실 시 XKB 눌림 상태를 해제하고 Overview가 소비한 마우스/터치의 지연 release를 폐기합니다. 검색 중 제목·앱 ID 변경으로 결과가 바뀌어도 동일한 선택 창을 유지하고, 사라지면 가장 가까운 남은 결과를 선택합니다. 제목만 변경되어 결과가 그대로이면 드래그를 유지하고 전체 결과 목록을 복제하지 않습니다. 검색 결과가 바뀌면 이전 누름·드래그·스크롤 누적·닫기 확인을 취소합니다.

Snap Assist에서 카드가 눌린 채 Overview를 열면 추천과 카드 선택을 취소하고, 이미 누른 버튼이나 접점의 해제를 소비합니다. Overview를 닫은 뒤 첫 데스크톱 클릭은 정상적으로 전달됩니다. 실제 중첩 창에서 이 전환과 이후 Snap Assist 재실행을 `compositor/tests/winit-snap-cards.sh`로 검증합니다.

잠금 회귀는 실제 Wayland 잠금 클라이언트와 Pixman 캡처로 검증합니다. Overview 진입·종료 중 잠금을 요청하면 잠금 확인 전에는 검은 프레임, 잠금 표면이 매핑된 뒤에는 그 표면만 보입니다. 잠금 해제 뒤에는 원래 창에 키보드 포커스가 돌아갑니다. 출력 변경 회귀는 누른 상태에서 분수 배율로 재배치한 뒤 클릭의 release가 뒤쪽 창에 전달되지 않는지 확인합니다. Xvfb의 별도 winit 시험은 실제 중첩 창을 1280×800에서 900×600으로 바꿔 출력 크기 공지, Overview 닫기와 재진입, 작업 공간·창 소속 보존을 확인합니다.

Overview 카드의 이동·활성화·최소화는 기존 로컬 창 관리 경로를 사용합니다. Ctrl+Q 또는 카드 닫기는 같은 창에 두 번 확인한 뒤 정상 `xdg_toplevel.close`를 보냅니다. native 세션의 외부 창 제어는 해당 프로토콜의 권한과 옵션을 따릅니다. native의 출력별 배치·물리 핫플러그 정책은 단일 출력 Overview를 native에 통합할 때 별도로 확인해야 합니다.

## 신규 창의 스마트 배치

독립 컴포지터에서 새 일반 창을 열면 기본적으로 현재 작업 공간의 실제 창 크기와 위치를
비교해 빈 공간을 우선 사용합니다. 첫 창이나 중앙이 비어 있을 때는 종전처럼 중앙에 열립니다.
예를 들어 Blender 옆에 이미지 참고 자료나 파일 창을 열 때 공간이 충분하면 기존 창을
가리지 않는 위치를 선택합니다. 공간이 부족하면 각 기존 창의 가려지는 논리 면적 합을
최소화하고, 동률이면 기존 창의 상단 48 논리 px를 더 많이 보존하는 후보를 선택합니다.
실제 제목 표시줄의 위치를 읽는 기능은 아니며, 같은 면적·상단 가림·중복 시작점이면
중앙에 가까운 위치를 선호합니다.

- 상단바·독 등 예약 영역을 피하며, 화면보다 큰 창은 해당 축의 시작 가장자리에 맞춥니다.
  앱의 크기를 강제로 변경하거나 이미 열려 있는 창을 이동하지 않습니다.
- 부모가 지정된 xdg-toplevel 대화상자는 같은 작업 공간의 최소화되지 않은 부모 창에서
  화면에 보이는 부분을 기준으로 중앙에 엽니다. 부모가 없거나 보이지 않으면 일반 스마트 배치를 사용합니다.
- 최소화된 창과 다른 작업 공간의 창은 장애물로 취급하지 않습니다. 앱별 초기 작업 공간 규칙이
  지정한 경우 해당 공간에 기록된 위치를 사용하며, 기존 활성 작업 공간은 전환하지 않습니다.
  최대화·전체화면·사용자가 복원한 창의 정책은 변경하지 않습니다.
- 지연이 창 수에 비례해 무제한 증가하지 않도록 해당 작업 공간의 상위 최대 32개 창을 비교합니다.
  후보는 중앙, 사용 가능 영역의 경계, 기존 창 경계에서 만들며 임의 픽셀 전수 탐색은 하지 않습니다.
  따라서 32개를 초과하는 경우 모든 창에 대한 최적 배치를 보장하지 않습니다.

기존 중앙·계단식 배치를 선호하면 compositor.toml의 최상위에 다음 설정을 추가합니다.

```toml
smart_placement = false
```


Super+Shift+R로 설정을 다시 읽을 수 있으며 새로 매핑되는 창부터 적용합니다.
이 기능은 단일 출력의 일반 창 초기 배치 정책이며, 자동 타일링·스냅 그룹·다중 출력의
후속 PR을 대체하지 않습니다. 순수 기하 검증과 실제 xdg-shell 매핑 fixture 테스트를 추가했습니다.
실기기에서의 체감 및 CI 통과 여부는 PR의 검증 상태를 확인해야 합니다.

## 방향 기반 창 포커스 전환

여러 창을 나란히 사용하는 독립 세션에서는 Alt+Tab 순환 대신 **Super+Alt+H/J/K/L**
로 실제 화면의 왼쪽/아래/위/오른쪽 창으로 바로 전환할 수 있습니다. 창의 크기와
좌표, 작업 공간은 바꾸지 않고 기존 활성화 경로로 선택 창을 위로 올립니다.
같은 행이나 열의 후보를 먼저 선택하고, 창 사이 거리와 중심 거리로 동률을
해결합니다. 동일 점수는 위에 쌓인 창이 우선이며 같은 중심 좌표의 창은
Alt+Tab으로 선택합니다. 화면 밖으로 완전히 나간 창, 최소화 창, 다른 작업 공간은
대상에서 제외합니다. 화면 일부에 보이는 창의 범위는 출력 경계로 잘라 계산합니다.
실제 가려진 픽셀까지 검사하는 것은 아니며 겹친 일반 창도 선택할 수 있습니다.

잠금·입력 grab·단축키 억제·레이어 포커스·Overview·최상단 전체화면 창에서는
동작하지 않습니다. 대상이 없으면 반대편으로 순환하지 않고 키를 클라이언트에
전달합니다(Overview의 기존 모달 입력 처리는 그대로). 성공한 단축키는 press와
release를 모두 소비하고 키를 누른 채로 반복 이동하지 않습니다.

다른 키를 선호하면 기존 `[[binding]]` 설정 방식으로 `focus-left`, `focus-down`,
`focus-up`, `focus-right`를 지정할 수 있습니다. 예를 들어:

```toml
[[binding]]
keys = "Super+Alt+Shift+Left"
action = "focus-left"
```

사용자 설정은 같은 키의 기본값을 덮어쓰며 `default_bindings = false`로 기본
단축키를 끌 수 있습니다. 단일 출력 0단계의 실제 좌표 기반 동작입니다.

## 중첩 세션의 호스트 포커스 복구

호스트 창이 포커스를 잃으면 현재 눌린 키와 마우스 버튼을 추적한 기록을
사용해 중첩 seat의 입력을 정리합니다. 일반 앱의 버튼 누름은 정상적인
release로 마무리하고, Overview나 Snap Assist에서 진행 중인 선택은 취소해
호스트 전환을 의도하지 않은 창 선택으로 처리하지 않습니다. 창 이동 중의
edge-drop 미리보기는 해제되며 포커스 상실만으로 스냅이 적용되지 않습니다.
일반 크기 조절은 기존 마지막 크기 configure 경로를 유지합니다.

터치 스트림은 장치 취소와 동일하게 종료해 손가락을 호스트 밖에서 떼더라도
다음 터치가 막히지 않도록 합니다. 뒤늦게 도착한 키/버튼 release와 중복
press는 호스트 추적 단계에서 걸러냅니다. 이 동작은 winit 중첩 백엔드의
포커스 상실 처리이며 호스트 자체의 입력 장치 정책을 변경하지 않습니다.

## 키보드 창 정밀 조작

마우스 없이 일반 떠 있는 창을 이동하고 크기를 조절할 수 있습니다.
기존 Super+Ctrl+C 중앙 정렬, 스냅 및 작업 공간 키는 그대로 유지됩니다.

| 단축키 | 동작 |
| --- | --- |
| Super+Shift+H/J/K/L | 왼쪽/아래/위/오른쪽으로 32 논리 px 이동 |
| Super+Ctrl+Shift+H/J/K/L | 같은 방향으로 8 논리 px 미세 이동 |
| Super+Ctrl+1/2/3 | 사용 가능 영역의 가로·세로 각각 50/75/90% 크기 요청 |
| Super+Ctrl+W | 가로 맞춤 |
| Super+Ctrl+H | 세로 맞춤 |

이동은 해당 축만 변경하며 일반 크기의 창은 패널·도크를 제외한 작업 영역
경계에서 멈춥니다. 큰 창은 좌우로 이동할 수 있지만 상단을 잃지 않습니다.
크기 프리셋은 비율을 강제하는 기능이 아니라 가로·세로 각각의 목표 크기를
정하는 기능입니다. 현재 좌상단 위치는 가능한 한 유지하되 목표 크기가 영역을
벗어나면 조정합니다. 가로/세로 맞춤은 다른 축의 현재 크기를 사용합니다.
모든 크기 요청은 앱의 최소·최대 크기 제한을 우선하고, 실제 버퍼 크기는
Wayland 클라이언트가 결정합니다. 크기 프리셋은 스냅·최대화 상태를 만들지
않으며 아직 반영되지 않은 이전 크기 요청에 누적되지 않습니다.

최소화, 스냅, 최대화, 전체화면, 잠금, 입력 grab, Overview, 단축키 억제 및
레이어 포커스에서는 실행하지 않습니다. 대상이 없으면 키를 가로채지 않습니다
(Overview 모달의 기존 처리 제외). 한 번 누를 때 한 단계 이동합니다.

`[[binding]]`의 액션 이름으로 재지정 가능합니다:
`nudge-floating-left/down/up/right`, 각 이름 뒤에 `-fine`을 붙인 미세 이동,
`size-floating-half`, `size-floating-three-quarters`, `size-floating-large`,
`size-floating-width`, `size-floating-height`.

## 최대화·스냅 창의 자연스러운 드래그 복원

최대화 또는 스냅된 창을 드래그해 일반 창으로 복원할 때 포인터를 창 중앙으로
강제로 옮겨 맞추지 않습니다. 현재 표시된 창의 가로 비율(왼쪽·가운데·오른쪽
등)을 복원 크기에 적용하고, 상단에서 잡은 세로 오프셋은 최대 48 논리 px까지
유지합니다. 창 내부에서 Super+드래그한 경우에도 복원 후 창의 상단이
포인터 근처에 유지됩니다.

Wayland 클라이언트가 스냅/최대화 크기를 아직 반영하지 않았다면 실제 매핑된
버퍼의 창 기하를 기준으로 계산하며, 복원 크기와 위치는 별개로 처리합니다.
복원 후 원래 크기 요청, 드래그 중 이동, 스냅 구역 및 풀스크린 보호는 기존
정책을 유지합니다. 일반 floating 창의 드래그 시작점도 변경하지 않습니다.

패널/도크가 작업 영역 대부분을 차지할 때는 실제 남은 영역 크기에 맞춰
창의 접근 가능 여백을 조정합니다. 이동·크기 조절의 중간 정수 연산도
큰 좌표 및 델타에서 넘치지 않도록 처리합니다.

## 빠른 작업 공간 탐색과 창 이동

번호를 기억하거나 Overview를 열지 않고도 작업 공간을 순환하고, 직전
작업으로 복귀하거나 새 작업을 위한 빈 공간을 찾을 수 있습니다.

| 단축키 | 동작 |
| --- | --- |
| Super+Page Up / Page Down | 이전 / 다음 번호 (1↔9 순환) |
| Super+Alt+Page Up / Page Down | 창이 있는 이전 / 다음 공간 |
| Super+grave (백틱) | 직전에 떠난 공간으로 돌아가기 |
| Super+Alt+N | 다음 빈 공간 찾기 |
| Super+Shift+Page Up / Page Down | 현재 창을 이전 / 다음 공간으로 옮기고 함께 이동 |
| Super+Ctrl+Shift+1..9 | 현재 창을 지정 번호로 옮기고 함께 이동 |

창이 있는 공간은 최소화되었거나 바탕 화면 표시로 숨긴 창도 포함합니다.
빈 공간 탐색은 실제 창이 하나도 없는 공간만 찾으며, 조건에 맞는 다른
공간이 없으면 키를 클라이언트에 전달합니다. 마지막 공간은 성공한 실제
전환만 기록하며 두 공간을 반복해서 왕복할 수 있습니다. 세션 재시작 시
기록은 초기화됩니다.

함께 이동할 때는 현재 창 하나의 작업 공간 소속을 먼저 변경하고, 이전
공간의 매핑을 내린 후 대상 공간을 한 번에 표시합니다. 이전 공간에 남은
창으로 잠시 포커스가 넘어가지 않도록 중간 활성화는 하지 않습니다.
기존 출력 보정, 레이어 포커스 정책 및 크기·스냅 상태 보존 경로를 재사용합니다.
기존 Super+Shift+1..9는 창만 옮기고 현재 공간에 남는 동작 그대로입니다.
다른 공간의 최소화 창을 자동 복원하지 않습니다.

잠금, Overview, 키보드 단축키 억제, 레이어 포커스, 입력 grab 중에는
새 명령을 실행하지 않으며, 함께 이동은 포커스된 일반 toplevel이 필요합니다.
`[[binding]]`의 액션 이름은 `workspace-previous`, `workspace-next`,
`workspace-last`, `workspace-previous-occupied`, `workspace-next-occupied`,
`workspace-next-empty`, `move-follow-previous`, `move-follow-next`,
`move-follow-workspace-1`부터 `move-follow-workspace-9`입니다.
