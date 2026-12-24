# 마시멜로 전용 Wayland 컴포지터

마시멜로는 지금까지 Hyprland·Niri·Wayfire·Labwc·KWin 위에서 컴포지터별 어댑터로 동작했습니다([독립 세션](STANDALONE.ko.md), [프로토콜](STANDALONE-PROTOCOLS.ko.md), [컴포지터 평가](compositor/COMPOSITOR-EVALUATION.ko.md)). 터치·태블릿 중심의 떠 있는 창 데스크톱, 독·상단 막대·시트·말랑한 움직임을 끝까지 제어하기 위해 **차기 주력 컴포지터로 사용할 전용 Wayland 컴포지터 `marshmallow-compositor`**를 자체 개발하고 있습니다. Rust와 [Smithay](https://github.com/Smithay/smithay) 0.7을 쓰고, 검증된 부분은 기존 컴포지터에서 이식합니다.

지금은 **0단계(winit·headless 검증)를 지나 1~5단계의 기능 대부분이 코드로 들어와 있으며, 실제 베어메탈 GPU·DRM에서의 검증은 아직 끝나지 않은 상태**입니다. 현재 Wayland 세션 안의 창(winit), 창 없는 headless(Pixman CPU 또는 GLES), 그리고 `native-session` 기능으로 빌드하는 DRM/KMS·libseat·libinput 경로로 실행할 수 있으며, 마시멜로 셸(`MARSHMALLOW_COMPOSITOR=ext-toplevel`)과 일반 앱을 띄울 수 있습니다. 아래 [현재 구현 현황](#현재-구현-현황)과 [검증 현황과 한계](#검증-현황과-한계)에서 구현된 것과 실기기에서 확인하지 못한 것을 나누어 적습니다. 아직 `touch_session.py`·`manage.py` 설치 번들에는 포함되지 않습니다.

> **참고**: [컴포지터 평가](compositor/COMPOSITOR-EVALUATION.ko.md)의 외부 컴포지터 5종(Hyprland·Niri·Wayfire·Labwc·KWin)은 과도기 독립 세션을 위한 호환 어댑터이며, 1~6단계가 완성됨에 따라 `marshmallow-compositor`를 기본 전용 컴포지터로 전환하는 것이 제품 목표입니다.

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
  src/grabs.rs, grabs/touch.rs 이동·크기 조절 포인터·터치 grab
  src/input.rs                키 바인딩·포인터·스크롤·터치 라우팅
  src/render.rs               렌더러 제네릭 장면 구성, 프레임 콜백, PNG 캡처
  src/backend/mod.rs          Backend 열거형, render_frame, take_screenshot
  src/backend/winit.rs        중첩 창, GLES, dmabuf
  src/backend/headless.rs     창 없음: pixman 또는 GLES 렌더, VKMS·DRM lease·네이티브 KMS 스캔아웃 대상, 요청 기반 프레임 시계
  src/backend/kms_recovery.rs KMS 오류 뒤 출력별 재시도 간격과 포기 판단 (순수, 테스트)
  src/native_session.rs       native-session 기능: libseat로 장치 열기, udev·libinput, VT 일시 정지·재개
  src/drm_probe.rs, drm_probe/ DRM 토폴로지 조회, atomic modeset·page flip, 커서 plane
  src/gbm_scanout.rs          GBM 스캔아웃 버퍼와 EGL/KMS modifier 협상
  src/ssd.rs                  서버 측 장식(제목 막대·테두리) 그리기와 적중 시험
  src/xwayland.rs             외부 xwayland-satellite 프로세스 감독
  src/ipc.rs                  사용자 런타임 디렉터리의 JSON 요청/응답·구독 소켓
  src/spawn.rs                자식 프로세스 실행 (WAYLAND_DISPLAY 지정)
  tests/headless.rs           실제 Wayland 클라이언트로 하는 블랙박스 프로토콜 시험
```

**백엔드 경계.** 나머지 코드는 `Backend`의 `seat_name`·`schedule_redraw`·`update_cursor`와 `State::render_frame`·`take_screenshot`만 씁니다. 장면 구성(`render::scene_elements`)과 캡처는 `Renderer + ImportAll (+ Offscreen + ExportMem)`에 대해 제네릭이라 GLES와 pixman이 같은 코드를 씁니다. 실제 DRM/KMS 세션은 별도 `Udev` 변형을 두지 않고 `Backend::Headless`의 KMS 스캔아웃 대상으로 구현되어 있습니다(`--native-output`, `native-session` 기능). `native_session.rs`가 libseat로 DRM·입력 장치를 열고 udev 핫플러그와 VT 일시 정지·재개를 연결하며, atomic 커밋과 page flip은 `drm_probe.rs`, 스캔아웃 버퍼는 `gbm_scanout.rs`, 오류 뒤 재시도 정책은 `backend/kms_recovery.rs`에 있습니다. Smithay의 `DrmCompositor`는 쓰지 않습니다.

**창 관리.** 쌓임 순서의 기준은 `wm::Stack`이고 Smithay `Space`는 매번 이 순서로 다시 맞춥니다. 렌더·적중 시험 순서는 같습니다: 커서 → (잠금 중이면 잠금 화면만) → overlay 레이어 → 전면 창 가족의 전체화면 루트와 보이는 자식 창 → top 레이어 → 나머지 창들 → bottom → background.

- 새 창: 첫 버퍼 커밋 때 사용 가능 영역(레이어 exclusive zone을 뺀 영역) 가운데에 놓고, 같은 자리에 창이 있으면 32 px씩 계단식으로 내립니다. 영역보다 크면 영역 왼쪽 위에 둡니다.
- 클릭·탭하면 올리고 포커스. Super+왼쪽 끌기는 이동, Super+오른쪽 끌기는 가까운 모서리로 크기 조절. 클라이언트의 move/resize 요청은 실제 활성 포인터 또는 터치 접점의 serial을 확인해 처리합니다. 터치 조작은 시작한 손가락만 따르며 취소·추가 접점을 정리합니다.
- 부모/자식 창은 부모를 올려도 자식이 위에 남습니다. 비모달 자식이 있는 부모도 클릭하면 키보드 포커스를 받을 수 있으며 Alt+Tab은 창 가족 단위로 순환합니다. 전체화면 부모의 보이는 자식도 패널 위에 표시합니다.
- 최대화는 사용 가능 영역을 채우고, bar·dock의 exclusive zone이 바뀌면 다시 맞춥니다. 전체화면은 출력 전체이며 top 레이어 위에 그립니다. 최소화하면 Space에서 빼고 스택에 남깁니다. 활성화 요청(xdg-activation)이나 `restore-minimized`로 되돌립니다.
- 키보드 포커스 우선순위: 잠금 중에는 잠금 화면만 → top·overlay의 `exclusive` 레이어(위쪽 층·최근 것 우선) → 사용자가 누른 `on_demand` 레이어 → 사용자가 고른 전면 창 가족의 창(없으면 맨 위 창). bottom·background의 exclusive는 포커스를 빼앗지 않습니다.
- 잠금: `ext-session-lock`을 받으면 다음 프레임부터 잠금 화면(없으면 검은 화면)만 그린 뒤 `locked`를 보냅니다. 잠금 클라이언트가 죽어도 잠금은 유지됩니다. 잠금 중에는 일반 로그아웃 확인을 열지 않습니다. 비상 종료(`quit`)는 사용할 수 있습니다.
- 잠금은 한 번에 잠금 객체 하나만 가집니다. 그 객체의 클라이언트가 살아 있는 동안 들어온 두 번째 잠금은 `finished`로 거절하고, 거절된 객체가 만든 잠금 표면은 그리지도 포커스를 주지도 않습니다. 잠금 해제(`unlock_and_destroy`)는 잠금을 가진 객체가 `locked`를 받은 뒤에만 받으며, 그 밖의 해제 요청은 `invalid_unlock` 오류로 끊고 잠금을 유지합니다. 원래 잠금 클라이언트가 끝난 뒤에만 새 잠금 클라이언트가 이어받을 수 있습니다.
- 샌드박스(security-context) 클라이언트는 layer-shell·session-lock·데이터 제어·입력기·가상 키보드·외부 창 목록 전역을 볼 수 없습니다.

## 실제로 광고하는 프로토콜

아래는 현재 코드가 등록하는 전역과 버전입니다. 초기 `wayland-info` 실측의 36개 전역은
[0단계 검증 기록](#검증-기록-0단계)에 남겨 두며, 이후 추가된 전역까지 같은 실행에서
확인한 것으로 계산하지 않습니다. Pixman headless에는 `zwp_linux_dmabuf_v1`이 없습니다.

| 범주 | 전역 |
| --- | --- |
| 기본 | `wl_compositor` 5, `wl_subcompositor` 1, `wl_shm` 2, `wl_output` 4, `zxdg_output_manager_v1` 3, `wl_seat` 9(키보드·포인터·터치), `zwp_linux_dmabuf_v1` 5(winit와 GLES headless·네이티브 KMS, 렌더 노드를 찾으면 기본 피드백 포함, 모든 네이티브 KMS 출력(주 출력과 추가 출력)의 전체화면 창에는 그 출력의 스캔아웃 tranche 추가) |
| 셸 | `xdg_wm_base` 6(팝업 grab 포함), `zxdg_decoration_manager_v1` 1(앱이 요청한 모드를 따름, 요청이 없으면 `decoration_mode` 기본값인 클라이언트 장식, [창 장식](#창-장식-모드-협상) 참고), `zwlr_layer_shell_v1` 4, `xdg_activation_v1` 1, `zxdg_exporter_v2`/`zxdg_importer_v2` 1, `xdg_toplevel_icon_manager_v1` 1(Overview·Alt+Tab 창 아이콘에 사용), `xdg_toplevel_tag_manager_v1` 1, `xdg_system_bell_v1` 1, `xdg_wm_dialog_v1` 1([모달 대화상자](#모달-대화상자-xdg-dialog-v1) 참고) |
| 클립보드 | `wl_data_device_manager` 3, `zwp_primary_selection_device_manager_v1` 1, `zwlr_data_control_manager_v1` 2, `ext_data_control_manager_v1` 1 |
| 표시 | `wp_viewporter` 1, `wp_fractional_scale_manager_v1` 1, `wp_presentation` 2, `wp_single_pixel_buffer_manager_v1` 1, `wp_alpha_modifier_v1` 1, `wp_content_type_manager_v1` 1, `wp_fifo_manager_v1` 1·`wp_commit_timing_manager_v1` 1([프레임 장벽](#fifo와-commit-timing) 참고), `wp_cursor_shape_manager_v1` 2, `wp_linux_drm_syncobj_manager_v1` 1(GLES 렌더러의 DRM 렌더 노드가 timeline syncobj와 syncobj eventfd를 지원할 때만, [explicit sync](#explicit-sync-linux-drm-syncobj-v1) 참고) |
| 포인터 | `zwp_relative_pointer_manager_v1` 1, `zwp_pointer_constraints_v1` 1(위치 잠금·영역 제한, [동작·검증 범위](archive/COMPOSITOR-RUNTIME-QUALITY.ko.md)) |
| 입력기 | `zwp_text_input_manager_v3` 1, `zwp_text_input_manager_v1` 1([Chrome·Electron용 연결](compositor/COMPOSITOR-TEXT-INPUT-V1.ko.md)), `zwp_input_method_manager_v2` 1, `zwp_virtual_keyboard_manager_v1` 1, `zwp_keyboard_shortcuts_inhibit_manager_v1` 1 |
| 작업 공간 | `ext_workspace_manager_v1` 1, `marshmallow_window_workspace_manager_v1` 1, `marshmallow_group_control_v1` 5(`snap_group_session`·`snap_group_control`을 켜고 `--config` 없이 실행했을 때만) |
| 세션 | `ext_session_lock_manager_v1` 1, `ext_idle_notifier_v1` 2, `zwp_idle_inhibit_manager_v1` 1, `ext_foreign_toplevel_list_v1` 1, `wp_security_context_manager_v1` 1 |
| 입력 장치 | `zwp_pointer_gestures_v1` 3(스와이프·핀치·홀드, [`client_gestures.rs`](../compositor/src/client_gestures.rs)), `zwp_tablet_manager_v2` 1 |
| 화면·출력 | `ext_background_effect_manager_v1` 1(`[appearance] blur_enabled`가 켜져 있을 때만), `zwlr_screencopy_manager_v1` 3(SHM, GLES 렌더러에서는 dmabuf도, 회전 출력 포함, `copy_with_damage`는 변경이 생길 때까지 대기, [동작 범위](research/SCREENCOPY-DAMAGE-TRANSFORM.ko.md)), `ext_output_image_capture_source_manager_v1` 1·`ext_foreign_toplevel_image_capture_source_manager_v1` 1·`ext_image_copy_capture_manager_v1` 1(출력 단위와 창 단위, SHM과 GLES 렌더러의 dmabuf, 변경이 생길 때까지 대기, 잠금 중 대기, 신뢰된 클라이언트만, [동작 범위](research/SCREENCOPY-DAMAGE-TRANSFORM.ko.md#ext-image-copy-capture-후속)), `zwlr_gamma_control_manager_v1` 1(Night Light), `zwlr_output_manager_v1` 4(모드·배율·변환·위치·VRR `adaptive_sync`), `zwlr_output_power_manager_v1` 1(DPMS 전환을 지원하는 KMS 스캔아웃 출력에서만, winit에는 없음), `zwlr_foreign_toplevel_manager_v1` 3 |

**광고하지 않는 것:** `linux-drm-syncobj`(Pixman headless·Mesa 소프트웨어 EGL처럼 DRM 렌더 노드가 없거나 지원하지 않을 때). XWayland는 컴포지터 내장이 아니라 선택 사항인 외부 `xwayland-satellite` 프로세스를 감독하는 방식이며(`--xwayland-satellite` 또는 `[xwayland]` 설정, 기본 꺼짐), X11 클라이언트는 이 프로세스가 일반 Wayland 클라이언트로 접속해 제공합니다.

중첩 호스트의 위치 이벤트는 잠금 중 이전 호스트 위치와의 차이로 전달합니다.
호스트 창 경계와 호스트 가속의 영향을 받으며, raw libinput 입력이나 무한 시점 회전을
보장하지 않습니다. **Super+Escape**로 앱의 포인터 잠금·영역 제한을 해제할 수 있습니다.
영역 제한 중에는 호스트 커서를 숨기고 제한된 내부 위치에 클라이언트 커서 표면 또는
캐시된 기본 도형의 소프트웨어 커서를 표시합니다. 중첩 winit에서는 잠금 해제 위치 힌트를
적용하지 않으며, headless에서는 초점·입력 영역·출력 경계를 검증한 힌트만 적용합니다.
입력 영역과 제약 영역을 합쳐 사각형 연산이 1,024개를 넘으면 제약을 활성화하지 않거나
해제합니다.
다른 컴포지터와의 기능 차이 및 기존 미병합 PR 계열은
[실행 품질과 호환성 개선 기록](archive/COMPOSITOR-RUNTIME-QUALITY.ko.md)을 확인하세요.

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

`[keyboard] right_alt_hangul = true`(기본 `false`)이면 XKB 옵션 `korean:ralt_hangul`을
`options` 끝에 한 번 덧붙여 오른쪽 Alt를 한/영 키로 만듭니다. 한/영 키가 오른쪽 Alt로
동작하는 키보드에서 입력기(Fcitx5)가 한/영 키를 받게 하려는 설정입니다. 사용자가 적은
`options`는 그대로 두고, 이미 같은 옵션이 있으면 더하지 않습니다. 켜져 있는 동안 오른쪽
Alt는 Alt(또는 AltGr)로 동작하지 않습니다. 셸의 설정 > 기기 > 키보드 접근성에 있는
‘오른쪽 Alt를 한/영 키로 쓰기’가 이 키를 바꾸고, 다시 읽을 때 키맵이 교체됩니다.

활성화 토큰, 패널 매핑과 리사이즈 응답의 개선·비교 근거·검증 범위는
[입력·상태 품질 개선 기록](archive/COMPOSITOR-INTERACTION-QUALITY.ko.md)을 확인하세요.

부모/자식 창, reactive 팝업·입력 grab, 터치 창 조작, 유휴 이벤트 루프의 개선과
Niri·Hyprland·Sway·KWin 비교는 [데스크톱 품질 개선 기록](archive/COMPOSITOR-DESKTOP-QUALITY.ko.md)에 있습니다.
이벤트 루프는 입력·commit·백그라운드 완료 알림을 기다리며, 가려진 표면의 callback과
만료 처리는 기존 250ms 유지보수 타이머로 진행합니다.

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

네이티브 KMS·VKMS·DRM lease 옵션을 포함한 전체 목록은 `marshmallow-compositor --help`에 있고 VKMS 시험 절차는 [VKMS-TEST.ko.md](../compositor/VKMS-TEST.ko.md)에 있습니다. 자주 쓰는 옵션: `--backend winit|headless`, `--config PATH`, `--socket NAME`, `--size WxH`, `--spawn CMD`(반복, `sh -c`), `--no-autostart`, `--exit-after 초`, `--screenshot PATH`, `--screenshot-after 초`(기본 3). 로그는 표준 오류로 나가며 기본 필터는 `warn,marshmallow_compositor=info`, `RUST_LOG`로 바꿉니다. 자식 프로세스는 이 컴포지터의 `WAYLAND_DISPLAY`를 받고 `DISPLAY`는 지워집니다.


**자동 시작(`autostart`):** 설정의 `autostart` 목록은 컴포지터가 소켓을 연 뒤 한 번,
`--spawn` 명령(셸)보다 먼저 실행합니다. 중첩(winit) 실행과 로그인 세션
(`marshmallow-session --native`, `--native-output`) 모두 같습니다. 예전에는 네이티브
출력이 `--no-autostart`를 요구해 로그인 세션에서 목록이 실행되지 않았습니다. VKMS·DRM
lease 시험 출력은 지금도 `--no-autostart`를 요구합니다. 다음 경우에는 목록을 건너뛰고
`--spawn`만 실행합니다.

- `--no-autostart`를 준 경우
- 환경 변수 `MARSHMALLOW_SESSION_SAFE_MODE=1`인 경우. 로그인 세션의 시작 실패 복구가
  컴포지터를 안전 모드로 다시 시작할 때 이 값을 넣습니다. 자동 시작한 앱이 시작
  실패의 원인일 수 있기 때문입니다. 이때 로그에 `session safe mode: config autostart
  skipped`가 남습니다.

설정 다시 읽기(Super+Shift+R)는 목록을 다시 실행하지 않습니다. 로그인 세션의 자동 시작
경로는 둘로 나뉩니다. `marshmallow-session`은 컴포지터의 `autostart`만 쓰고, 셸의
**자동 시작 앱**(제어 센터)은 `session_profile.py --startup-apps`로 만든 관리형 프로필에서만
동작합니다. 관리형 프로필의 marshmallow 백엔드는 `--no-autostart`로 컴포지터 목록을 끄므로
두 경로가 같은 앱을 두 번 실행하지 않습니다. 두 경로 모두 `~/.config/autostart`·
`/etc/xdg/autostart`의 XDG 자동 시작 항목은 읽거나 실행하지 않습니다.

**세션을 끝낼 때** 먼저 작업을 저장하세요. 기본 설정에서는 `Super+Shift+E`(`confirm-quit`)가 관리 세션의 제어 센터에서 로그아웃 확인을 엽니다. 처음 선택되는 동작은 **취소**입니다. Esc를 누르거나 15초 동안 확정하지 않으면 로그아웃하지 않습니다. 로그아웃하려면 Tab으로 **로그아웃**을 선택하고 Enter를 누르세요. 확인을 열 수 없을 때도 세션은 유지됩니다.

**비상 종료**는 셸이 응답하지 않는 경우에만 사용하세요. 기본 `Super+Ctrl+Alt+Escape`(`quit`)는 확인 없이 컴포지터를 끝내므로 저장하지 않은 작업을 잃을 수 있습니다. 전원을 끄거나 재시작하지는 않습니다. 기존 설정에 직접 연결한 `action = "quit"` 역시 즉시 끝납니다. 확인이 필요하면 해당 동작을 `confirm-quit`으로 바꾸고 비상 종료용 키를 따로 남겨 두세요. 중첩 창에서는 호스트가 단축키를 먼저 처리할 수 있으므로 창 닫기를 사용하세요.

설정은 `$XDG_CONFIG_HOME/marshmallow/compositor.toml`입니다([예시](../compositor/compositor.example.toml)). 기본 바인딩은 Super+Q 닫기, Super+Shift+E 로그아웃 확인, Super+Return kitty, Super+M 최소화, Super+Shift+M 복원, Super+Up 최대화 전환, Super+F 전체화면 전환, Alt+Tab 다음 창, Alt+Shift+Tab 이전 창 전환, Super+D 바탕 화면 보기/복원, Super+Left/Right 좌우 화면 분할, Super+Down 일반 창 복원입니다. 창 전환은 0단계에서 별도 미리보기 없이 보이는 부모·자식 창 가족의 쌓임 순서를 순환합니다. 최소화된 창은 복원하지 않으며 잠금·단축키 억제·레이어 포커스 중에는 창을 변경하지 않습니다. `cycle-windows`와 `cycle-windows-reverse` 동작을 사용자 키 조합에 지정할 수 있습니다. Super+D는 현재 보이는 창을 한꺼번에 숨기고 다시 누르면 그때 숨긴 창만 기존 쌓임 순서로 복원합니다. 원래 최소화된 창, 닫힌 창, 따로 복원하거나 다시 최소화한 창은 일괄 복원하지 않으며 새로 연 창은 유지합니다. 잠금·단축키 억제·포인터/키보드 grab(이동·크기 조절·팝업 메뉴) 중에는 동작하지 않습니다. `toggle-desktop` 동작으로 키를 변경할 수 있습니다. 좌우 스냅은 독·상단바 영역을 뺀 공간을 정확히 반으로 나누며 홀수 폭은 오른쪽에 1px 더 배정합니다. 같은 방향을 다시 누르거나 Super+Down으로 이전 일반 창 크기·위치를 복원하고, 반대 방향은 기존 복원 위치를 유지한 채 이동합니다. 최대화와 전체화면 진입 시 스냅을 해제하며 전체화면 중에는 스냅하지 않습니다. 스냅 창은 드래그하면 일반 창으로 돌아오고 크기 조절은 복원 후 가능합니다. 앱의 최소/최대 크기가 반쪽과 맞지 않으면 스냅하지 않으며 출력 변경 시 맞지 않게 된 창은 일반 창으로 복원합니다. `snap-left`, `snap-right`, `restore-floating`으로 사용자 키를 지정할 수 있습니다.

**실시간 창·작업 공간 한눈에 보기:** Super+Tab으로 전체 세션에 매핑된 창을 탐색합니다(최소 하나). 위쪽 번호 1~9를 클릭·탭하거나 숫자 키로 다른 작업 공간을 미리 둘러볼 수 있습니다. 밝은 테두리/색상은 탐색 중인 번호, 아래 흰색 표시는 실제 활성 작업 공간, 어두운 번호는 빈 공간입니다. 보이는 창을 먼저, 최소화 창을 뒤에 표시하며 금색 하단 표시로 최소화 창을 구분합니다. 실제 활성 작업 공간의 보이는 창은 실시간, 다른 작업 공간 및 최소화 창은 마지막 커밋 버퍼의 미리보기입니다. 창 카드 선택 후 Enter 또는 클릭·탭으로 해당 작업 공간으로 전환하고 필요할 경우 그 창만 복원합니다. 빈 작업 공간은 중앙 화살표 버튼 또는 Enter로 진입합니다. 취소하기 전에는 실제 작업 공간·창 위치·크기·최소화 상태·z-order가 변경되지 않습니다. 가로 화면은 최대 3열, 세로 화면은 최대 2열, 페이지당 최대 6개입니다. Tab/Shift+Tab으로 순차 선택, 방향키는 카드의 실제 행·열 방향으로 이동, Page Up/Down이나 아래 화살표 버튼으로 페이지 이동, 아래 페이지 표시 영역을 클릭하여 원하는 페이지로 직접 이동(여러 페이지에서 현재 위치와 전체 페이지 수 표시), Escape·빈 배경·Super+Tab으로 취소합니다. 카드를 마우스 또는 한 손가락으로 위쪽 다른 작업 공간 번호에 끌어 놓거나 Shift+1~9를 누르면 선택된 창만 그 작업 공간으로 이동합니다. 12 논리 픽셀 이상 드래그하면 원본 카드와 유효한 대상 번호를 민트색으로 표시하고 실제 창 미리보기(최대 220×148 논리 픽셀)가 손가락/마우스를 따라다닙니다. 원래 카드에는 자리 표시자만 남겨 동일한 표면을 중복 렌더링하지 않습니다. 놓기 전에는 이동하지 않습니다. 이동하면 Overview를 닫고 실제 활성 작업 공간은 유지합니다. 최소화 창의 최소화 상태와 다른 창의 상태를 보존하고 같은 번호·빈 배경·다른 카드 위 드롭 및 취소/혼합 입력은 무시합니다. 외부 클라이언트 제어 설정과 별개의 로컬 사용자 조작입니다. 창 카드 아래에 실제 제목(제목이 없으면 앱 ID)을 표시합니다.

제목 왼쪽에는 창 아이콘(18×18 논리 픽셀)을 함께 표시합니다. 앱이 `xdg_toplevel_icon_v1`로 아이콘을 지정했으면 그 아이콘을 먼저 사용합니다. wl_shm 버퍼가 있으면 그리는 크기(논리 크기×출력 배율)를 덮는 가장 작은 버퍼를, 없으면 가장 큰 버퍼를 골라 축소·확대합니다. Argb8888·Xrgb8888·Abgr8888·Xbgr8888 형식만 변환하고, 크기·stride·오프셋이 풀 범위를 벗어나거나 1024 px를 넘는 버퍼는 무시합니다. 쓸 수 있는 버퍼가 없고 아이콘 이름이 있으면 그 이름을 `Icon=` 값과 같은 방식으로 hicolor 테마와 `pixmaps/`에서 찾습니다(이름은 단일 파일 이름이어야 하며 경로는 받지 않습니다). 버퍼도 이름도 쓸 수 없거나 앱이 아이콘을 지정하지 않았거나 해제했으면 아래처럼 앱 ID로 찾습니다. 앱이 `set_icon`을 호출할 때마다(해제 포함) 다음 커밋에 새 세대 번호가 붙어 그 창의 이전 캐시 항목을 버리고 다시 읽습니다. 같은 wl_buffer에 새 내용을 넣어 다시 지정해도 마찬가지입니다. 버퍼 내용은 세대마다 한 번만 복사·변환하며, 쓸모 있는 크기(128 px 미만 중 큰 것과 128 px 이상 중 가장 작은 것, 최대 6개)만 읽습니다.

앱 ID 아이콘은 표준 XDG 데이터 디렉터리(`$XDG_DATA_HOME`, `$XDG_DATA_DIRS`)의 `applications/<앱 ID>.desktop`(없으면 소문자 ID)에서 `Icon=`을 읽고, 없으면 앱 ID를 아이콘 이름으로 사용해 hicolor 테마의 PNG(48·64·32 px 등 가까운 크기 우선)와 `pixmaps/`에서 찾습니다. 앱 ID는 단일 파일 이름으로 검증하며 클라이언트가 지정한 경로나 데이터 디렉터리 밖의 절대 경로 아이콘은 사용하지 않습니다. SVG만 있는 앱은 건너뜁니다. 앱 ID(또는 앱이 지정한 아이콘 세대)마다 한 번만 조회·디코딩하고(찾지 못한 결과도 캐시) 앱 ID와 앱 지정 아이콘을 합쳐 최대 32개 항목의 작은 premultiplied 텍스처를 GLES/Pixman 공통 경로로 재사용합니다. 아이콘이 없거나 카드가 좁으면 기존 제목 배치를 그대로 유지합니다.

Alt+Tab 창 전환 HUD도 같은 캐시를 함께 써서 카드의 글자 배지 자리(48×48 논리 픽셀)에 출력 배율에 맞춘 창 아이콘(앱 지정 아이콘 우선)을 표시합니다(최소화 창은 배지처럼 흐리게). 두 화면에 같은 앱이 나와도 조회·디코딩은 한 번뿐입니다. 아이콘을 찾지 못한 창은 지금처럼 파스텔 배지에 첫 글자를 표시합니다.

검색창 또는 Ctrl+F, / 키를 누르면 모든 작업 공간에서 제목·앱 ID를 대소문자 구분 없이 검색하며 공백으로 나눈 모든 검색어가 일치해야 합니다. 검색 결과 카드에는 작업 공간 번호도 표시합니다. Enter로 선택 창 활성화, Backspace로 마지막 문자 삭제, Ctrl+Backspace로 검색어 삭제, Esc로 검색 종료(한 번 더 누르면 Overview 닫기). 검색 중 숫자는 입력 문자이며 Ctrl+Shift+1~9로 선택 창을 이동할 수 있고, 작업 공간 탭으로 탐색 모드로 복귀합니다. 검색 밖에서는 정확히 Shift+숫자, 검색 중에는 정확히 Ctrl+Shift+숫자만 창 이동을 허용합니다. Alt/Super 등 추가 수정 키가 붙은 조합 및 Ctrl/Alt+Enter로는 창을 활성화하거나 이동하지 않습니다. 나눔스퀘어라운드 글꼴로 한글·라틴 문자를 표시하되 IME/복합 문자 shaping은 지원하지 않습니다. 720×480 이상 논리 출력에서는 위쪽 작업 공간 번호가 배치 미니맵으로 확장됩니다. 현재 공간의 실제 창 위치·크기와 다른 공간의 마지막 저장 위치를 화면 비율에 맞춘 도형으로 표시하고, 선택된 창은 분홍색, 최소화 창은 별도 금색 막대로 표시합니다. 미니맵 전체가 클릭·드롭 대상으로 작동하며 공간당 앞쪽 최대 12개 창의 도형만 그립니다(창 텍스처를 중복 렌더링하지 않음). 작은 출력은 기존 번호 탭으로 자동 복귀합니다. 창 카드 우측 상단의 최소화/복원 버튼(−/□) 또는 Ctrl+M으로 선택 창의 최소화 상태를 전환합니다. Overview를 닫지 않고 기존 검색어·탐색 공간·선택 창을 유지하며, 다른 작업 공간을 활성화하지 않습니다. 닫기(X) 또는 Ctrl+Q는 첫 입력에서 빨간 확인 상태만 표시하고 4초 안에 같은 창의 두 번째 입력에서만 정상 xdg_toplevel.close 요청을 전송한 뒤 Overview를 닫습니다. 4초가 지나면 유휴 상태에서도 확인 표시가 자동 해제되며 다시 두 번 조작해야 합니다. Escape 또는 다른 카드·탐색·검색·메타데이터 변경으로 확인을 취소합니다. 앱의 저장 확인을 우회하거나 프로세스를 종료하지 않습니다. 작은 카드(104×88 미만)에서는 버튼을 숨기고 닫기 확인을 비활성화합니다. Overview 첫 진입 때 현재 작업 공간의 실제 창 위치·크기에서 카드 안의 최종 미리보기까지 180ms 동안 이동·축소합니다. Escape/다시 토글 또는 창 선택 시 표시된 카드 중 실제로 보이는 창은 현재 데스크톱 위치까지 역방향으로 이동합니다. 다른 공간의 선택 창은 해당 공간 전환 후 실제 배치로 이동합니다. 이는 렌더링 좌표 변환일 뿐 창 배치·configure를 바꾸지 않습니다. 진입·종료 시 하위 표면/팝업의 클리핑 경계도 출력과 카드 사이에서 함께 보간하며, 중간에 종료하면 현재 경계부터 역방향으로 전환합니다. 분수 배율에서는 실제 데스크톱의 루트 표면 위치와 전환 시작/종료 위치의 반올림을 맞춥니다. 새 키/버튼/터치·스크롤 입력, 잠금, 레이어 포커스, 출력 또는 창 목록 변경 시 종료 전환을 즉시 완료합니다. 모션 설정을 끄면 두 전환 모두 즉시 처리됩니다. 전환 중에는 실제 배경 레이어를 유지하고 어두운 보라색 디밍과 카드 UI(번호·제목·버튼·검색창)의 투명도를 함께 보간합니다. 페이지 밖의 현재 공간 창과 패널은 진입 중 페이드아웃, 종료 중 페이드인합니다. 종료 화면은 이전 카드의 도형·텍스트만 재사용하며 숨겨진 클라이언트 화면을 재렌더링하지 않습니다. 안정 상태에서는 배경을 88% 어둡게 유지합니다. 전체 화면의 오프스크린 복제 없이 개별 렌더 요소를 알파 합성하므로 중첩 UI의 정확한 그룹 크로스페이드는 아닙니다. Overview 카드·작업 공간 탭·검색창·관리 버튼·페이지 버튼에 안티앨리어싱 라운딩을 적용합니다. 카드와 드래그 미리보기에는 부드러운 외곽 그림자와 선택 상태별 얇은 테두리를 표시합니다. 장식만 최대 512×512의 작은 premultiplied 텍스처로 고정 32슬롯(슬롯당 최근 2개 상태)에 캐시하므로 포인터 이동이나 투명도 변화 때 재생성하지 않으며, GLES/Pixman 공통 경로에서 import 실패 시 기존 솔리드 렌더링으로 대체합니다. 실제 클라이언트 표면에 라운딩 마스크를 적용하거나 배경을 실시간 블러하는 기능은 아닙니다. 검색 중에는 결과 수를 검색어와 별도로 표시하고 검색창 우측 X로 검색어만 지울 수 있습니다(작은 출력은 Ctrl+Backspace). 결과가 없으면 명시적 안내를 표시합니다. 안정된 Overview에서 페이지 밖의 현재 공간 창과 가려진 패널에는 기본 1초 throttle을 강제 적용하여 기존 primary output 기록 때문에 불필요하게 렌더링하지 않도록 합니다. 실제 미리보기와 전환 중 보이는 표면은 기존 frame callback을 유지합니다. 유휴 상태의 Overview 또는 잠금 중에는 250ms 주기의 경량 callback 검사로 가려진 창의 대기 중인 frame 요청을 처리합니다(기존 1초 throttle 적용, 추가 화면 렌더링 없음). 잠금 프레임 렌더링 실패 시 잠금 완료 응답을 보내지 않고 재시도합니다. 잠금 화면 위로 이전 앱의 커서/드래그 아이콘이 표시되지 않으며 현재 잠금 클라이언트의 커서만 허용합니다. 창 확정/이동 및 빈 작업 공간 진입은 최종 배치가 확정될 때까지 실제 키보드/포인터 포커스를 비워 두어 이전 창이나 전환 중의 다른 창에 불필요한 enter 이벤트를 보내지 않습니다. 호스트 포커스 상실 시 합성 release한 키만 늦은 release 필터의 대상으로 기록합니다. 같은 키의 새 press는 기록을 지우고 정상 전달하며, 일반 release마다 전체 pressed-key set을 복제하지 않습니다. Overview는 앱의 숨김/사용자 정의 커서 대신 자체 커서를 사용합니다. 창 카드 위에서는 Grab, 드래그 중 Grabbing, 검색 중 검색창에는 Text, 버튼·작업 공간 탭에는 Pointer, 빈 배경에는 Default를 표시하며 종료 시 일반 앱 커서 정책을 복원합니다. Overview에서 작업 공간 탭 위의 휠/가로 스크롤은 인접 공간을 탐색(실제 전환하지 않음)하고, 카드 영역의 세로 휠은 여러 페이지일 때 페이지를, 한 페이지일 때 선택 창을 이동합니다. Enter 또는 클릭으로만 활성화합니다. 검색창·관리 버튼 및 드래그 중에는 스크롤을 소비하되 탐색하지 않습니다. 휠 v120 또는 연속 스크롤 누적량에 따라 단계 이동하며, 방향/영역/입력 방식 변경·350ms 이상 간격·새 키/누름 시 누적을 초기화합니다. 방향키 탐색은 현재 페이지의 실제 카드 배치를 우선하고, 페이지 끝에서는 인접 페이지의 가까운 행/열로 이어집니다. 첫·마지막 페이지에서 순환하지 않으며 실제 작업 공간을 전환하지 않습니다. 미니맵 탭 사이 여백도 스크롤에 대해서는 연속된 탐색 영역이지만 클릭/드롭 영역은 기존 탭 안으로 제한됩니다. Overview가 열린 동안 일반 앱 창이 매핑·언매핑·종료되면 창 목록을 즉시 갱신합니다. 기존 검색어와 탐색 중인 작업 공간, 살아 있는 선택 창의 identity를 유지하며 선택 창이 사라지면 남은 결과로 선택을 보정합니다. 이전 클릭·드래그 및 종료 확인은 무효화합니다. 마지막 창이 사라지거나 잠금/레이어 포커스/실제 작업 공간 변경이 발생하면 기존 취소 정책을 유지합니다. 기존 Alt+Tab은 유지합니다. 잠금·레이어 포커스·입력 grab·단축키 억제·창 목록/상태/작업 공간 변경 시 취소합니다. 모달 동안 실제 클라이언트 키보드 포커스를 제거하고 입력 release를 소비합니다. `toggle-overview`로 키 재지정 가능. 진입·페이지·작업 공간 탐색 시 썸네일이 180ms 동안 자연스럽게 확대됩니다. 카드의 입력 영역은 고정되고 애니메이션이 끝나면 추가 프레임 요청을 멈춥니다. 모션을 줄이려면 `overview_animations = false`를 설정합니다. 화면이 여러 개이면 Overview를 연 순간 포인터가 있는 화면에만 표시하고(포인터가 어느 화면에도 없으면 주 화면 역할의 화면), 다른 화면은 일반 데스크톱을 그대로 보여 줍니다. 카드 배치, 클릭·터치·스크롤 판정, 방향키 탐색, 닫기·활성화, 진입·종료 전환은 모두 그 화면의 위치와 크기를 기준으로 하며, 창 목록은 기존처럼 세션 전체의 작업 공간을 다룹니다. 진입·종료 전환도 그 화면이 그리는 프레임에 맞춰 진행되며, 전환 중에는 그 화면만 다음 프레임을 요청하고 전환이 끝나면 요청을 멈춥니다. 열린 동안 포인터를 다른 화면으로 옮겨도 Overview는 따라가지 않고, 다른 화면을 클릭하면 빈 배경처럼 취소됩니다. 그 화면이 꺼지거나 분리되면 Overview를 즉시 닫습니다. 화면이 하나이면 기존과 같습니다. 실제 다중 출력·터치 장치 검증은 후속 작업입니다.

**상하 절반 스냅:** Super+Alt+Up/Down은 화면 방향과 무관하게 사용 가능 영역의 위·아래 절반에 창을 배치합니다. `snap-top`, `snap-bottom`으로 단축키를 변경할 수 있습니다. 기존 Super+Up 최대화와 Super+Down 일반 창 복원은 유지합니다. 좌우·모서리 배치와 같은 크기 제한·원래 일반 창 복원 정책을 따릅니다. 중첩 실행에서는 호스트가 단축키를 먼저 처리할 수 있습니다.

**모서리 및 드래그 스냅:** Super+Shift+Left/Right는 위쪽 두 모서리, Super+Ctrl+Left/Right는 아래쪽 두 모서리에 배치합니다. `snap-top-left`, `snap-top-right`, `snap-bottom-left`, `snap-bottom-right`로 키를 변경할 수 있습니다. 기존 Super+왼쪽 드래그 또는 앱의 제목 표시줄 이동 요청으로 창을 출력 좌우 끝에 놓으면 반쪽, 네 모서리에 놓으면 4분할합니다. 출력의 끝 24 논리 px 및 모서리 64 논리 px(작은 출력은 축소)를 사용하고 24px 이상 이동한 뒤 마지막 버튼을 놓을 때만 적용합니다. 세로형 출력(높이 > 너비)의 위·아래 중앙은 가로 폭 전체를 쓰는 위·아래 절반으로 배치합니다. 가로형·정사각형 출력에서는 기존 자유 이동을 유지하며 드래그 중 실제 배치 가능 영역을 중립적인 흑백 이중 외곽선과 반투명 내부로 미리 표시합니다. 같은 후보 계산을 드롭에 재사용하고, 잠금·취소·초점 상실·창 숨김·해제 시 즉시 제거합니다. 미리보기는 셸의 상단/오버레이 레이어와 전체화면 창 아래, 일반 창 위에 표시되며 입력을 받지 않습니다. GLES·pixman 공통 렌더 경로를 사용하고 텍스처 할당이나 페이드 애니메이션을 추가하지 않습니다. 자유 이동만 원하면 TOML 최상위에 `drag_snap = false`를 설정할 수 있습니다(키보드 스냅 유지). 배치 크기는 exclusive zone을 뺀 영역을 기준으로 하고 홀수 높이는 아래쪽에 1px 더 배정합니다. 제한에 맞지 않거나 창이 닫히거나 숨겨지면 스냅하지 않습니다. 드래그 전 일반 창의 크기·위치를 복원 기억에 사용하며, 스냅 창의 버퍼가 아직 이전 크기여도 복원 크기를 잃지 않습니다.

**작업 공간:** Super+1~9는 번호별 작업 공간으로 전환하고 Super+Shift+1~9는 선택된 창만 이동합니다(현재 작업 공간 유지). 번호를 처음 선택하면 빈 작업 공간으로 사용할 수 있고 새 창은 현재 작업 공간에 열립니다. Alt+Tab, 최소화 복원, Super+D는 작업 공간별로 독립 동작합니다. 잠금·단축키 억제·활성 포인터/키보드 grab 중에는 전환/이동하지 않습니다. 기존 활성화 토큰 정책을 통과한 창 활성화는 필요할 때 해당 작업 공간으로 이동합니다. 설정 액션은 `workspace-1`~`workspace-9`, `move-to-workspace-1`~`move-to-workspace-9`입니다. 화면이 여러 개면 화면마다 따로 9개 번호형 작업 공간을 가집니다. 단축키·스와이프는 포인터가 있는 화면만 바꾸고, 다른 화면으로 옮긴 창은 그 화면이 보여 주는 작업 공간에 들어갑니다. 표준 `ext-workspace-v1` 프로토콜은 화면마다 그룹 하나(9개 번호와 그 화면의 활성 작업 공간)를 보내며, 작업 공간 id는 `marshmallow:<출력 이름>:<번호>`입니다. 셸 데몬은 화면이 하나면 예전처럼 `marshmallow:<번호>`로, 여러 개면 화면 이름을 붙여 셸에 넘깁니다. 셸의 상단바 왼쪽 칩은 그 바가 있는 화면의 번호를 표시하고 눌러 기존 창 찾기에서 전환할 수 있습니다. 창 찾기에서 작업 공간을 옮길 때는 창이 있는 화면의 작업 공간만 고를 수 있습니다. 개요(Overview)와 작업 공간 전환 애니메이션은 아직 주 화면 기준입니다. 활성화는 manager.commit에서 기존 잠금·grab·단축키 억제 정책을 적용하며 요청 접수와 실제 활성 상태를 구분합니다. 창별 소속은 별도 `marshmallow_window_workspace_manager_v1` 확장이 foreign-toplevel 고유 식별자로 연결합니다. 완전한 소속 스냅샷에 한해 창 찾기 필터가 활성화됩니다. 창별 소속 확장은 native 세션과 같은 보안 컨텍스트 필터를 사용합니다. 격리된 클라이언트의 창도 로컬 Overview에 표시되며, 소속 확장은 보안 컨텍스트가 없는 클라이언트에만 공개합니다. 이 클라이언트의 창 이동 요청은 `workspace_window_control = true`로 명시적으로 허용할 수 있으며 기본값은 false입니다. 소스 작업 공간을 다시 검증하고 최소화 상태를 보존하며 요청 후 관찰된 상태만 반영합니다. 동적 생성·삭제·세션 복원은 후속 단계입니다. 중첩 실행에서는 호스트 컴포지터가 Super 또는 Alt+Tab 조합을 먼저 가져갈 수 있습니다. 설정이 잘못되면 경고를 남기고 기본값으로 시작합니다.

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

### X11 앱 (xwayland-satellite)

X11 전용 앱은 외부 [`xwayland-satellite`](https://github.com/Supreeeme/xwayland-satellite)가 컴포지터에 일반 Wayland 클라이언트로 붙어 처리합니다. 컴포지터는 이 프로세스를 감독(`src/xwayland.rs`: 빈 디스플레이 번호 선택, 지수 백오프 재시작)할 뿐이며, 설정 기본값은 꺼짐입니다. 세션 래퍼(`marshmallow-session.sh`)와 프로필 로그인 스크립트(`session_profile.py`의 `login.sh`)는 시작할 때 `xwayland-satellite`가 PATH에 있으면 `--xwayland-satellite`를 붙입니다.

셸은 시작할 때 받은 X11 디스플레이 번호를 이후에 여는 앱에도 전달합니다. 예를 들어 처음 자동으로 고른 번호가 `:2`였다면, `xwayland-satellite`를 다시 시작할 때 더 낮은 `:1`이 비어도 `:2`를 계속 쓸 수 있는 한 그대로 사용합니다. 이미 닫힌 X11 창을 복원하는 기능은 아닙니다.

설치되어 있지 않으면 세션은 그대로 시작하지만, 조용히 넘어가지 않고 다음처럼 알립니다.

| 위치 | 안내 |
| --- | --- |
| 세션 로그 | 래퍼·`login.sh`가 `xwayland-satellite not found; X11-only apps will not open…`을 남깁니다. 컴포지터 설정으로 켰는데 실행 파일이 없으면 컴포지터도 같은 뜻의 경고를, 꺼져 있으면 정보 로그를 남깁니다. |
| 바탕화면 알림 | 래퍼가 `MARSHMALLOW_XWAYLAND_MISSING=1`을 넘기면 `standalone/start.sh --run`이 `standalone/xwayland_notice.py`를 뒤에서 실행합니다. 셸의 알림 서비스(`org.freedesktop.Notifications`)가 뜰 때까지 최대 90초 기다린 뒤 "X11 앱을 열 수 없어요" 알림 하나와 이 배포판의 설치 명령을 보냅니다. 버스 이름 확인에는 서비스를 깨우지 않는 `NameHasOwner`만 씁니다. 셸 시작을 늦추지 않으며, 알림 서비스가 없으면 로그만 남습니다. |
| 사전 점검 | `marshmallow-session --check`와 `install_compositor.py check`는 없을 때 X11 전용 앱이 열리지 않는다는 설명을, `install_compositor.py install`은 배포판별 설치 명령을 함께 보여 줍니다. |

X11 지원을 일부러 끄려면 `marshmallow-session --no-xwayland`로 시작하세요. 이때는 로그나 알림을 보내지 않습니다.

| 배포판 | 설치 명령 | 확인한 범위 |
| --- | --- | --- |
| Arch 계열 | `sudo pacman -S --needed xwayland-satellite` | Arch 공식 extra 저장소에 0.8.2 있음 |
| Fedora | `sudo dnf install xwayland-satellite` | Fedora 43 이상 공식 저장소에 0.8.3 있음 |
| openSUSE | `sudo zypper install xwayland-satellite` | 공식 저장소 포함 여부를 확인하지 못함 |
| Ubuntu/Debian | `sudo apt install xwayland-satellite` | 배포판 저장소 포함 여부를 확인하지 못함. 패키지가 없으면 아래처럼 소스에서 빌드 |

소스에서 빌드할 때에는 Xwayland 23.1 이상과 xcb, xcb-util-cursor가 실행에 필요하고, 빌드에는 cargo와 clang이 필요합니다(업스트림 README 기준). `cargo build --release`로 만든 실행 파일을 PATH에 두면 다음 로그인부터 자동으로 쓰입니다. 설치 후에는 세션에 다시 로그인해야 합니다. 실행 중인 세션에는 X11 지원이 붙지 않습니다.

#### 검토 메모: Smithay 내장 XWayland 경로

Smithay 0.7의 `xwayland` 기능(`XWayland` 실행, `X11Wm`)과 anvil `shell/x11.rs`(MIT)를 쓰면 외부 `xwayland-satellite` 없이 X11 창을 직접 관리할 수 있습니다. 이 PR에서는 구현하지 않고 다음만 기록합니다.

- **얻는 것:** 외부 프로세스 감독이 사라지고, X11 창의 위치·포커스·스택·스냅을 기존 창 관리 규칙에 직접 연결할 수 있습니다.
- **그대로 남는 것:** 내장 경로도 시스템의 `Xwayland` 실행 파일을 띄우므로, 그 파일이 없을 때의 안내는 여전히 필요합니다. 이번에 만든 로그·알림 경로를 그 검사로 바꾸면 됩니다.
- **비용과 위험:** ICCCM/EWMH 처리, X11 팝업·전체 화면·드래그앤드롭·클립보드 연결을 새로 검증해야 하고, `wm::focus`·`wm::stack`의 `WlSurface` 중심 포커스 모델을 X11 창까지 넓혀야 합니다. anvil 코드를 가져오면 [PROVENANCE.md](../compositor/PROVENANCE.md)에 기록해야 합니다.
- **판단:** 지금은 외부 `xwayland-satellite`를 유지하고, 3단계(XWayland)에서 실제 앱 호환성 시험(파일 선택창, 드래그앤드롭, 게임 전체 화면)을 마련한 뒤 다시 비교합니다.

## 현재 구현 현황

`main`의 코드 기준으로 구현되어 있는 항목입니다. 구현 여부이지 실기기 검증 여부가 아닙니다(검증 범위는 다음 절).

### 시각·상호작용

- **배경 블러:** `ext-background-effect` 영역, 창 규칙 `blur = true`, 반투명 셸 표면 자동 블러. Pixman(CPU)에서는 CPU 프로스트 백드롭 블러, GLES에서는 GPU 듀얼 커와세(dual-Kawase) 블러 패스를 씁니다. 정지 프레임은 블러 텍스처를 재사용합니다.
- **창 모양:** 클라이언트 콘텐츠를 모서리 반경에 맞게 실제로 잘라 냅니다(GLES는 안티앨리어싱 셰이더, Pixman은 모서리 픽셀 제거). 부드러운 다층 그림자와 둥근 포커스 링을 그립니다.
- **서버 측 장식(SSD):** 마시멜로 파스텔 제목 막대(닫기·최대화·최소화 버튼), 6 px 테두리 크기 조절, 제목 막대 이중 클릭 최대화. 어느 창에 그릴지는 아래 [창 장식 모드 협상](#창-장식-모드-협상)을 따릅니다.
- **창 열림 모션:** 새 창은 0.94→1.0 배율과 투명도로 중앙 기준 열립니다. 제목 막대·포커스 링·그림자는 클라이언트와 같은 중심·같은 배율 자세를 따릅니다. `window_animation_ms = 0`이면 즉시 나타납니다.
- **움직임 줄이기 연동:** `reduced-motion-on`·`reduced-motion-off`·`toggle-reduced-motion` 액션은 컴포지터가 직접 그리는 창 열림·닫힘, 뷰포트 이동, 작업 공간 전환, 오버뷰 애니메이션을 실행 중에 끄고 켭니다. 켜져 있는 동안 `window_animation_ms`·`viewport_animation_ms`·`workspace_animation_ms`는 0, `overview_animations`는 `false`로 동작하고 설정을 다시 읽어도 유지되며, 끄면 설정 파일 값으로 돌아갑니다(설정 파일에는 저장하지 않습니다). 기본 단축키는 없고, 독립 셸이 Marshmallow 세션에서 시작할 때와 "움직임 줄이기"·"애니메이션" 설정이 바뀔 때 `marshmallow-compositor msg action reduced-motion-on`(또는 `-off`)으로 맞춥니다.
- **커서:** XCursor 테마 로더와 이동·크기 조절 등 grab 중 실시간 커서 모양.
- **드래그 스냅:** 가장자리·모서리로 끌 때 프로스트 글라스 드롭 미리보기, 스냅 어시스트·스냅 그룹.
- **Alt+Tab 창 전환 HUD**(앱이 지정한 아이콘 또는 설치된 앱 아이콘, 없으면 첫 글자 배지)와 **프로스트 OSD 알약**(작업 공간·배치·설정 다시 읽기·고정·떠 있음·확대 배율 표시). 화면이 여럿이면 나타날 때 포인터가 있는 화면 한 곳에만 표시합니다([여러 화면에서 창이 열리는 곳](#여러-화면에서-창이-열리는-곳) 참고).
- **제스처:** 터치패드 3·4손가락 스와이프(오버뷰 열기·닫기, 다음·이전 작업 공간; 보기 전환 레이아웃의 3손가락 가로 스와이프는 뷰포트 이동), 클라이언트에는 `pointer-gestures`로 스와이프·핀치·홀드 전달, 터치·태블릿 입력.
- **핫 코너·화면 확대:** 아래 절.
- **화면 낭독기 키보드 연동:** Orca가 Wayland에서 쓰는 `org.freedesktop.a11y.KeyboardMonitor`를 네이티브 세션에서 제공하고, Super+Alt+S(`toggle-screen-reader`)로 낭독기를 켜고 끕니다. 기본으로 컴포지터가 실행한 낭독기만 키를 받고, 잠금 중에는 아무 키도 넘기지 않습니다. 보안 모델과 한계는 [COMPOSITOR-SCREEN-READER.ko.md](compositor/COMPOSITOR-SCREEN-READER.ko.md).
- **고정 키·바운스 키:** 둘 다 기본으로 꺼져 있고 `[accessibility]`에서 켭니다. `sticky_keys = true`이면 Shift·Ctrl·Alt·Super·AltGr를 누른 채로 있지 않아도 됩니다. 한 번 눌렀다 떼면 다음 키 하나(또는 마우스 클릭 한 번)까지 눌린 것으로 유지되고, 두 번 누르면 잠기며, 세 번째에 풀립니다. 여러 조합 키를 차례로 눌러 함께 걸 수 있고, 조합 키를 누른 채 다른 키를 누르면 평소대로 동작합니다. Caps Lock·Num Lock은 그대로입니다. 켜져 있는 동안 Super만 눌렀다 떼면 `super_tap_command`를 실행하지 않고 Super가 걸립니다. `bounce_keys_ms`(0~2000, 0은 끔)는 같은 키를 뗀 뒤 그 시간 안에 다시 눌린 입력을 무시합니다(키 반복은 그대로). 걸리거나 잠긴 조합 키는 화면 잠금·잠금 해제·설정 다시 읽기 때 모두 풀립니다. 컴포지터 단축키와 VT 전환에도 그대로 적용되며, 가상 키보드 입력에는 적용하지 않습니다. 걸리거나 잠긴 조합 키는 셸이 화면 위쪽에 작게 보여 주고(아래 고정 키 IPC), 두 설정은 제어 센터의 기기 정보 › 키보드 접근성에서 켜고 끌 수 있습니다.
- **느린 키:** `[accessibility] slow_keys_ms`(0~2000, 기본 0은 끔)를 주면 키를 그 시간만큼 누르고 있어야 입력됩니다. 그 전에 뗀 키는 눌림도 뗌도 어디에도 전달하지 않습니다. 시간이 차면 그 순간 눌린 것으로 전달하고, 그 뒤로는 보통 키와 같아서 키 반복과 뗌이 그대로 갑니다. 조합 키를 포함한 모든 실제 키에 적용하므로 단축키도 키마다 그 시간만큼 눌러야 합니다. 바운스 키와 고정 키보다 먼저 걸러서, 받아들인 키만 그 둘과 컴포지터 단축키·VT 전환·화면 읽기·앱에 보입니다. 기다리던 키는 화면 잠금·잠금 해제·설정 다시 읽기·키보드 제거 때 버리고, 다시 눌러야 합니다. 가상 키보드 입력(화면 자판)은 기다리지 않습니다. 같은 제어 센터 화면에서 0.05초 단위로 1초까지 정합니다. 키가 받아들여졌다는 소리나 화면 표시는 아직 없습니다.
- **마우스 키:** `[accessibility] mouse_keys = true`(기본 `false`)이면 숫자 키패드가 숫자를 입력하지 않고 포인터를 움직입니다. Num Lock 상태와 자판 배열에 상관없이 실제 키패드 키로 판단합니다. 5 둘레의 여덟 키(7·8·9·4·6·1·2·3)가 방향이고, 한 번 누르면 1픽셀, 0.25초 넘게 누르고 있으면 계속 움직이며 1.5초에 걸쳐 초당 40픽셀에서 800픽셀까지 빨라집니다. 방향 키 둘을 함께 누르면 합쳐지고 반대 방향은 상쇄됩니다. 5는 누르는 동안 버튼을 누르고(클릭), +는 두 번 클릭, 0은 버튼을 누른 채로 두어 끌기를 시작하고, .은 눌린 버튼을 모두 놓습니다. /·*·-로 5·0·+가 쓸 버튼을 왼쪽·가운데·오른쪽으로 고릅니다. 키패드 Enter와 숫자 줄은 평소대로 입력됩니다. 움직임과 클릭은 마우스와 같은 경로로 들어가므로 고정 키로 걸어 둔 조합 키는 클릭에 쓰이고(포인터를 옮기는 키는 걸린 조합 키를 쓰지 않음), 포인터 잠금·가두기와 화면 잠금도 마우스와 같게 적용됩니다. 느린 키 다음, 바운스 키·고정 키보다 먼저 걸러서, 마우스 키가 가져간 키는 컴포지터 단축키·화면 읽기·앱에 보이지 않고 바운스 키도 적용되지 않습니다. 따라서 켜 둔 동안에는 키패드를 쓰는 단축키와 화면 읽기(Orca 데스크톱 배열)의 키패드 명령을 쓸 수 없습니다. 0으로 눌러 둔 버튼과 진행 중인 움직임은 화면 잠금·잠금 해제·설정 다시 읽기·키보드 제거 때 끝납니다. 가상 키보드 입력은 포인터를 움직이지 않습니다. 같은 제어 센터 화면에서 켜고 끕니다. 속도와 가속 시간은 아직 설정으로 바꿀 수 없습니다.
- **Night Light:** `zwlr_gamma_control_manager_v1`로 출력별 감마 램프를 받아 적용하고 VT 전환·재개 뒤 다시 적용합니다.

### 출력·세션·제어

- **DRM/KMS 세션:** `native-session` 기능으로 libseat·libinput·GBM·udev 경로, 다중 출력(`--native-multi-output`), 실행 중 화면 추가·제거와 다중 출력 VT 복귀, DRM lease, VKMS 기반 시험 경로. 로그인 경로 `marshmallow-session --native`는 `--native-output auto auto --native-gbm --input-auto --native-resume`으로 시작합니다.
- **화면 인계와 VT 복귀:** 세션 소유자는 fbcon·Plymouth·로그인 관리자가 켜 둔 CRTC와 plane을 기본으로 넘겨받습니다. VT 복귀도 항상 넘겨받으며, 인계 modeset은 같은 atomic 커밋에서 남은 커서·오버레이 plane을 떼고 primary plane 회전을 초기화합니다. `--require-idle-output`은 전용 시험 장치에서 예전처럼 거부하고, `--allow-active-takeover`는 호환용으로만 남아 있습니다.
- **KMS 오류 복구:** 렌더 실패, flip 거절, 3초 flip watchdog, 커넥터 분리 하나로 세션을 끝내지 않습니다. 오류가 난 출력만 멈추고 50 ms부터 최대 2초까지 늘어나는 간격으로 modeset을 다시 적용합니다. `EBUSY`·`EAGAIN`·`EINTR`은 일시적 거절로 보고 오류로 세지 않습니다. primary 화면이 분리되면 CRTC를 끄고 세션을 유지하고, 다른 화면이 있으면 창과 주 화면 역할을 넘깁니다. 같은 모드로 다시 연결되면 되살립니다. 원래 모드 없이 다시 연결된 화면은 설정한 모드, 같은 해상도의 가장 가까운 주사율, 화면의 선호 모드 순으로 골라 그 출력을 그대로 다시 켭니다(쓸 수 있는 모드가 없을 때만 꺼진 채로 둡니다). 추가 출력도 같은 방식으로 다시 켜고, 추가 출력은 분리되거나 계속 실패하면 그 출력만 제거합니다. 프레임 하나 없이 9번 연속 실패한 primary 출력, GPU 제거, lease 취소는 지금도 세션을 끝냅니다.
- **절전 뒤 복귀:** 시스템 절전은 libseat 세션을 멈추지 않으므로, 컴포지터가 시스템 버스에서 logind의 `PrepareForSleep` 신호를 따로 받습니다(현재 `org.freedesktop.login1` 소유자가 보낸 신호만 받습니다). 잠들기 직전에는 눌린 키·버튼을 모두 떼고 grab을 끝내, 깨어난 뒤 앱에 키가 눌린 채 남지 않게 합니다. 깨어나면 끈 화면(DPMS)을 다시 켜고, 켜져 있던 모든 출력에 마지막으로 보여 준 버퍼로 전체 modeset을 다시 커밋하고, 감마 램프와 VRR 설정을 다시 적용한 뒤 커넥터를 다시 탐색합니다. 그 사이 꽂거나 뺀 화면은 핫플러그와 같은 방식으로 처리합니다. 이 커밋이 실패하면 위 KMS 오류 복구 경로로 넘어갑니다. 분리돼 꺼둔(park) 출력과 이미 복구를 기다리는 출력은 건너뜁니다. 절전 중 VT가 바뀌었다면 libseat 복귀가 출력을 새로 만듭니다. 시스템 버스나 logind가 없으면 이 처리만 빠지고 세션은 그대로 동작합니다. VRR은 이제 모든 modeset 커밋에 현재 설정값(`VRR_ENABLED`)을 함께 실어, 복귀·복구 뒤에도 유지되고 다른 컴포지터가 켜 둔 값이 남지 않습니다.
- **터치·펜 화면 매핑:** 터치스크린·펜·절대 좌표 포인터를 장치마다 알맞은 출력에 놓습니다. 자세한 순서는 아래 [터치·펜 입력의 출력 매핑](#터치펜-입력의-출력-매핑)을 참고하세요.
- **VRR:** 출력별 `adaptive_sync`(`off`·`on`·`fullscreen`), `wlr-output-management`와 IPC에 반영.
- **하드웨어 커서 plane:** 가능한 출력에서 커서를 plane에 올리고, 확대·포인터 제한·변환·`MARSHMALLOW_SOFTWARE_CURSOR`일 때는 소프트웨어 커서로 돌아갑니다.
- **직접 스캔아웃:** 네이티브 KMS 출력(GBM 스캔아웃 버퍼를 쓸 때, 주 출력과 추가 출력 모두)에서 그 출력을 차지한 전체화면 창 하나가 화면을 정확히 덮는 불투명 DMA-BUF를 보내면, 그 버퍼를 합성하지 않고 primary plane에 바로 올립니다. 잠금·오버뷰·HUD·애니메이션·확대·Overlay 레이어·소프트웨어 커서가 있거나, 창에 하위 표면·팝업·대화상자·서버 측 장식·자르거나 늘리는 viewport가 있거나, 버퍼 크기·변환·배율·plane 형식이 맞지 않으면 평소처럼 합성합니다. Top 레이어(상단 바 등)는 전체화면 창 아래에 그려지므로 막지 않습니다. 클라이언트 버퍼를 KMS 프레임버퍼로 가져오고 TEST_ONLY 커밋으로 확인한 뒤에만 page flip을 걸며, 가져오기나 TEST_ONLY가 실패한 형식(fourcc·modifier)은 그 출력에서 다시 시도하지 않고 합성합니다. 화면에 올린 버퍼는 다른 프레임이 그 자리를 대신할 때까지 참조를 쥐고 있어서(`wl_buffer.release`도 그때 보냄) 앱이 화면이 읽는 중인 버퍼를 다시 쓰지 않습니다. 이 프레임의 presentation 피드백은 `zero_copy`로 알립니다. 판정은 출력마다 그 출력의 모드와 primary plane 형식으로 따로 하고, 한 출력에서 실패한 page flip은 그 출력만 렌더 오류처럼 복구합니다. IPC `outputs`의 `direct_scanout`은 출력마다 마지막 프레임이 이 경로로 표시됐는지를 알려 줍니다. dmabuf 피드백을 요청한 앱 가운데 네이티브 KMS 출력(주 출력과 추가 출력 모두)의 전체화면 창에는 기본 tranche 앞에 스캔아웃 tranche(그 출력의 KMS 장치, `scanout` 플래그, 그 출력의 primary plane과 렌더러가 함께 받는 형식)를 보내서, 앱이 화면에 바로 올릴 수 있는 버퍼를 고르게 합니다. 어느 출력의 피드백을 받는지는 표면의 주 스캔아웃 출력으로 정하므로, 창이 다른 출력으로 옮겨 가면 새 출력의 피드백을 받습니다. 전체화면에서 나오면 기본 피드백으로 되돌립니다. 추가 출력의 피드백은 출력마다 따로 만들어 두고, 그 출력의 KMS 장치·모드·primary plane 형식이 바뀌면(직접 스캔아웃에 실패해 형식을 포기한 경우 포함) 다시 만들며, 출력이 사라지면 함께 버립니다. 스캔아웃 tranche를 만들 수 없는 추가 출력(네이티브가 아니거나 plane과 렌더러가 함께 받는 형식이 없음)에서는 주 출력의 기본 피드백을 보내서, 주 출력에서 전체화면이던 창이 옮겨 와도 주 출력의 스캔아웃 tranche가 남지 않게 합니다.
- **Explicit sync:** 아래 [explicit sync](#explicit-sync-linux-drm-syncobj-v1) 절 참고.
- **IPC:** 사용자 런타임 디렉터리의 JSON 요청/응답 소켓(`status`·`outputs`·`windows`·`workspaces`·`reload`·`action`)과 줄 단위 JSON(NDJSON) `subscribe` 스트림.
- **입력 상태 IPC:** `status` 응답 끝에 `tablet_mode`(태블릿 모드 스위치가 켜짐), `touch_present`(터치 화면이 하나 이상 연결됨), `pointing`(마지막으로 가리킨 장치: `"pointer"`·`"touch"`·`"pen"`), `text_input_active`(키보드 포커스를 가진 앱이 글자 입력을 켜 둠)가 있습니다. 넷 중 하나라도 바뀌면 `subscribe` 스트림에 네 값을 모두 담은 `{"event":"input",...}` 한 줄이 나옵니다. 셸이 화면 키보드를 띄울 때를 정하는 데 씁니다. 입력한 글자, 주변 글, 커서 위치는 내보내지 않으며, 화면이 잠겨 있으면 `text_input_active`는 항상 `false`입니다. 한계: `tablet_mode`는 스위치가 처음 바뀔 때까지 `false`이고, text-input v3 앱(GTK·Qt)은 fcitx5 같은 입력기가 연결되어 있을 때만 `text_input_active`에 잡힙니다(text-input v1 앱은 입력기 없이도 잡힘). 키보드 입력과 컴포지터가 스스로 옮긴 포인터는 `pointing`을 바꾸지 않습니다.
- **고정 키 IPC:** `status` 응답에 `"sticky_keys":{"enabled":…,"latched":[…],"locked":[…]}`가 있고, 셋 중 하나라도 바뀌면 `subscribe` 스트림에 세 값을 모두 담은 `{"event":"sticky_keys",...}` 한 줄이 나옵니다. `enabled`는 `sticky_keys` 설정이고, `latched`는 다음 키 하나까지 걸린 조합 키, `locked`는 다시 누를 때까지 잠긴 조합 키입니다. 이름은 `shift`·`ctrl`·`alt`·`super`·`altgr`·`meta`·`hyper`이며 항상 이 순서입니다. 누르고 있을 뿐인 조합 키와 일반 키는 내보내지 않습니다. 화면이 잠겨 있는 동안에는 두 목록이 항상 비어 있어, 암호와 함께 누른 조합 키가 밖으로 나가지 않습니다. 설정이 꺼져 있으면 `enabled`가 `false`이고 두 목록이 비어 있습니다.
- **마우스 키 IPC:** `status` 응답에 `"mouse_keys":{"enabled":…,"button":"…","held":[…]}`가 있고, 셋 중 하나라도 바뀌면 `subscribe` 스트림에 세 값을 모두 담은 `{"event":"mouse_keys",...}` 한 줄이 나옵니다. `enabled`는 `mouse_keys` 설정이고, `button`은 키패드가 누르는 버튼(`/`·`*`·`-`로 고른 것), `held`는 `0`으로 눌러 둔 뒤 `.`으로 놓을 때까지 눌려 있는 버튼입니다. 이름은 `left`·`middle`·`right`이며 항상 이 순서입니다. 포인터 이동과 `5`·`+`의 클릭은 내보내지 않습니다. 설정이 꺼져 있으면 `enabled`가 `false`, `button`이 `left`이고 `held`가 비어 있습니다. 셸은 이 값으로 고정 키 표시에 눌러 둔 버튼("왼쪽 버튼 고정")과 왼쪽이 아닌 선택 버튼("오른쪽 버튼")을 함께 보여 줍니다.
- **프레임 시간 계측:** IPC `stats`가 출력별 렌더 시간, 표시 지연, 표시된 프레임 사이 간격의 p50·p95·p99·최댓값과 놓친 vblank 수를 돌려주고 `stats reset`이 새 측정 구간을 시작합니다. 출력마다 최근 8192개 표본만 고정 크기로 보관합니다. 사용법과 한계는 [COMPOSITOR-EVALUATION.ko.md](compositor/COMPOSITOR-EVALUATION.ko.md#전용-컴포지터-프레임-시간)에 있습니다.
- **현재 단축키 조회:** IPC `binds`(`marshmallow-compositor msg binds`)가 지금 적용된 키 바인딩을 JSON 한 줄로 돌려줍니다. 기본 바인딩과 `[[binding]]`을 합친 실제 목록이라 `reload` 뒤에는 새 설정을 따르고, `status`처럼 잠금 중에도 응답합니다. 형식은 `{"ok":true,"binds":[{"keys":"Super+Q","action":"close","default":true}, …],"super_tap":null}`이며 순서는 설정이 합쳐진 순서(기본 바인딩, 그다음 사용자 바인딩)입니다. `keys`와 `action`은 설정 파일에 그대로 다시 쓸 수 있는 표기로 `--list-bindings`와 같습니다(키 이름은 xkbcommon 표기라 Page Up은 `Prior`, Page Down은 `Next`). `default`는 기본 바인딩과 같은지를 뜻합니다. 명령을 실행하는 바인딩은 `"action":"spawn"`만 알려 주고 명령줄은 내보내지 않습니다. 명령이 정확히 마시멜로 셸 호출(`qs ipc [--path 파일] call marshmallow 함수 [인자]`)일 때만 함수 이름과 짧은 인자 하나를 `shell`(예: `"toggleApps"`, `"capture region"`)로 덧붙입니다. `super_tap`은 `super_tap_command`가 없으면 `null`, 있으면 `{"action":"spawn"}`이고 셸 호출이면 `shell`이 붙습니다. 셸의 [단축키 안내](../companion-shell/ShortcutGuide.qml)가 이 응답으로 실제 키를 보여 줍니다.
- **키 떼기와 단축키 편집:** `[[binding]]`에 `action = "none"`을 쓰면 그 키에는 아무 동작도 묶이지 않습니다. 기본 바인딩과 사용자 바인딩을 합친 뒤(같은 키는 마지막 선언이 이김) 마지막 선언이 `none`인 키를 목록에서 빼므로, 기본 키도 뗄 수 있고 그 키는 앱으로 그대로 전달되며 `binds`와 `--list-bindings`에도 나오지 않습니다. `none` 뒤에 같은 키를 다시 선언하면 그 선언이 이깁니다. `none`에 `command`를 쓰면 다른 동작처럼 설정 오류이고, `none`은 IPC `action`으로 실행할 수 있는 동작 이름이 아닙니다. `none` 항목도 `[[binding]]` 1024개 한도에 포함됩니다. 셸의 단축키 안내에서 키를 바꾸면 [`shortcut_settings.py`](../companion-shell/standalone/shortcut_settings.py)가 설정 파일 **맨 끝**의 아래 구역 하나만 고칩니다.

  ```toml
  # >>> marshmallow shortcut editor (managed block; put your own bindings above)
  [[binding]]
  keys = "Super+W"
  action = "close"
  [[binding]]
  keys = "Super+Q"
  action = "none"
  # <<< marshmallow shortcut editor
  ```

  구역 밖의 내용은 바이트 단위로 그대로 둡니다(마지막 줄에 줄바꿈이 없으면 한 번 붙입니다). 구역이 파일에서 마지막 바인딩 선언이라 구역의 내용이 이깁니다. 직접 쓰는 `[[binding]]`은 구역 위에 두세요. 구역 아래에 `[[binding]]`이 있거나, 표시 줄이 하나만 남았거나 둘 이상이거나, 구역 안을 손으로 고쳐 읽을 수 없으면 도우미는 파일을 건드리지 않고 이유(`block-not-last`·`markers-damaged`·`block-damaged`)만 알립니다. 바인딩이 아닌 표(`[input]` 등)가 구역 아래에 생기면 다음 변경 때 구역을 다시 맨 끝으로 옮깁니다. 키를 옮기면 구역에 새 키 항목과, 원래 키를 떼는 `none` 항목이 함께 들어갑니다. `spawn` 바인딩의 명령은 이 파일에 적힌 것만 그대로 복사하며 어떤 응답에도 넣지 않습니다. 명령을 파일에서 읽을 수 없는 `spawn` 키(기본 Super+Return 등)는 옮기지 않습니다. 글자·숫자·Tab·Enter·방향키처럼 입력에 쓰는 키는 Super·Ctrl·Alt 중 하나와 함께일 때만 새 키로 받습니다. 변경은 [포인터 설정](../companion-shell/standalone/pointer_settings.py)과 같은 절차를 따릅니다: 임시 파일에 쓰고 `--check-config`로 확인한 뒤 이름을 바꿔 넣고 `reload`를 요청하며, 적용에 실패하면 이전 파일로 되돌립니다. 그 사이 파일이 바뀌었으면(`--expected` 리비전 불일치) 아무것도 쓰지 않습니다. 안전 모드에서는 바꾸지 않습니다. 명령줄: `shortcut_settings.py get`, `move --from "Super+Q" --to "Super+W" [--take-over]`, `unbind --keys "Super+Q"`, `reset --keys "Super+W"`, `reset-all`. 응답은 JSON 한 줄이며 실패 이유는 `key-in-use`·`not-editable`·`unsafe-keys`·`too-many-bindings`·`conflict`·`config-rejected`·`reload-failed` 같은 고정된 코드입니다. `--take-over` 없이 이미 다른 동작에 쓰이는 키로 옮기려 하면 `key-in-use`로 거절하고, 주면 그 동작은 그 키를 잃습니다. 구역을 통째로 지우거나 `reset-all`을 실행하면 편집 전 상태로 돌아갑니다. 한계: 실제 세션에서 사람이 눌러 확인하지 않았습니다.
- **연결된 입력 장치 조회:** IPC `input-devices`(`marshmallow-compositor msg input-devices`)가 네이티브 세션에 연결된 libinput 장치를 이름별로 JSON 한 줄로 돌려줍니다. 형식은 `{"ok":true,"devices":[{"name":"ELAN0001:00 04F3:3140 Touchpad","kind":"touchpad","supports":["tap_to_click","natural_scroll","disable_while_typing","left_handed","accel_speed","accel_profile"],"configured":false}]}`이고 이름순입니다. 이름이 같은 장치 여러 대는 한 줄로 합칩니다(설정 항목도 이름 하나를 같이 씁니다). `kind`는 `touchpad`·`mouse`·`touchscreen`·`tablet`·`keyboard`·`other` 가운데 하나로 libinput capability에서 정합니다(포인터이면서 탭을 지원하면 `touchpad`, 그 밖의 포인터는 트랙포인트·트랙볼도 `mouse`). `supports`는 여섯 가지 포인터 설정 가운데 그 장치가 받을 수 있는 것만 담고(`accel_profile`은 두 프로필을 모두 지원할 때만), `configured`는 그 이름의 `[[input_device]]` 항목에 포인터 설정이 하나라도 있는지입니다. 이름 말고는 장치에 대해 아무것도 내보내지 않으며(경로·일련번호·제조사 번호 없음), 이름은 `[[input_device]]`의 `name`으로 쓸 수 있는 것만 최대 64개까지 나옵니다. `status`처럼 잠금 중에도 응답하고, 중첩(winit)·headless 세션처럼 libinput 장치가 없으면 `devices`는 빈 배열입니다. VT를 떠난 동안에는 목록이 비고 돌아오면 다시 채워집니다. 셸의 [마우스·터치패드 설정](../companion-shell/PointerSettingsCard.qml)이 이 응답으로 기기 목록을 보여 줍니다. 설정 항목은 아래 [장치별 포인터 설정](#장치별-포인터-설정)을 참고하세요.
- **입력기:** `text-input-v3`·`input-method-v2`·가상 키보드와 세션 검증. Chrome·Electron이 쓰는 `text-input-v1`은 `input-method-v2`(fcitx5)에 연결합니다([동작과 확인 방법](compositor/COMPOSITOR-TEXT-INPUT-V1.ko.md)).

### 핫 코너와 화면 확대

- **핫 코너(`hot_corner_overview`, 기본 켜짐):** 포인터가 출력 왼쪽 위 4×4 px 구역에 **밖에서 들어올 때** 오버뷰를 토글합니다. 24 px 넘게 벗어나야 다시 장전되고, 600 ms 재발동 대기 시간이 있습니다. 설정이 꺼져 있거나 세션이 잠겼거나, 포인터 버튼을 누르고 있거나 포인터 grab 중이거나, 그 출력에 전체화면 창이 있거나, Alt+Tab HUD가 열려 있거나, 드래그 스냅 미리보기 중이면 동작하지 않고 장전도 해제됩니다.
- **화면 확대(접근성):** `zoom-in`·`zoom-out`·`zoom-reset`, 기본 단축키 Super+Alt+`=`/`-`/`0`(Super+`-`는 스크래치패드가 쓰므로 피했습니다). 배율은 1.0~4.0을 0.25 단위로 움직이고 변경할 때마다 `Zoom 150%` 같은 OSD가 뜹니다. 렌더러가 완성된 장면을 포인터 위치를 고정점으로 확대하므로 포인터 핫스폿은 화면에서 움직이지 않고 시야가 출력 밖으로 나가지 않습니다(검은 띠 없음). OSD·Alt+Tab HUD는 확대된 화면 안에 보이도록 배치됩니다. 세션 잠금 중에는 배율을 무시하고(잠금 화면은 항상 100%) 확대 단축키도 동작하지 않으며, 확대 중에는 하드웨어 커서 plane과 직접 스캔아웃 판정이 꺼집니다. 다중 출력에서는 배율이 하나이며 **포인터가 있는 출력**에만 적용됩니다. 포인터를 다른 출력으로 옮기면 같은 배율이 그 출력으로 따라가고 떠난 출력은 100%로 돌아가며, 포인터가 없는 출력은 항상 평소대로 그려집니다. 하드웨어 커서 plane과 직접 스캔아웃도 확대된 출력에서만 꺼집니다. 터치스크린과 태블릿 펜 같은 절대 좌표 입력은 확대된 출력에서 렌더러가 쓰는 것과 같은 배율·고정점·출력 안 고정(clamp)의 정확한 역변환(`zoom::OutputZoom`)을 거쳐 장면 좌표로 바뀌므로, 탭과 펜은 손가락 아래에 **보이는** 창과 위치에 닿습니다. 확대 고정점은 계속 포인터이며 터치나 펜은 포인터를 움직이지 않으므로 확대된 시야도 옮기지 않습니다(누르는 동안 화면이 손가락 아래에서 흔들리지 않습니다). 확대되지 않은 출력과 100%에서는 좌표가 그대로이고, 상대 포인터 이동과 절대 좌표 포인터(포인터 자체가 고정점이라 변환이 필요 없음)도 바뀌지 않습니다. 접촉 도중 포인터가 움직이거나 배율이 바뀌면 그 뒤 샘플은 새로 보이는 화면 기준으로 변환됩니다. 배율 OSD는 [다른 OSD와 같은 규칙](#여러-화면에서-창이-열리는-곳)으로 처음 뜰 때 포인터가 있는 출력에 표시되고, 사라지기 전까지 포인터를 따라 이동하지 않습니다. 사용자 스크린샷과 화면 캡처는 보이는 대로(확대된 상태로) 저장됩니다. 배율은 런타임 상태이며 설정 파일에는 저장하지 않습니다.

### 창 장식 모드 협상

`zxdg_decoration_manager_v1`을 쓰는 앱에는 다음 순서로 장식 모드를 정합니다. xdg-decoration을 쓰지 않는 앱은 프로토콜상 스스로 장식을 그리므로 서버 장식을 받지 않습니다.

1. 창에 맞는 `[[window_rule]] decoration_mode`가 있으면 그 값을 강제합니다. 사용자가 그 앱을 직접 지정한 것이므로 앱의 요청보다 우선합니다.
2. `[appearance] decoration_mode`가 `force-client` 또는 `force-server`이면 앱의 요청과 상관없이 그 모드를 씁니다.
3. 앱이 `set_mode`로 모드를 요청했으면 그 모드를 따릅니다. 장식을 그리지 않는 앱이 서버 장식을 요청하면 기본 설정에서도 마시멜로 제목 막대를 받고, 스스로 그리는 앱은 `server` 설정에서도 자기 장식을 유지합니다.
4. 요청이 없거나 `unset_mode`를 보냈으면 `[appearance] decoration_mode`의 `client`(기본값) 또는 `server`를 씁니다.

설정을 다시 읽으면 열린 창에도 다시 적용하며, 앱이 앞서 요청한 모드는 기억합니다. **바뀐 의미:** 예전에는 `[appearance] decoration_mode = "client"`/`"server"`가 앱 요청을 무시하고 모든 창에 강제됐습니다. 이전처럼 강제하려면 `force-client`/`force-server`를 씁니다. 창 규칙의 `client`/`server`는 예전과 같이 강제이며 `force-` 표기도 받습니다.

### 모달 대화상자 (xdg-dialog-v1)

GTK 4와 Qt 앱은 `xdg_wm_dialog_v1`으로 부모가 지정된 창을 모달 대화상자로 표시할 수 있습니다. 모달 표시는 `xdg_toplevel.set_parent`로 부모가 있는 창에만 의미가 있습니다.

- 부모 창에 화면에 매핑된 모달 대화상자가 있으면 부모는 잠깁니다. 부모를 클릭하거나 Alt+Tab, 방향 포커스, xdg-activation, 셸의 창 목록(wlr-foreign-toplevel-management), Overview로 활성화하면 부모 대신 대화상자를 올리고 키보드 포커스를 줍니다. 모달 대화상자가 여럿이면 가장 위의 것을, 모달이 겹쳐 있으면 가장 안쪽의 것을 고릅니다.
- 이미 열린 대화상자가 나중에 모달이 되면 그 순간 부모가 가진 키보드 포커스를 대화상자로 옮깁니다. 앱이 `unset_modal`을 보내거나 대화상자 객체를 없애면 부모는 다시 일반 창처럼 포커스를 받습니다.
- 모달 대화상자는 처음 매핑될 때 부모 창의 중앙에 열리고, 부모가 있는 화면의 사용 가능 영역 안으로 맞춥니다. `smart_placement = false`여도 같으며, 창 규칙의 `center`, 최대화, 전체화면 상태가 있으면 그쪽을 따릅니다.
- 한계: 포인터 입력 자체는 막지 않습니다. 부모 창 위의 포인터 이동과 버튼 이벤트는 여전히 부모 앱에 전달되며, 부모 앱이 스스로 무시합니다. 대화상자가 최소화되어 있으면 부모가 키보드 포커스를 잠시 가질 수 있고, 부모를 다시 활성화하면 대화상자를 복원합니다. 대화상자와 부모를 함께 최소화하거나 작업 공간을 함께 옮기지는 않습니다.

### Explicit sync (linux-drm-syncobj-v1)

NVIDIA 독점 드라이버처럼 dmabuf에 implicit fence를 달지 않는 드라이버와 최근 Vulkan 앱은
버퍼가 준비된 시점을 timeline syncobj로 알려 줍니다. 이 신호를 기다리지 않으면 앱이 아직
그리고 있는 버퍼를 합성해 깜빡임·찢김이 생길 수 있습니다.

- **광고 조건:** winit와 GLES headless·네이티브 KMS 백엔드가 dmabuf 전역을 만든 직후 렌더러의
  DRM 렌더 노드를 따로 열어 `DRM_CAP_SYNCOBJ_TIMELINE`과 `DRM_IOCTL_SYNCOBJ_EVENTFD`(Linux 6.6+)를
  확인합니다. 둘 다 되면 `wp_linux_drm_syncobj_manager_v1` 1을 광고하고, 아니면 이유를 로그에
  남기고 광고하지 않습니다. 렌더 노드가 없는 Pixman headless와 surfaceless 소프트웨어 EGL에는 없습니다.
  syncobj ioctl은 렌더 노드에서 허용되므로 DRM master가 필요 없습니다([`handlers/drm_syncobj.rs`](../compositor/src/handlers/drm_syncobj.rs)).
- **acquire:** dmabuf 커밋에 acquire point가 있으면 implicit fence 대신 그 지점이 신호될 때까지
  커밋 적용을 미룹니다(eventfd 이벤트 소스와 pre-commit 차단기, [`handlers/compositor.rs`](../compositor/src/handlers/compositor.rs)).
  차단기를 만들 수 없으면 경고를 남기고 기존 implicit fence 대기로 돌아갑니다. acquire point가 없는
  커밋은 이전과 같습니다. 그 표면만 멈추며 다른 창과 출력은 계속 그립니다.
- **release:** Smithay 0.7이 렌더러의 버퍼 참조가 모두 사라질 때(다음 버퍼 커밋으로 교체되거나
  표면이 없어질 때) `wl_buffer.release`와 함께 release point를 신호합니다. 렌더 경로는 이전과 같아
  버퍼 나이 기반 부분 다시 그리기(#2057)와 손상 추적에 바뀐 점이 없습니다.
- **검사와 프로토콜 오류:** acquire·release point 짝, 같은 timeline에서 release가 acquire보다 큰지,
  dmabuf가 아닌 버퍼는 Smithay가 프로토콜 오류로 거절합니다.
- **한계:** release point는 CPU에서 신호하며 GPU의 마지막 읽기 완료 fence와 묶지 않습니다(Smithay 0.7과
  현재 Smithay main도 같음). 앱이 버퍼를 다시 쓰는 시점은 다음 버퍼가 커밋된 뒤이므로 보통 문제가 없지만,
  실기기에서 확인하지 않았습니다. 직접 스캔아웃은 KMS가 버퍼를 놓을 때까지 `Buffer` 참조를 쥐고 있어서
  같은 release 경로를 씁니다.

### fifo와 commit-timing

Mesa의 Vulkan·EGL처럼 `wp_fifo_v1`을 쓰는 앱은 커밋마다 "이전 장벽이 풀릴 때까지 이 커밋을 미뤄 달라"고
요청하고, `wp_commit_timing_v1`을 쓰는 앱은 커밋에 화면에 나올 목표 시각을 붙입니다. Smithay 0.7이
관리 모드로 해당 커밋을 붙잡고, 언제 풀지는 [`frame_barriers.rs`](../compositor/src/frame_barriers.rs)가 정합니다.

- **프레임마다:** 한 출력이 프레임을 제출하면(손상이 없어도 frame callback을 보내는 같은 자리) 그 출력이 주
  스캔아웃 출력인 표면의 fifo 장벽을 풀고, 다음 프레임이 목표 시각에 더 가까운 타이밍 커밋을 풉니다.
  KMS는 page flip이 끝나야 다음 프레임을 그리므로 실제로는 vblank 간격입니다.
- **보이지 않는 표면:** 다른 작업 공간의 창, 개요에서 가려진 타일, 꺼지거나 일시 중지된 화면에 있는 표면은
  frame callback과 같이 1초에 한 번만 풉니다. 장벽을 세운 커밋이 들어오면 1초 뒤 깨어나는 타이머를 걸어,
  화면이 그려지지 않아도 장벽이 영원히 남지 않습니다.
- **목표 시각:** 미래 시각을 붙인 커밋이 들어오면 목표보다 두 프레임 앞서 깨어나 한 프레임을 그리게 하므로,
  화면이 가만히 있어도 커밋이 적용됩니다.
- **한계:** 목표 시각 정확도와 실제 Vulkan 앱(FIFO 표시 모드)의 프레임 간격은 실기기에서 확인하지 않았습니다.
  보조 출력은 그 출력에 그릴 것이 생길 때만 프레임을 그리므로, 그 출력에만 있는 fifo 앱은 커밋 자체가 만드는
  다시 그리기로 진행합니다.

## 검증 현황과 한계

AGENTS.md의 원칙대로 실행한 검사와 확인하지 못한 범위를 구분합니다.

**WSL2에서 확인한 것**

- Pixman headless: 단위 테스트(설정·창 관리 정책·렌더 장면·입력 경로·핫 코너·확대 수학과 확대 중 터치·펜 좌표), 실제 Wayland 클라이언트를 쓰는 프로토콜 시험(`tests/`), 픽셀 단위 캡처 비교(블러, 둥근 클리핑, 포커스 링·그림자, 확대 프레임).
- Mesa 소프트웨어 GLES: `#[ignore]` 처리된 GLES 시험(`cargo test --features native-session --test prototype_protocols gles -- --ignored`, 필요 시 `LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless`)으로 셰이더 클리핑·듀얼 커와세 블러 경로.
- Rust 1.80.1(MSRV) 컴파일 검사와 `RUSTFLAGS="-D warnings"`.

**확인하지 못한 것(실제 베어메탈 GPU·DRM·입력 장치 필요)**

- 실제 GPU/KMS에서의 출력 모드 설정, 다중 모니터, 핫플러그, VT 전환·절전 복귀, libseat/libinput 실제 장치 동작.
- VRR(`adaptive_sync`)의 실제 패널 동작, 하드웨어 커서 plane의 실제 표시, 직접 스캔아웃의 실제 GPU 동작(실기기에서는 시험하지 않았습니다. CI는 판정 단위 테스트와, 러너의 VKMS에서 KMS에 클라이언트 버퍼를 넘기는 코드만 시험합니다: dumb buffer로 만든 DMA-BUF 가져오기, 픽셀이 plane에 나가는지(CRC), 버퍼를 놓는 시점, TEST_ONLY 거절 뒤 복구([VKMS-TEST.ko.md](../compositor/VKMS-TEST.ko.md)). 컴포지터 전체와 실제 클라이언트를 거치는 경로, GPU가 할당한 modifier, 전환 시 화면 깨짐 여부는 여전히 실기기에서 확인해야 함).
- 감마 램프(Night Light)의 실제 CRTC 적용, 실물 터치패드 3·4손가락 제스처·태블릿·멀티터치 감도.
- explicit sync(`linux-drm-syncobj-v1`)의 실제 GPU 동작: 광고 판정, acquire 대기, release 신호를 NVIDIA 독점 드라이버·Mesa(AMD·Intel)·Vulkan 앱에서 확인하지 않았습니다. CI는 판정 로직과 "장치가 없으면 광고하지 않음"을 단위 테스트로 보고, QEMU 게스트의 virgl render node에서 광고, CPU가 신호하는 acquire 점까지 커밋을 막는 것, 바뀐 버퍼의 release 신호를 실제 클라이언트로 시험합니다([NATIVE-TWO-SCREENS-VM.ko.md](../compositor/NATIVE-TWO-SCREENS-VM.ko.md)). GPU가 신호하는 점, implicit fence가 없는 드라이버, release와 GPU 읽기의 경합은 여전히 실기기에서 확인해야 합니다.
- 실제 GPU에서의 프레임 시간·전력·블러 성능, 분수 배율 실기기 렌더 품질, XWayland 앱 호환성(외부 `xwayland-satellite`와의 실제 연동).


## 검증 기록 (0단계)

아래 수치는 최초 0단계 구현 당시의 기록입니다. 이후 실행 품질 변경의 검증 항목과
제약은 [실행 품질과 호환성 개선 기록](archive/COMPOSITOR-RUNTIME-QUALITY.ko.md) 및 해당 PR을 따릅니다.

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

처음 세운 단계별 계획과 참고 출처입니다. 현재는 1~5단계의 기능 대부분이 코드에 있고(네이티브 DRM/KMS 세션, 제스처·태블릿, 외부 `xwayland-satellite` 감독, screencopy, 셸 통합), 남은 일은 주로 실기기 검증입니다. 실제 상태는 [현재 구현 현황](#현재-구현-현황)과 [검증 현황과 한계](#검증-현황과-한계)를 기준으로 봅니다.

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

1. **DRM 출력 관리와 렌더 루프 재구성.** 다중 출력·핫플러그(`auto`일 때 연결된 모든 화면 켜기, 실행 중 화면 추가·제거, 다중 출력 VT 복귀)·출력 관리 프로토콜의 모드 변경과 화면 끄기·VRR·KMS 오류 복구 코드는 들어와 있지만 실기기에서 검증하지 못했습니다. 중첩 winit은 60 Hz 요청 기반 페이싱과 유효한 EGL 버퍼 나이를 이용합니다. 실제 DRM에는 출력별 vblank 일정, 손상 추적, 다중 GPU·modifier 협상, 핫플러그 시 창·레이어·잠금 화면 재배치가 필요하며, 잘못되면 화면 찢김·멈춤이 실기기에서만 드러납니다.
2. **세션·VT 전환과 잠금의 안전성.** libseat 일시 정지·재개 중 장치 재열기, 잠금 상태에서의 VT 전환, 잠금 클라이언트 사망 시 처리가 실제 보안 경계가 됩니다. 중첩 환경에서는 시험할 수 없어 별도 가상 머신·실기기 시험 경로가 필요합니다.
3. **입력 장치와 분수 배율.** libinput의 상대 이동·제스처·터치·태블릿 경로에서 기존 포인터 제약의 수명, 제스처 충돌, 좌표 변환(회전·배율 1.25 등)과 Qt 셸의 분수 배율 렌더 품질을 함께 검증해야 합니다. 한글 입력기와 키 반복·단축키 억제의 상호작용도 실제 키보드로 확인해야 합니다.


## 자유 창 위치 정렬 (크기 유지)

**Super+Ctrl+C**는 현재 포커스된 일반 창을 독·상단바의 exclusive zone을 제외한 사용 가능 영역의 중앙으로 옮깁니다. 크기를 바꾸는 기존 스냅과 달리 클라이언트에 크기 configure를 보내지 않습니다. 양쪽 축 중 창이 영역보다 큰 축은 왼쪽/위쪽에 맞춰 제목줄에 접근할 수 있도록 합니다. 중앙의 홀수 여백은 오른쪽/아래쪽에 1px 더 남깁니다.

추가 단축키는 `place-floating-top-left`, `place-floating-top`, `place-floating-top-right`, `place-floating-left`, `place-floating-center`, `place-floating-right`, `place-floating-bottom-left`, `place-floating-bottom`, `place-floating-bottom-right` 중 하나를 `[[binding]]`에 지정하면 됩니다. 중앙 이외의 기본 키는 기존 사용자 및 타일링 단축키와의 충돌을 피하기 위해 지정하지 않습니다. 잠금, 단축키 억제, 입력 grab, 레이어 포커스, 숨김, 스냅·최대화·전체화면 상태에서는 적용하지 않습니다. 스냅 창은 먼저 기존 일반 창 복원 동작으로 복원합니다. 화면이 여럿이면 창이 속한 화면의 사용 가능 영역을 기준으로 합니다. 키보드 중심 배치와 터치 중심 사용을 함께 발전시킬 기준은 [OS 경험 통합 계획](archive/DESKTOP-EXPERIENCE.ko.md)을 참고하세요.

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

기존 스냅 경로를 사용하므로 같은 영역의 단축키를 다시 누르거나 Super+Down으로 일반 창을 복원합니다(이름이 달라도 좌표가 같으면 같은 영역으로 판단). 기존 절반·사분면 스냅과 전환해도 최초 자유 창의 위치·크기를 유지합니다. 화면 크기나 패널 영역이 바뀌면 재계산하고, 영역이 너무 작거나 앱의 크기 힌트에 맞지 않으면 배치를 거부하거나 일반 창으로 복원합니다. 잠금·단축키 억제·입력 grab·전체화면 제한은 기존 스냅과 같습니다. 단축키와 아래의 Shift 드래그로 사용자 정의 영역을 선택할 수 있습니다. 화면이 여럿이면 단축키는 창이 속한 화면, 드래그는 놓을 때 포인터가 있는 화면의 영역을 씁니다.


### Shift 드래그로 사용자 정의 영역 선택

설정 파일의 **최상위**(다른 TOML 테이블보다 앞)에 `drag_snap_zones = true`를 지정하고 하나 이상의 `[snap_zones]` 영역을 정의하면, 창 이동 중 Shift만 누른 상태에서 포인터가 가리키는 영역을 기존 스냅 미리보기로 표시합니다. Shift를 누르거나 떼면 포인터가 정지한 상태에서도 미리보기가 바뀝니다. Shift를 누른 채 마지막 마우스 버튼을 놓으면 표시한 영역으로 스냅합니다. Shift를 먼저 떼면 기존 가장자리 스냅으로 돌아갑니다. Ctrl·Alt·Super를 함께 누른 경우도 일반 스냅 모드입니다. 기본값은 꺼짐이며 `drag_snap = false`는 두 모드 모두 끕니다.

최소 24 논리 픽셀 이동 후에만 후보가 생깁니다. 패널·독이나 영역 사이 빈 곳, 크기 제약이 맞지 않는 영역에서는 일반 창으로 남으며 다른 영역/가장자리로 자동 대체하지 않습니다. 영역이 겹치면 화면에서 가장 작은 사각형, 같은 면적이면 이름의 사전순이 우선합니다. 인접 영역의 공유 경계는 오른쪽/아래쪽 영역에 속합니다(반열린 구간). 미리보기와 최종 드롭은 같은 후보 함수와 기존 복원 경로를 사용하며, 미리보기는 창 간격(`inner_gap`·`outer_gap`)을 적용한 최종 위치를 그립니다. 잠금·포커스 상실·이동 취소로 미리보기를 제거하며 단축키 억제 중에는 사용자 정의 영역을 선택하지 않습니다. 마우스 이동 grab으로 배치하며, 화면이 여럿이면 포인터가 있는 화면의 사용 가능 영역(그 화면 레이어의 exclusive zone을 뺀 영역)을 기준으로 영역을 계산하고 미리보기도 그 화면에 표시합니다. 포인터가 어느 화면에도 없으면 창이 속한 화면을 씁니다.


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

현재 작업 공간의 비최소화 자유 창만 후보입니다. 이미 스냅된 창의 요청 영역과 겹치는 영역은 제외하며, 자유 창의 일시적인 겹침은 예약으로 보지 않습니다. 대상은 현재 스냅 종류의 반대 절반·다른 사분면 또는 현재 사용자 정의 프로필 영역입니다. 큰 영역 우선, 같은 영역에서는 위쪽 z-order부터 추천하며 최대 32개 후보 창을 검사합니다. 크기 제한에 맞지 않는 후보는 제외합니다. 변경된 포커스·영역·창 위치·크기 제한·잠금·grab에서는 추천을 무효화하고 승인 직전 다시 검증합니다. 기존 창은 이동시키지 않고 승인한 창의 최초 자유 위치를 유지합니다. 키보드 윤곽 미리보기와 아래의 카드 선택을 사용할 수 있습니다. 화면이 여럿이면 기준 창을 스냅한 화면에서 열립니다. 빈 영역은 그 화면의 사용 가능 영역(레이어 exclusive zone 제외)과 그 화면에 스냅한 창만으로 계산하고, 윤곽과 카드도 그 화면에만 그립니다. 후보는 그 화면에 일부라도 보이는 자유 창이며, 다른 화면에 걸친 창을 승인하면 그 화면으로 옮겨 스냅합니다. 다른 화면의 전체화면 창은 추천을 막지 않습니다. 추천 중 그 화면이 빠지거나 꺼지면 추천을 취소합니다.


### 스냅 어시스트 창 썸네일 선택

추천 영역 안에 현재 페이지의 실제 Wayland 창 내용을 비율 유지 축소한 카드(최대 6개)를 표시합니다. 카드가 작으면 열·행 수가 줄어들며 96×80 논리 픽셀 미만에서는 기존 윤곽 및 키보드 선택만 유지합니다. 주황색 강조는 현재 키보드 후보이며 Super+Alt+A로 다음 후보/페이지/영역을 순환할 수 있습니다. 수정 키를 누르지 않고 마우스 왼쪽 클릭을 하거나 단일 터치 탭을 카드 안에서 완료하면 해당 창을 배치합니다. 카드 밖 이동, 복수 접점, 다른 버튼, 잠금·포커스 상실·후보 무효화는 선택을 취소합니다. 일반 앱에는 카드 선택 press/release를 전달하지 않습니다. 상위 shell layer의 입력은 우선합니다. 썸네일은 기존 surface buffer를 재사용하며 별도 화면 캡처 파일, IPC, 썸네일 텍스처 캐시는 만들지 않습니다. 실제 창과 썸네일의 렌더 ID를 분리하고 대상 카드 경계로 클리핑합니다. 카드마다 표면 요소를 48개까지 그립니다. 카드는 추천이 열린 화면에만 그리고 입력도 그 화면 좌표로 판정합니다. 창 내용으로 식별하는 방식이며 제목·검색·접근성 UI와 실제 기기 입력 검증은 후속 범위입니다.

### 스냅 그룹

스냅 어시스트에서 추천을 승인해 배치하면 기준 창과 선택한 창을 같은 작업 공간의 그룹으로 묶습니다. 그룹의 창을 기준으로 다른 빈 영역을 채우면 새 창도 그 그룹에 들어갑니다. 한 세션에서 그룹을 최대 32개, 그룹당 창을 최대 32개까지 관리합니다. 컴포지터를 재시작하면 그룹은 초기화됩니다.

| 기본 키 | 설정 액션 | 동작 |
| --- | --- | --- |
| Super+Alt+G | `snap-group-next` | 현재 작업 공간의 보이는 그룹을 순환하며 멤버를 기존 순서대로 함께 올립니다. |
| 미지정 | `snap-group-minimize` | 포커스된 창이 속한 그룹의 보이는 멤버를 최소화합니다. |
| Super+Alt+R | `snap-group-restore` | 현재 작업 공간에서 가장 최근에 그룹으로 최소화한 창을 복원합니다. |
| Super+Alt+Shift+G | `snap-group-dissolve` | 포커스된 그룹을 해체하고 창 배치를 유지합니다. |
| Super+Alt+Shift+J | `snap-group-create` | 포커스된 스냅 창과 같은 작업 공간에서 변을 공유하는 스냅 창을 그룹으로 묶습니다. |
| Super+Alt+Shift+1…9 | `snap-group-move-to-workspace-1` … `snap-group-move-to-workspace-9` | 포커스된 그룹 전체를 지정한 작업 공간으로 이동합니다. |

수동 생성은 포커스된 창부터 같은 작업 공간의 보이는 미그룹 스냅 창을 위쪽 z-order부터 연결합니다. 길이가 있는 변을 공유해야 하며, 모서리만 닿거나 이미 선택된 영역과 겹치는 창은 제외합니다. 스냅 위치와 크기는 유지됩니다.

그룹 이동은 최소화된 멤버까지 한 번에 옮기며 현재 작업 공간에 머뭅니다. 그룹 내 상대 z-order, 스냅과 자유 위치 복원 정보, 그룹 최소화 복원 묶음을 유지합니다. 이동한 멤버는 원래 작업 공간의 바탕 화면 표시와 포커스 격리 복원 묶음에서 빠집니다. 목적지의 기존 창은 그대로 두므로 스냅 영역이 겹칠 수 있습니다.

Super+Alt+M은 포커스 격리에 계속 사용합니다. 그룹 최소화 키가 필요하면 `compositor.toml`에 다음과 같이 지정할 수 있습니다.

```toml
[[binding]]
keys = "Super+Alt+F1"
action = "snap-group-minimize"
```

그룹 복원은 해당 그룹 동작으로 최소화한 창만 복원합니다. 개별 최소화나 복원, 같은 앱 복원으로 처리한 창은 그 묶음에서 빠집니다. 바탕 화면 표시와 포커스 격리는 각각 자신의 묶음을 복원합니다. 창이 닫히거나 매핑이 해제될 때, 개별 창을 다른 작업 공간으로 이동할 때, 새로 배치하거나 일반 창으로 복원·최대화·전체화면 전환할 때 그룹에서 빠집니다. 창이 하나만 남으면 그룹은 해체되며 최소화된 창은 개별 복원으로 되돌릴 수 있습니다.

잠금 화면, 개요, 전체화면 창이 표시되거나 레이어에 키보드 포커스가 있을 때는 그룹 단축키를 사용할 수 없습니다. 입력 잡기(grab), 터치 또는 마우스로 진행 중인 카드 선택, 단축키 억제 중에도 사용할 수 없습니다.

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

Overview 카드의 이동·활성화·최소화는 기존 로컬 창 관리 경로를 사용합니다. Ctrl+Q 또는 카드 닫기는 같은 창에 두 번 확인한 뒤 정상 `xdg_toplevel.close`를 보냅니다. native 세션의 외부 창 제어는 해당 프로토콜의 권한과 옵션을 따릅니다. Overview는 포인터가 있는 한 화면에만 열리며, native의 실제 다중 모니터·물리 핫플러그에서의 동작은 별도로 확인해야 합니다.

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
  xdg-dialog-v1로 모달 표시를 한 대화상자는 `smart_placement = false`에서도 같은 방식으로 부모 중앙에 엽니다.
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
이 기능은 일반 창의 초기 배치 정책이며, 자동 타일링·스냅 그룹의 후속 PR을 대체하지
않습니다. 화면이 여럿이면 아래 [여러 화면에서 창이 열리는 곳](#여러-화면에서-창이-열리는-곳)에서
고른 화면 안에서만 자리를 찾고, 다른 화면의 창은 장애물로 세지 않습니다. 순수 기하 검증과 실제 xdg-shell 매핑 fixture 테스트를 추가했습니다.
실기기에서의 체감 및 CI 통과 여부는 PR의 검증 상태를 확인해야 합니다.

## 여러 화면에서 창이 열리는 곳

화면이 둘 이상이면 새 창은 다음 순서로 고른 화면 하나에 열립니다.

1. 부모 창이 있는 대화상자는 부모가 있는 화면.
2. 포인터가 화면 위에 있으면 그 화면.
3. 아니면 포커스된 창이 있는 화면.
4. 그래도 없으면 주 화면(첫 출력).

화면은 클라이언트가 `xdg_toplevel`을 만들 때 고르고, 첫 configure의 `configure_bounds`,
첫 매핑 전에 요청한 최대화·전체화면 크기, 첫 버퍼의 배치가 모두 같은 화면을 씁니다. 그 사이
포인터가 다른 화면으로 가도 창은 처음 고른 화면에 열립니다. 고른 화면이 그 사이 빠지면
매핑할 때 다시 고릅니다.

이미 열린 창은 자기 영역이 가장 많이 겹치는 화면에 속합니다. 반반이거나 어느 화면에도 걸치지
않으면 창 중심이 있는(또는 가장 가까운) 화면입니다. 숨겨진 작업 공간의 창과 최소화한 창은 숨겨질 때의
위치로 판단합니다. 각 창의 `configure_bounds`는 그 창이 속한 화면의 사용 가능 영역입니다.

출력을 지정하지 않은 레이어 표면(런처, 알림, 일부 패널)도 만들 때 같은 규칙으로 고릅니다. 포인터가
화면 위에 있으면 그 화면, 아니면 포커스된 창이 있는 화면, 그래도 없으면 주 화면에 붙습니다. 한 번
붙은 뒤에는 포인터를 옮겨도 그 화면에 남습니다. 출력을 지정한 레이어 표면은 지금처럼 그 화면에
붙습니다.

컴포지터가 직접 그리는 OSD 알약(작업 공간·배치·설정 다시 읽기·고정·떠 있음·확대 배율)과 Alt+Tab
HUD도 같은 규칙으로 화면을 고릅니다. 나타나는 순간 포인터가 있는 화면(포인터가 어느 화면에도
없으면 포커스된 창이 있는 화면, 그래도 없으면 주 화면) 한 곳에만 그립니다. OSD는 그 화면의 사용
가능 영역 아래 가운데에, HUD는 그 화면 가운데에 그 화면의 배율로 그리고, 다른 화면에는 그리지
않습니다. 떠 있는 동안에는 포인터를 옮겨도 화면을 바꾸지 않습니다. 보이는 OSD를 새 OSD가 대신할
때도 같은 화면에 남고, 완전히 사라진 뒤에 뜨는 OSD와 새로 연 HUD는 다시 포인터를 따릅니다. 떠
있던 화면이 빠지면 주 화면 역할을 맡은 화면으로 옮기며, 원래 화면이 돌아와도 사라질 때까지 그
자리에 머뭅니다. 스크린샷·화면 캡처와 직접 스캔아웃 판정도 화면마다 그 화면에 실제로 그린
OSD·HUD만 봅니다.

### 최대화·전체화면·스냅

- **최대화**는 창이 속한 화면의 사용 가능 영역을 채우고, 해제하면 원래 위치로 돌아갑니다. 복원
  위치를 화면 안으로 끌어올 때도 그 위치가 있는 화면을 기준으로 합니다.
- **전체화면**은 창이 속한 화면 전체를 덮습니다. 클라이언트가 `xdg_toplevel.set_fullscreen`이나
  wlr foreign-toplevel `set_fullscreen`에 출력을 지정하면 그 화면에 띄우고, 이미 전체화면인 창이
  다른 출력을 요청하면 그 화면으로 옮깁니다. 첫 매핑 전 요청이면 그 화면에 엽니다. 패널 위에
  그리기, 입력 판정, VRR은 화면마다 그 화면의 전체화면 창을 따로 봅니다.
- **키보드 스냅**(반쪽·네 모서리·사용자 영역)과 키보드 위치 프리셋·미세 이동은 창이 속한 화면의
  사용 가능 영역을 나눕니다.
- **드래그 스냅**(가장자리·모서리와 Shift 드래그 사용자 영역)은 놓는 순간 포인터가 있는 화면의
  가장자리와 사용 가능 영역을 씁니다. 창 대부분이 아직 다른 화면에 걸쳐 있어도 포인터가 있는 화면에
  붙습니다. 미리보기도 같은 후보 계산으로 그 화면에 표시합니다. 미리보기 사각형은 드롭과 같은
  함수로 계산하므로 `[appearance]`의 `inner_gap`·`outer_gap` 간격까지 반영한, 창이 실제로 놓일
  자리입니다. 그 화면의 스크린샷과 screencopy에도 화면에 보이는 그대로 미리보기가 들어갑니다. 드래그
  중 창은 포인터가 있는 화면 안에서 닿을 수 있는 범위로 제한되므로, 끌어서 다른 화면으로 옮길 수
  있습니다.
- 스냅한 화면은 창마다 기억합니다. 레이어의 exclusive zone이나 화면 배치가 바뀌어 다시 맞출 때
  그 화면 기준으로 다시 계산하고, 그 화면이 빠지면 창이 속한 화면으로 옮겨 계산합니다. 어느
  화면의 exclusive zone이 바뀌어도 다시 맞춥니다.
- **Snap Assist**는 기준 창을 스냅한 화면에서 열립니다. 그 화면의 사용 가능 영역에서 빈 자리를
  계산하고, 카드도 그 화면에만 그립니다. 고른 창은 다른 화면에 걸쳐 있어도 그 화면으로 옮겨
  스냅합니다. 그 화면이 빠지면 추천을 취소합니다.
- **자동 타일링**은 화면마다 따로 나눕니다. 창은 자기가 속한 화면의 사용 가능 영역(그 화면
  레이어의 exclusive zone을 뺀 영역) 안에서만 타일이 되고, 다른 화면의 창은 그 배치에 끼어들지
  않습니다. 한 화면에 최대화·전체화면 창이나 대화상자가 있거나 창의 최소 크기가 맞지 않아 나눌 수
  없으면 그 화면만 그대로 두고 다른 화면은 계속 나눕니다.
- 자동 타일링에서 타일 교환(`swap-tile-*`)과 다음·이전 타일 포커스(`focus-tile-next`/
  `focus-tile-previous`)는 포커스된 창이 있는 화면의 타일끼리만 오갑니다. 배치 순서에서 다른 화면의
  타일이 사이에 있어도 건너뛰고, 그 화면의 처음이나 끝 타일에서는 한 화면일 때처럼 멈추며 다른
  화면으로 넘어가지 않습니다.
- 타일이 된 창을 `move-to-output-next`/`move-to-output-previous`로 다른 화면에 보내면 원래
  화면에 남은 타일과 옮겨 간 화면의 타일을 모두 다시 나눕니다. 포인터가 그 창 위에 있었으면
  함께 옮깁니다. 끌어서 옮긴 창은 자유 창으로 남았다가 다음 배치 때 놓인 화면의 타일링에
  들어갑니다.
- 화면이 추가되거나 빠지면 영향을 받은 화면을 다시 나눕니다. 빠진 화면의 타일은 넘겨받은 화면의
  타일링에 합류하고, 그 화면이 돌아오면 원래 화면의 타일링으로 돌아갑니다. 타일은 주 화면 역할이
  아니라 화면 자체를 기억합니다.
- **작업 공간 일괄 배치**(`arrange-*`)와 보이는 창 타일 배치(`tile-visible`, `tile-main-stack`)는
  지금 쓰고 있는 화면 하나만 나눕니다. 포인터가 화면 위에 있으면 그 화면, 아니면 포커스된 창이 있는
  화면입니다. 그 화면에 속한 창만 대상이 되어 그 화면의 사용 가능 영역 안에 놓이고, 다른 화면의
  창은 움직이지 않으며 검사 대상에도 들지 않습니다. 포커스된 창이 그 화면에 있으면 그 창부터,
  아니면 그 화면의 맨 위 창부터 배치합니다. 배치한 화면은 창마다 기억하므로 레이아웃을 다시 맞출
  때도 그 화면에 남습니다. 화면이 하나면 지금과 같습니다.
- 전체화면 창은 그 창이 있는 화면의 일괄 배치와 보이는 창 타일 배치만 막습니다. 다른 화면의
  전체화면 창이 맨 위에 있거나 키보드 포커스를 가지고 있어도 그 창은 그대로 두고 지금 쓰고 있는
  화면을 배치할 수 있습니다.
  자동 타일링 켜기·끄기는 작업 공간 전체 모드이므로 지금처럼 어느 화면이든 맨 위 전체화면 창이
  있으면 동작하지 않습니다.
- **배치 복원**(`restore-arranged-windows`)과 **스냅 창 복원**(`restore-snapped`)도 지금 쓰고
  있는 화면의 창만 원래 floating 크기·위치로 되돌립니다. 다른 화면의 일괄 배치와 타일은 그대로
  남아 그 화면에서 따로 복원할 수 있습니다. 스냅 창 복원은 지금처럼 작업 공간의 자동 타일링도
  끄므로, 다른 화면의 자동 타일은 자리에 남지만 더는 자동으로 다시 나누지 않습니다. 스크롤
  뷰포트가 켜져 있으면 스냅 창 복원 시 뷰포트를 끄면서 해당 작업 공간의 모든 화면에서 최소화된
  열까지 함께 복원합니다. 지금 쓰고 있는 화면에 전체화면 창이 있으면 복원도 하지 않습니다.
- **스크롤 뷰포트**(페이지 뷰포트와 스트립)는 화면마다 따로 있습니다. 각 화면은 그 화면에 있는
  창만 열로 늘어놓고, 그 화면의 사용 가능 영역(그 화면 레이어의 exclusive zone 제외)을 나누며,
  스크롤 위치도 따로 가집니다. 화면 밖으로 밀려난 열은 다른 화면 위에 놓여 있어도 원래 화면의
  뷰포트에 속하고 그 화면 영역 밖에서는 그려지지도 클릭되지도 않습니다. 작업 공간의
  모드(뷰포트·스트립·열 수)는 지금처럼 작업 공간마다 하나이고 모든 화면에 함께 적용됩니다.
- 키보드 명령(열 포커스·페이지 이동·너비 조절·자리 바꾸기), 3손가락 스와이프, 경계 드래그와
  Shift 드래그 재정렬은 포커스된 창이 있는 화면의 뷰포트만 움직입니다. 왼쪽/오른쪽 열 포커스는 그
  화면의 끝에서 멈추고 다른 화면으로 넘어가지 않습니다. 슬라이드 애니메이션도 움직인 화면에만
  보이고, 다른 화면의 뷰포트는 스크롤 위치를 그대로 지킵니다(그 화면에서 마지막으로 쓴 열이 보이는
  위치).
- 새 창은 위 규칙으로 고른 화면의 뷰포트에 들어갑니다. 열을 다른 화면으로 옮기면
  (`move-to-output-next`/`move-to-output-previous`, 기본 Super+Alt+Shift+]/[) 그 화면의
  뷰포트로 옮겨 갑니다. 원래 화면의 뷰포트는 빈자리를 메우고, 옮겨 간 화면의 뷰포트는 그 열이
  보이도록 스크롤합니다.
- **집중 모드**(Super+Alt+M)는 포커스된 창이 속한 화면의 다른 창만 최소화하고, 화면마다 따로
  복원 묶음을 둡니다. 복원한 창은 주 화면이 아니라 숨기기 전 자기 화면의 위치로 돌아갑니다.
- 스냅 그룹은 같은 화면에 스냅한 창끼리만 묶입니다.

### 화면 순서와 배율을 바꿀 때

`[[output]]`은 게시된 화면 이름, 네이티브 주 화면의 실제 단자 이름, `*` 순으로 한 항목을
고릅니다. 예를 들어 `NATIVE-1`과 `eDP-1`이 같은 패널을 가리키면 `NATIVE-1` 설정이 우선합니다.
항목끼리 값을 합치지 않습니다. 설정 파일과 출력 관리 프로토콜에서 지정하는 화면 원점은 두 축
모두 −65536부터 65536까지입니다.

- 모니터를 추가할 때는 새 화면에만 설정을 적용합니다. 기존 화면에서 직접 바꾼 배율과 위치는
  유지됩니다. 잠금 중 보류한 설정은 잠금 해제 후 적용하며, 설정을 다시 읽어도 꺼 둔 화면은
  배치에 다시 넣지 않습니다.
- 두 화면의 위치를 바꾸면 창과 드래그 중이 아닌 포인터가 원래 화면을 따라갑니다. 최소화한 창,
  다른 작업 공간의 창, 최대화를 풀었을 때 사용할 위치도 함께 옮깁니다.
- 창·패널·잠금 화면과 하위 메뉴는 첫 버퍼가 도착하기 전부터 해당 화면의 분수 배율을 받습니다.
  패널이 첫 버퍼를 준비하는 사이 화면 크기가 바뀌면 새 크기를 다시 알립니다.
- 사용 중인 화면의 위치·배율·회전이나 모드가 바뀌면 영향을 받는 창 이동·크기 조절과 터치·펜
  입력을 취소합니다. 손을 뗄 때 다른 창이 클릭되지 않도록 남은 입력을 처리합니다.

### 화면이 빠지고 돌아올 때

화면이 분리되거나, 출력 관리(`wlr-output-management`)로 꺼지거나, 노트북 덮개에 가려지면 그
화면은 배치에서 빠지고 남은 화면 중 가장 가까운 화면이 내용을 넘겨받습니다.

- **창**: 그 화면에 가장 많이 걸쳐 있던 창(다른 작업 공간에 숨긴 창, 최소화한 창 포함)은 남은
  화면의 같은 상대 위치로 옮기고 사용 가능 영역 안으로 끌어옵니다. 자유 창이 남은 화면보다 크면
  맞게 줄입니다. 최대화·전체화면·스냅 창은 옮긴 화면에서 다시 맞춥니다. 대부분이 다른 화면에
  있던 창은 그대로 둡니다. 내장 패널이 꺼진 상태에서 마지막 외부 모니터를 뽑으면 창을 옮길
  수 있는 화면이 생길 때까지 위치를 기억합니다. 패널이 켜지면 보이던 창은 화면 안으로 옮기고,
  최소화한 창과 다른 작업 공간의 창은 다시 열었을 때 그 화면 안에 나타납니다.
- **스크롤 뷰포트**: 빠진 화면의 열은 가장 가까운 남은 화면의 뷰포트에 합쳐지고, 그 화면이 돌아오면
  아직 옮겨 간 화면에 있는 열은 돌아온 화면의 뷰포트로 돌아갑니다. 주 화면의 뷰포트는 주 화면
  역할을 따라갑니다.
- **레이어 표면**: 출력을 지정하지 않은 표면은 함께 옮깁니다. 출력을 지정한 패널은 그 화면과 함께
  숨고 키보드 포커스와 예약 공간을 반납합니다. 같은 이름의 화면이 돌아오면 다시 표시합니다.
- **자동 절전**: 보조 화면에서도 패널의 유휴 방지 요청을 반영합니다. 꺼진 화면에만 있는 창이나
  모든 화면 밖에 있는 창은 절전을 막지 않습니다.
- **잠금 화면**: 켜져 있는 화면에 잠금 클라이언트의 버퍼가 있어야 입력을 받습니다. 잠금 표면이
  사라지면 해당 화면을 검게 유지하고 다른 화면에 표시 중인 잠금 표면으로 포커스를 옮깁니다.
- **화면 캡처**: 화면을 끄거나 분리하면 그 출력에서 기다리던 캡처 요청을 종료합니다.
  해상도가 바뀌면 `ext-image-copy-capture` 클라이언트에 새 버퍼 크기를 알립니다.
- **포인터**: 빠진 화면 위에 있었으면 남은 화면의 같은 상대 위치로 옮깁니다. 이때 핫 코너는
  울리지 않습니다. 키보드 포커스는 남은 창 기준으로 다시 고릅니다.
- **주 화면 역할**: 주 화면이 빠지면 남은 화면이 주 화면 역할을 맡습니다. 출력을 지정하지 않은
  창과 팝업, 주 화면의 스크롤 뷰포트가 그 역할을 따릅니다. 빠진 화면의 자동 타일은 넘겨받은
  화면의 타일링에 합류합니다. 빠진 화면에 떠 있던 Alt+Tab HUD와 OSD는 새 주 화면으로 옮겨
  사라질 때까지 머뭅니다. Overview는 열 때 포인터가 어느 화면에도 없으면 주 화면을 쓰고,
  열려 있던 화면이 빠지면 닫힙니다. 잠금 중에는 켜져 있는 화면의 잠금 표면이 키보드 포커스를
  받습니다. 주 출력의 백엔드(DRM 장치, 입력 큐)는 그대로 두고 화면만 끄므로 세션은 이어집니다.
- **돌아올 때**: 화면이 다시 연결되거나 켜지면 마지막 위치에 다시 놓고(그 자리를 다른 화면이
  차지했으면 오른쪽 끝에), 옮겨 갔던 창이 아직 옮겨 간 화면에 있으면 원래 위치와 크기로 돌려
  놓습니다. 그 사이 사용자가 다른 화면으로 옮긴 창은 그대로 둡니다. 출력을 지정하지 않은 레이어
  표면도 돌아갑니다. 창이 여러 화면을 거치다가 작은 화면에서 처음 줄어든 경우에도 원래 화면으로
  돌아오면 줄어들기 전 크기를 복원합니다.
- **연결 상태를 읽을 수 없을 때**: 커널이 보조 모니터의 연결 상태를 일시적으로 확인하지 못하면
  그 출력과 창 배치를 유지합니다. 같은 탐색에서 다른 포트의 연결이 확인되면 그 화면은 추가합니다.
- **주 화면 끄기**: 다른 화면이 켜져 있으면 출력 관리로 주 화면도 끌 수 있습니다(네이티브
  세션만). 마지막으로 켜진 화면은 끌 수 없습니다. 이렇게 끈 주 화면은 핫플러그 이벤트가 와도
  저절로 켜지지 않습니다.
- **노트북 덮개**: 덮개를 닫으면 다른 화면이 켜져 있을 때만 내장 패널(`eDP`·`LVDS`·`DSI`)을
  끄고, 열면 다시 켭니다. 덮개를 닫은 채 외부 모니터를 연결하면 그때 패널을 끄고, 마지막 외부
  모니터를 뽑으면 패널을 다시 켭니다. 패널을 켜는 작업이 일시적으로 실패하면 간격을 늘려 다시
  시도합니다. 재시도 횟수를 소진한 뒤에도 다음 커넥터 탐색이나 VT 복귀 때 복구할 수 있습니다.
  덮개를 닫았을 때의 절전 동작은 logind 설정을 따릅니다.

두 개와 세 개의 headless 가상 출력으로 창 이동과 복원을 시험했습니다. 두 출력에서 Overview가
포인터가 있는 보조 화면에 열리고 주 화면의 픽셀은 그대로인지, 그 화면이 빠지면 닫히는지도 시험합니다. 실제 패널 점등, 덮개 센서
이벤트, 모니터 케이블 분리와 VT 복귀 후 화면 표시는 실기기 확인이 필요합니다.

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

## 한 번에 창 정리: 명시적 다중 창 배치

현재 작업 공간의 보이는 일반 창 2~8개를 한 번의 단축키로 정리합니다.
화면이 여럿이면 지금 쓰고 있는 화면(포인터가 있는 화면, 아니면 포커스된 창이
있는 화면)의 창만 그 화면 안에 정리하고 다른 화면의 창은 그대로 둡니다.
일괄 복원도 그 화면에서 배치한 창만 되돌리며, 다른 화면의 전체화면 창은
배치와 복원을 막지 않습니다.
기본 배치 순서는 활성 창부터 시작해 현재 쌓임 순서의 위쪽부터 이어집니다.
주 창 좌/우 배치에서는 활성 창에 60% 주 영역을 고정합니다.

| 단축키 | 배치 |
| --- | --- |
| Super+Alt+F5 | 격자 (세로형 출력에서는 전치) |
| Super+Alt+F6 | 좌우로 균등 나열 |
| Super+Alt+F7 | 상하로 균등 나열 |
| Super+Alt+F8 | 왼쪽 60% 주 창 + 오른쪽 보조 창 |
| Super+Alt+F9 | 오른쪽 60% 주 창 + 왼쪽 보조 창 |
| Super+Alt+F10 | 일괄 배치된 현재 보이는 창만 원래 floating 크기·위치로 복원 |

격자의 마지막 행도 전체 폭을 채웁니다. 정규화된 영역의 공통 경계를 사용해
홀수 해상도에서도 빈 픽셀이나 겹치는 목표 영역을 만들지 않습니다. 패널과
도크 예약 영역, 출력의 논리 좌표, 기존 크기 힌트 검증을 재사용합니다.
실제 버퍼 크기와 갱신 시점은 각 Wayland 앱이 결정합니다.

전체 배치를 사전 검사합니다. 기본 순서가 앱이 커밋한 최소·최대 크기와 맞지
않으면 모든 창이 서로 다른 영역에 들어가는 배치를 찾습니다. 예를 들어 넓은
창을 격자의 넓은 마지막 행에 배치할 수 있습니다. 기본 격자의 영역을
재배정해도 모든 창이 들어가지 않으면 행·열 개수와 방향이 다른 격자를
시도합니다. 격자와 균등 배치에서는 활성 창도 필요한 경우 다른 영역으로
옮기며 키보드 포커스는 유지합니다.
가능한 배치가 없거나 개별 스냅·최대화·전체화면·부모 창이 있는 대화상자가
포함되면 전체 동작을 거절합니다.
다른 작업 공간 및 최소화된 창은 대상에 포함하지 않습니다. 잠금, 레이어 포커스,
Overview, 입력 grab, 터치 접촉, 단축키 억제 중에도 실행하지 않습니다.
처리할 대상이 없으면 일반 키 전달 경로를 사용합니다(Overview 모달 처리 제외).

다른 배치로 바꾸거나 같은 배치를 다시 적용해도 최초 일반 창의 복원 정보를
보존합니다. 개별 스냅, 일반 창 복원, 최대화, 전체화면, 창 unmap은 해당 창을
일괄 복원 대상에서 제외합니다. 최소화하거나 다른 작업 공간으로 옮기면
배치 표시는 창에 남지만 현재 보이는 창만 복원할 수 있습니다. 출력 크기가
바뀌면 기존 스냅 영역 재계산 및 불가능한 경우 일반 창 복원 정책을 따릅니다.
자동 타일링이나 영구 저장되는 스냅 그룹이 아니라 사용자가 명시적으로
호출하는 일회성 배치입니다. 창 이동이나 추가 시 자동 재배치하지 않습니다.

`[[binding]]`의 액션 이름 `arrange-grid`, `arrange-columns`, `arrange-rows`,
`arrange-main-left`, `arrange-main-right`, `restore-arranged-windows`로 키를
재지정할 수 있습니다.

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

## 마우스 창 자석 정렬

`compositor.toml`의 최상위에 `window_magnet_distance = 12`를 지정하면
일반 창을 마우스로 끌 때 작업 영역 가장자리, 인접한 창의 가장자리 및 중심선에
자석처럼 정렬됩니다. 창 크기나 타일링 상태를 변경하지 않습니다.

- 패널/도크의 예약 공간을 제외한 작업 영역의 경계를 사용합니다.
- 현재 공간의 보이는 창(위에서 최대 64개)만 고려합니다. 최소화 창, 다른
  공간의 창, 전체화면 창은 제외합니다. 다른 축에서 겹치지 않는 창은 후보가 아닙니다.
- 가장 가까운 정렬점이 우선이며 동률일 때 작업 영역 경계, 맞닿는 창 경계,
  같은 방향 경계, 중심 순서로 선택합니다. 정렬 거리 밖으로 이동하면 바로 해제됩니다.
- 포인터의 edge-drop 스냅이나 Shift 사용자 정의 구역은 기존 정책이 우선합니다.
- 설정 값은 0~32 논리 px입니다. 기본 0(비활성화)으로 기존 드래그 감각을
  보존하며 12를 권장합니다. 기존 설정 다시 읽기로 다음 드래그에 적용할 수 있습니다.

이 기능은 마우스 move grab에만 적용되며 크기 조절 grab, 키보드 정렬,
터치 입력 및 스냅 구역 크기는 변경하지 않습니다.

## 앱 단위 창 관리

같은 앱에서 여러 프로젝트나 문서를 열어 놓아도 다른 앱을 거치지 않고
창을 바꾸거나 필요한 창을 복원할 수 있습니다. 기존 Alt+Tab은 그대로 유지됩니다.

| 단축키 | 동작 |
| --- | --- |
| Alt+grave / Alt+Shift+grave | 현재 앱의 보이는 창만 순방향 / 역방향 순환 |
| Super+Alt+Tab | 다른 앱 중 가장 위에 있는 창으로 전환 |
| Super+Alt+Shift+M | 현재 창을 제외한 같은 앱의 보이는 창 최소화 |
| Super+Alt+U | 같은 앱에서 가장 최근 최소화한 창 복원 및 활성화 |
| Super+Alt+Shift+U | 같은 앱의 모든 최소화 창 복원, 현재 활성 창 유지 |

같은 앱 판별은 현재 xdg_toplevel의 비어 있지 않은 정확한 app ID를 기준으로
합니다. 대소문자가 다른 ID는 구분하고 ID 없는 창은 그룹에 포함하지 않습니다.
app ID는 클라이언트가 제공하는 그룹화 정보이며 보안 신원으로 사용하지 않습니다.
현재 작업 공간만 대상으로 하므로 다른 공간의 창은 이동하거나 복원하지 않습니다.
순환은 선택된 앱의 보이는 스택 슬롯만 회전시키며 다른 앱의 상대 순서와
최소화 상태를 유지합니다. 대상에 고정 창이 포함되면 표시 순서 대신 보이는
창 묶음의 배치 순서를 따라 순환합니다. 다른 앱 전환은 전체 앱 순환이 아니라
가장 위의 다른 앱으로 즉시 전환하는 동작입니다.

일괄 최소화는 현재 창을 보존하고, 일괄 복원은 같은 앱의 현재 최소화 창을
명시적으로 모두 복원하므로 원래부터 최소화했던 같은 앱 창도 포함합니다.
기존 위치 기억과 스냅/출력 보정 경로를 재사용합니다. 잠금, 레이어 포커스,
Overview, 입력 grab, 단축키 억제 중에는 실행하지 않습니다. 대상이 없으면
일반 입력 경로로 전달합니다(Overview의 기존 모달 처리 제외).

액션 이름 `cycle-app-windows`, `cycle-app-windows-reverse`, `switch-other-app`,
`minimize-app-peers`, `restore-app-recent`, `restore-app-all`을 기존
`[[binding]]` 설정에서 재지정할 수 있습니다.

## 집중 모드: 현재 창만 남기기

**Super+Alt+M**을 누르면 현재 포커스된 창은 그대로 두고 현재 작업 공간의
나머지 보이는 창만 한꺼번에 최소화합니다. 다시 누르면 이 동작으로 최소화한
창만 원래 쌓임 순서와 기억된 위치로 복원합니다. 이전부터 최소화되어 있던 창,
다른 작업 공간의 창은 건드리지 않습니다. 작업 중 새로 연 창도 자동으로 숨기지
않으며 기존에 사용자가 개별 복원·최소화하거나 다른 작업 공간으로 옮긴 창,
닫힌 창은 복원 묶음에서 제외합니다. 집중 대상이 닫혀도 남은 묶음을 복원할
수 있습니다. 창 크기는 강제로 바꾸지 않으며 출력 변경 시 기존 스냅·도달 가능
영역 보정 정책을 적용합니다.

- 각 작업 공간은 독립적인 복원 묶음을 가지며 Super+D의 바탕 화면 표시 묶음과
  섞이지 않습니다. 최소화 상태는 기존 창 관리 기능에 그대로 반영됩니다.
- 잠금, 레이어 키보드 포커스, Overview, 입력 grab, 단축키 억제 중에는
  집중 모드를 실행하지 않습니다. 대상 창도 복원 묶음도 없다면 단축키를
  가로채지 않습니다(Overview 자체의 기존 모달 입력 처리는 유지됩니다).
- 별도 전체화면, 자동 최대화, 입력 잠금 기능은 아닙니다. 대상 창은 사용자가
  배치한 크기로 유지합니다. 대화상자도 일반 창 단위로 취급합니다.
- 화면이 둘 이상이면 포커스된 창이 속한 화면에서만 동작합니다(포커스된 창이
  없으면 포인터가 있는 화면). 그 화면의 다른 창만 최소화하고 다른 화면의 창은
  그대로 둡니다. 화면마다 따로 복원 묶음을 가지므로 한 화면을 복원해도 다른
  화면의 묶음은 숨긴 채 남고, 복원한 창은 숨기기 전 자기 화면의 위치로
  돌아갑니다. 포커스된 화면에 다른 창이 없으면 단축키를 가로채지 않습니다.
- 격리 중인 화면이 빠지면 숨긴 창도 최소화한 창처럼 남은 화면으로 옮겨지고
  묶음은 유지됩니다. 그 화면에서 다시 누르면 남은 화면에 복원하고, 원래 화면이
  먼저 돌아오면 숨긴 창도 원래 위치로 돌아가 그 화면에서 복원할 수 있습니다.

다른 단축키는 `[[binding]]`의 `action = "toggle-focus-isolation"`으로 지정할
수 있습니다. 현재 세션에서만 유지하며 영구 저장하지 않습니다.

### 실행 중 창 크기 제한 변경

스냅 이후 앱이 최소/최대 크기 힌트를 변경해 커밋하면 현재 구역과의 호환성을
다시 확인합니다. 구역에 더 이상 맞지 않는 창만 기존 일반 창 위치와 새 크기
제약에 맞춰 복원합니다. 다른 배치 창의 스냅과 포커스는 유지하며, 최소화된
창이나 다른 작업 공간의 창은 화면에 다시 나타나지 않습니다. 호환되는 커밋은
추가 configure를 발생시키지 않습니다. 유효하지 않은 작업 영역 좌표도 스냅 전에
거부합니다.

## 터치·펜 입력의 출력 매핑

노트북 내장 터치스크린에 외부 모니터를 연결해도 터치와 펜은 내장 화면을
누릅니다. 네이티브 세션은 libinput 장치마다 출력을 다음 순서로 고릅니다.

1. `[[input_device]]`의 `map_to_output`. 정확한 장치 이름이 `name = "*"`보다 우선합니다.
   출력은 게시된 이름이나 DRM 커넥터 이름으로 지정할 수 있습니다. 예를 들어
   `eDP-1`이 `NATIVE-1`로 게시된 경우 두 이름 모두 같은 패널을 가리킵니다.
2. 내장 터치스크린·펜은 내장 패널(`eDP`·`LVDS`·`DSI` 커넥터)을 따릅니다.
   외부 USB 터치스크린은 내장 패널이 아닌 화면을 따르고, 화면이 없는 외부
   펜 태블릿은 3번을 따릅니다.
3. 현재 레이아웃의 기본 출력. 원래 기본 출력이 빠지거나 꺼지면 그 자리에 가장
   가까운 활성 출력이 기본 역할을 맡습니다. 거리가 같으면 먼저 등록된 출력이 우선합니다.

내장 여부는 udev의 `ID_INTEGRATION` 값을 먼저 보고, 없으면 장치에서 가장 가까운
버스로 판단합니다(USB·Bluetooth는 외부, I2C·SPI·RMI4·serio는 내장). 판단할 수
없는 장치는 별도 매핑이 없으면 현재 기본 출력을 씁니다.

```toml
[[input_device]]
name = "ELAN9008:00 04F3:2C82"   # libinput list-devices의 Device 이름
map_to_output = "eDP-1"          # DRM 커넥터 이름 또는 IPC outputs에 표시되는 이름
```

선택한 출력이 빠지거나 꺼지면 위 순서의 다음 출력으로 옮기고, 다시 켜지면
원래 출력으로 돌아갑니다. 매핑은 이름으로 저장하고 샘플마다 다시 정하므로 설정
다시 읽기에도 바로 적용됩니다. 좌표는 대상 출력의 위치·회전·반전·배율을 모두
반영합니다. 손가락이나 펜을 대고 있는 동안 그 장치의 출력이 바뀌면 다른 화면에서
획을 이어 가지 않고 취소합니다. 터치는 `wl_touch.cancel`을 보내고 모든 접점이 떨어질
때까지 이후 입력을 소비하며, 펜은 tip·버튼을 놓고 근접을 끝낸 뒤 펜이 멀어질 때까지
막습니다.

외부 화면이 여러 대이면 외부 터치스크린은 현재 기본 출력이 외부 화면일 때 그 화면을,
그 밖에는 켜진 첫 외부 화면을 따릅니다. 특정 화면에 연결하려면 `map_to_output`을
지정합니다. 보정 행렬과 출력 일부 영역에만 매핑하는 기능은
없습니다. 실제 내장 터치·펜 장비에서의 확인은 아직 하지 않았습니다.

## 장치별 포인터 설정

`[input]` 표의 포인터 설정은 연결된 모든 libinput 장치에 같이 적용됩니다. 한 장치만
다르게 하려면 그 장치의 정확한 이름으로 `[[input_device]]` 항목을 두고 아래 여섯 키
가운데 필요한 것만 적습니다. 값의 종류와 범위는 `[input]`과 같습니다.

| 키 | 값 |
| --- | --- |
| `natural_scroll` | `true`·`false` |
| `tap_to_click` | `true`·`false` |
| `disable_while_typing` | `true`·`false` |
| `left_handed` | `true`·`false` |
| `accel_speed` | `-1.0`~`1.0` |
| `accel_profile` | `"adaptive"`·`"flat"` |

```toml
[input]
natural_scroll = true            # 모든 장치

[[input_device]]
name = "Logitech USB Optical Mouse"   # libinput list-devices의 Device 이름, IPC input-devices의 name
natural_scroll = false           # 이 마우스만 휠 방향을 그대로
accel_speed = -0.3
```

- 장치에 실제로 쓰는 값은 키마다 정합니다. 그 장치 이름의 항목이 키를 적었으면 그 값,
  아니면 `[input]`의 값입니다. 장치가 추가될 때와 설정을 다시 읽을 때마다 이 값을 다시
  적용합니다. 이름은 대소문자까지 정확히 같아야 하고, 이름이 같은 장치 여러 대는 한
  항목을 같이 씁니다.
- **어디에도 적지 않은 키는 장치를 건드리지 않습니다.** libinput 기본값으로 되돌리지
  않고 장치가 지금 가진 값을 그대로 둡니다(`[input]`만 있던 때와 같은 규칙). 그래서
  항목에서 키를 지웠는데 `[input]`에도 그 키가 없으면, 장치는 다시 연결되거나 세션을
  새로 시작할 때까지 지우기 전 값으로 남습니다. `[input]`에 그 키가 있으면 다시 읽는
  즉시 그 값을 따릅니다. 셸의 설정 도우미는 이 때문에 키를 지우기 전에 지운 뒤 쓰일
  값을 한 번 적어 적용하고, 그다음에 지웁니다.
- `name = "*"` 항목에는 이 키들을 쓸 수 없습니다(설정 오류로 거부). 모든 장치에 줄 값은
  `[input]`에 적습니다. `*`는 `map_to_output`에만 씁니다.
- `map_to_output`은 그대로 선택 사항이고 같은 항목에 함께 적을 수 있습니다. 포인터
  설정이 없는 기존 설정 파일은 전과 똑같이 읽습니다.
- 장치가 지원하지 않는 키(마우스의 `tap_to_click` 등)는 적어도 무시합니다. 장치가 무엇을
  받는지는 IPC `input-devices`의 `supports`로 볼 수 있습니다.
- 여러 손가락 제스처(`touchpad_gestures`)와 `[input]`의 그 밖의 키는 장치별로 나누지
  않습니다.

셸의 [마우스·터치패드 설정](../companion-shell/PointerSettingsCard.qml)은
[도우미](../companion-shell/standalone/pointer_settings.py)의 `--device 이름`으로 이 항목의
여섯 키만 읽고 고칩니다. 항목이 없으면 파일 끝에 만들고, `map_to_output`과 다른 항목은
건드리지 않으며, 키가 하나도 남지 않고 이름만 남으면 항목을 지웁니다. 실제 터치패드와
마우스를 함께 연결한 장비에서의 확인은 아직 하지 않았습니다.

## 창이 숨겨질 때 터치 스트림 취소

터치가 진행되는 동안 최소화, 작업 공간 전환·이동, 바탕 화면 표시,
집중 모드 또는 버퍼 제거로 대상이 숨겨지면 해당 스트림을 취소합니다.
취소에는 각 접점의 마지막 실제 좌표와 시각을 사용합니다. 진행 중인 접점이
모두 해제될 때까지 후속 입력을 소비하고, 다음 제스처부터 현재 보이는
대상에 전달합니다. 창의 Wayland 역할을 제거할 때는 취소 이벤트를 한 번 보냅니다.

소유권은 팝업과 서브서피스를 포함한 실제 창이나 레이어의 표면 트리로 판단합니다.
같은 앱의 다른 독립 창을 숨겨도 기존 제스처는 이어집니다. 창을 옮긴 뒤
따라가는 동작으로 터치 대상이 계속 보이는 경우에도 제스처를 유지합니다.

## 화상 키보드가 뜰 때 창 비키기

화상 키보드가 화면 아래에서 올라오면, 키보드 입력을 받고 있는 자유 배치 창이
키보드에 가려지지 않도록 가려진 높이만큼만 위로 옮깁니다. 창의 위쪽이 사용 가능
영역 밖으로 나가지는 않으므로, 남은 공간보다 큰 창은 맨 위에 붙고 아래쪽 일부는
계속 가려집니다. 키보드가 사라지거나 낮아져서 원래 자리를 더는 가리지 않으면
창을 원래 자리로 되돌립니다.

- 옮기는 창은 키보드 포커스를 가진 창 하나입니다. 최대화·전체화면·스냅·자동 타일
  창은 키보드의 배타 영역에 맞춰 이미 다시 맞춰지므로 건드리지 않습니다. 끌거나
  크기를 바꾸는 중인 창도 옮기지 않습니다.
- 키보드가 떠 있는 동안 다른 창으로 포커스를 옮기면 앞의 창은 제자리로 돌아가고
  새 창이 올라갑니다. 패널이나 잠금 화면이 포커스를 가져간 동안에는 그대로 둡니다.
- 옮겨진 뒤에 사용자가 창을 옮기거나 크기를 바꾸면, 또는 최대화·스냅·전체화면·
  최소화하거나 다른 작업 공간·화면으로 보내면 기억해 둔 자리를 버리고 되돌리지
  않습니다.
- 키보드는 layer-shell 네임스페이스로 알아봅니다. `marshmallow-touch-keyboard`
  (마시멜로 셸), `osk`(squeekboard), `wvkbd`이고, 아래쪽 가장자리에 붙은 표면만
  해당합니다. 다른 패널과 독은 창을 옮기지 않습니다.
- 키보드와 같은 화면에 있는 창만 옮깁니다. 이동은 애니메이션 없이 바로 적용됩니다.

설정 항목은 없습니다. 계산 규칙은 `compositor/src/osk_avoid/rules.rs`에, 컴포지터
연결은 `compositor/src/osk_avoid.rs`에 있습니다. 실제 터치스크린과 화상 키보드
에서는 아직 확인하지 않았습니다.

## 노트북과 하이브리드 그래픽

[노트북 설치 안내](LAPTOP.ko.md)의 `laptop.py`가 컴포지터와 데몬을 독립 셸의
설치 기록에 함께 넣습니다. 기존 독립 셸과 분리된 사용자 경로를 사용합니다.
네이티브 세션에서 카드, 렌더 노드, 단자 이름을 모두 자동으로 두면 현재 좌석의
렌더 노드가 있는 GPU 중 연결된 내장 패널을 우선합니다. 외부 출력만 확인되면 해당
GPU를 선택하고, 같은 우선순위에서는 기본 GPU를 먼저 사용합니다. 확인할 수 없는
경우 기존 기본 카드 선택으로 돌아갑니다. 명시적 경로·단자 지정과 VT 복귀 시의 장치
검증에는 이 자동 선택을 적용하지 않습니다. 여러 GPU의 화면을 합성하는 기능은 없습니다.

## 네이티브 세션 시작 실패 복구와 안전 모드

로그인 화면에서 Marshmallow를 고르면 `marshmallow-session --native`가 컴포지터를
바로 실행하지 않고 `companion-shell/standalone/compositor_start_guard.py`를 거쳐
실행합니다. 컴포지터가 일찍 멈춰도 검은 화면이나 아무 안내 없는 로그인 반복에
갇히지 않게 하는 장치입니다. 사용자 설정 파일은 바꾸거나 지우지 않습니다.

- **일찍 멈춘 시작(30초 이내, 정상 종료·로그아웃·세션 종료 신호 제외):** 같은
  로그인 안에서 한 번 **안전 모드**로 다시 시작합니다. 안전 모드는 사용자의
  `compositor.toml` 대신 내장 기본값(빈 `safe-mode.toml`, 그래서 스냅 영역 프로필과
  스냅 그룹 복원도 쓰지 않음), XWayland 끔, `MARSHMALLOW_SOFTWARE_CURSOR=1`(하드웨어
  커서 plane 끔)이고, 컴포지터가 `--native-single-output`을 제공하면 화면 하나만
  씁니다. 렌더 경로(GBM, 렌더 노드)와 `--transform`, `--spawn`은 그대로입니다.
- **연속 실패:** 평소 모드가 연달아 2번 일찍 멈추면 그 뒤 24시간 동안은 처음부터
  안전 모드로 시작합니다. 24시간이 지나거나 `marshmallow-session --reset-recovery`를
  실행하면 다시 평소 모드를 시도합니다. 한 번이라도 평소 모드가 정상으로 끝나면
  기록을 지웁니다.
- **안전 모드도 실패:** 컴포지터의 종료 상태로 끝나 로그인 화면으로 돌아갑니다.
  다음에 시작에 성공한 로그인에서 무엇이 실패했는지 알려 줍니다.
- **오래 쓰다가 갑자기 끝난 세션:** 안전 모드를 강제하지 않고, 다음 로그인에서 한 번
  알려 줍니다.
- **로그 보존:** 실패한 시작의 로그 끝부분(최대 4 MiB)을
  `$XDG_STATE_HOME/marshmallow/compositor.failed-normal.log`와
  `compositor.failed-safe.log`에 따로 남겨, 다음 시작의 `compositor.log` →
  `compositor.log.prev` 회전으로 사라지지 않게 합니다.
- **알림:** 셸의 알림 서비스(`org.freedesktop.Notifications`)가 뜨면 최대 120초 안에
  데스크톱 알림을 한 번 보냅니다. 서비스가 없으면 로그에만 남습니다. 서비스를
  새로 활성화하지 않습니다.
- **기록:** `$XDG_STATE_HOME/marshmallow/session-recovery.json`(0600). 상태 디렉터리를
  쓸 수 없으면 평소 모드에서는 기록 없이 시작합니다.
- **필수 명령 누락:** 기본 설치에서는 평소 모드와 안전 모드 모두 `qs`, `python3`,
  `busctl`, Rust 데몬을 실행할 수 있는지 먼저 확인합니다. 빠진 명령이 있으면
  오류를 표준 오류로 알리고 컴포지터가 화면을 넘겨받기 전에 종료합니다.
  TTY에서 `marshmallow-session --native --check`로 확인할 수 있습니다.
  기본 설치의 시작 도우미가 없거나 비어 있으면 해당 경로를 알리고 종료합니다.
  자체 실행기를 쓰는 사용자 지정 셸은 기존 직접 실행 경로를 유지합니다.

직접 쓰는 옵션: `marshmallow-session --native --safe-mode`(TTY에서 안전 모드로 시작),
`--recovery-status`(다음 시작 방식과 기록을 JSON으로 출력), `--reset-recovery`.

로그인 화면 목록에는 평소 항목과 함께 "Marshmallow (안전 모드)" 항목
(`companion-shell/standalone/marshmallow-safe-mode.desktop`)이 있어, 실패 기록이 없어도
`marshmallow-session --native --safe-mode`로 내장 기본 설정 세션을 고를 수 있습니다.
`install_compositor.py install`은 이 파일을 평소 항목 옆
(`<prefix>/share/marshmallow-compositor/`)에 설치하고, 평소 항목처럼
`/usr/share/wayland-sessions/`에 직접 복사하는 명령을 안내합니다.

아직 하지 않은 것: 셸이 안전 모드임을 화면에 계속 표시하는 것. 로그인 세션의
`autostart`는 #2069부터 컴포지터가 실행하고 안전 모드에서는 건너뜁니다(위 "실행 중 설정 적용"의 자동 시작 설명 참고). 실기기에서
실패를 일으켜 본 검증은 없고, 가짜 컴포지터로 만든 단위·통합 테스트
(`tests/test_compositor_start_guard.py`)로만 확인했습니다.
