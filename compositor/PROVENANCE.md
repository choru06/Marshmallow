# 출처 기록 · Provenance

`compositor/`는 GPL-3.0-or-later입니다([LICENSE](LICENSE)). 이 파일은 다른 프로젝트에서 가져오거나 고친 모든 코드 조각을 기록합니다. 규칙은 [docs/COMPOSITOR.ko.md](../docs/COMPOSITOR.ko.md#라이선스와-이식-규칙)에 있습니다. 새 조각을 들여올 때는 원본 파일의 SPDX/라이선스 머리말을 먼저 확인하고 아래 표에 한 줄씩 추가합니다. GPL-2.0-only(예: labwc)나 라이선스가 불분명한 코드는 복사하지 않고 클린룸으로만 구현합니다.

## 가져와 고친 코드

모두 Smithay 저장소 [`v0.7.0`](https://github.com/Smithay/smithay/tree/v0.7.0) 태그, 커밋 `a166cf4c94b5aedc332a65aa1dd753e8148829c3`에서 가져왔습니다. 라이선스는 MIT, 저작권 고지는 `Copyright (c) 2017 Victor Berger and Victoria Brekenfeld`이며 원문은 아래에 그대로 보존합니다. MIT 조각은 이 GPL 크레이트 안에서 GPL-3.0-or-later로 함께 배포되고, 원래 MIT 고지는 유지됩니다.

| 이 저장소 | 원본 파일 | 가져온 것 | 바꾼 것 |
| --- | --- | --- | --- |
| `src/state.rs` | `smallvil/src/state.rs`, `anvil/src/state.rs` (`AnvilState::init`) | 소켓·디스플레이 이벤트 소스 등록, 전역 생성 순서, `ClientState`/보안 컨텍스트 클라이언트 데이터 | 백엔드 제네릭 제거(열거형 백엔드), 특권 전역에 `is_trusted` 필터, `unwrap`/`expect` 제거, 키보드 xkb 설정을 설정 파일에서 읽음 |
| `src/handlers/mod.rs` | `smallvil/src/handlers/mod.rs`, `anvil/src/state.rs` | Seat·데이터 장치·기본 선택·데이터 제어·입력기·키보드 단축키 억제·보안 컨텍스트 핸들러 구성 | 포커스를 `WlSurface` 하나로 단순화, 커서 상태를 백엔드에 전달, 유휴 억제·외부 창 목록·벨·아이콘·태그 핸들러 추가 |
| `src/handlers/compositor.rs` | `smallvil/src/handlers/compositor.rs`, `anvil/src/shell/mod.rs` (`new_surface`, `commit`) | 커밋 처리 순서, dmabuf 준비 전 커밋을 막는 pre-commit 훅과 syncobj acquire point 대기 | acquire point 차단기 생성 실패 시 implicit fence로 대체, 알 수 없는 클라이언트 데이터에 `panic!` 대신 대체값, 커밋 분기를 창·레이어·크기 조절 처리기로 분리 |
| `src/handlers/drm_syncobj.rs` | `anvil/src/udev.rs` (syncobj 광고), Smithay `wayland::drm_syncobj` 모듈 문서 | `supports_syncobj_eventfd` 확인 뒤에만 `DrmSyncobjState` 생성 | 주 노드 대신 렌더러의 렌더 노드를 따로 열어 사용, `DRM_CAP_SYNCOBJ_TIMELINE` 확인 추가, winit·GLES headless 백엔드 공통 경로, 광고하지 않는 이유 로그 |
| `src/handlers/xdg.rs` | `smallvil/src/handlers/xdg_shell.rs`, `anvil/src/shell/xdg.rs` (`grab`, `unconstrain_popup`), `anvil/src/state.rs` (활성화·장식) | 팝업 grab 절차, 팝업 위치 제한, 활성화 토큰 유효성 검사, 장식 모드 처리 | 첫 버퍼 커밋 시 매핑(스택·배치 규칙), 최대화·전체화면·최소화 요청을 `shell.rs`로 위임, 레이어 팝업도 같은 제한, 장식은 앱 요청을 따르되 창 규칙·`force-*` 설정이 우선(요청이 없으면 설정 기본값) |
| `src/handlers/layer.rs` | `anvil/src/shell/mod.rs` (레이어 커밋), `anvil/src/state.rs` | 커밋 시 `arrange` 후 최초 configure | 사용 가능 영역 변경 감지와 포커스 재계산을 연결 |
| `src/grabs.rs` | `smallvil/src/grabs/move_grab.rs`, `smallvil/src/grabs/resize_grab.rs` | 이동·크기 조절 포인터 grab, 위·왼쪽 모서리 크기 조절 뒤 원점 보정 상태 | 계산을 `wm::geometry`로 옮기고 음수 크기를 만들지 않게 함, 이동 시 제목줄이 사용 영역 밖으로 나가지 않게 제한, 최대화된 창을 끌면 복원, `unwrap` 제거, 반복 메서드는 매크로로 |
| `src/input.rs` | `smallvil/src/input.rs`, `anvil/src/input_handler.rs` | 키 입력 필터와 눌림 억제, 스크롤 프레임 구성, 포인터 처리 | 설정 기반 키 바인딩, 잠금·단축키 억제 중 동작 제한, Super+끌기, 터치 처리, 레이어·잠금 화면 적중 시험 |
| `src/backend/winit.rs` | `smallvil/src/winit.rs`, `anvil/src/winit.rs` (`run_winit`, `DmabufHandler`) | winit 창·출력 생성, dmabuf 전역과 기본 피드백, 이벤트 처리 | 호스트 배율을 출력 배율로 사용, 현재 EGL 표면을 바인딩한 뒤 버퍼 나이 조회, 손상 기반 렌더와 출력 주사율에 맞춘 `request_redraw` 일정. 현재의 독자 개선 범위는 아래에 기록 |
| `src/render.rs` | `anvil/src/state.rs` (`post_repaint`, `update_primary_scanout_output`, `take_presentation_feedback`) | 프레임 콜백·주 출력·presentation 피드백 수집 | fifo/syncobj·dmabuf 피드백 선택 제거, 잠금 화면 장면, 렌더러 제네릭 장면 구성과 PNG 캡처는 새로 작성 |

## 저장소 브랜치에서 가져와 고친 코드

| 출처 | 원본 파일·라이선스 | 이식 및 변경 |
| --- | --- | --- |
| Marshmallow native [`b250a28e`](https://github.com/choru06/Marshmallow/commit/b250a28e89b3d9f5149fc01d31236eeeea7b539b), [`12532290`](https://github.com/choru06/Marshmallow/commit/1253229001a8cd5803a17ba11273bff17a55f480) | `src/shell.rs`, `src/shell/snap_assist.rs`, `src/shell/snap_assist_tests.rs`, `src/backend/{mod,winit}.rs`, `src/render.rs`, `src/state.rs` (파일 SPDX `GPL-3.0-or-later`, 경로는 모두 `compositor/` 기준) | #723을 바탕으로 만든 native 추천의 창 생존 검사, 출력·호스트 포커스 변경 시 폐기, 드래그와 추천이 공유하는 대상 윤곽 렌더링, 실제 xdg-shell 회귀 검사 방식을 가져왔습니다. #723의 단일 출력, 실시간 사용자 정의 영역 검증과 `auto_snap_assist` 설정을 유지합니다. |

## 새로 작성한 코드 (명세 기반)

다음은 다른 프로젝트의 코드를 보지 않고 프로토콜 XML과 Smithay API 문서만으로 작성했습니다.

| 이 저장소 | 근거 |
| --- | --- |
| `src/wm/focus.rs` | wlr-layer-shell-unstable-v1 XML의 `keyboard_interactivity` 설명(top·overlay의 exclusive, on_demand), ext-session-lock-v1 XML |
| `src/wm/stack.rs`, `src/wm/geometry.rs` | 마시멜로의 떠 있는 창 규칙(이 문서와 docs/COMPOSITOR.ko.md) |
| `src/handlers/screencopy.rs`, `src/render/screencopy_target.rs` (손상 대기·회전 출력) | wlr-screencopy-unstable-v1 XML(`copy_with_damage`는 손상이 생길 때까지 기다리고, `damage`는 같은 매니저의 직전 copy 이후 변경을 버퍼 좌표로 보냄), Smithay 0.7 API 문서의 `OutputDamageTracker`·`Rectangle::to_buffer` |
| `src/handlers/lock.rs`, `src/backend/mod.rs`의 `locked` 시점 | ext-session-lock-v1 XML(`locked`는 일반 내용이 더 보이지 않을 때 보냄, 잠금 클라이언트가 죽어도 잠금 유지, 다른 잠금 객체가 있으면 `finished`, `locked` 전 해제는 `invalid_unlock`). `ext_session_lock_v1` 요청을 잠금 소유자 기준으로 거르는 래퍼는 Smithay 0.7.0 `wayland/session_lock`의 동작(두 번째 잠금을 막지 않고, `invalid_unlock`을 보낸 뒤에도 `unlock`을 호출함)을 읽고 독자 작성했으며, 나머지 요청은 Smithay 구현에 그대로 넘깁니다. |
| `src/shell.rs`, `src/config.rs`, `src/cli.rs`, `src/spawn.rs`, `src/backend/headless.rs`, `tests/headless.rs` | 위 규칙과 Smithay 0.7 API 문서 |
| `src/binds.rs`, `src/ipc.rs`·`src/state.rs`의 `binds` 요청 | 마시멜로의 기존 설정 모델(`src/config.rs`의 바인딩 목록과 `--list-bindings` 표기)과 IPC 경로를 바탕으로 이 프로젝트에서 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/a11y_keyboard.rs`, `src/a11y_dbus.rs`, `src/screen_reader.rs`, `src/input.rs`의 화면 낭독기 키 처리 | `org.freedesktop.a11y.KeyboardMonitor` 인터페이스의 공개 메서드·신호 시그니처와 Orca·AT-SPI `a11y-manager` 백엔드의 공개 동작 설명, GNOME·KDE·niri의 병합 요청 설명과 공개 보안 분석 기사를 참고해 독자 작성. 다른 구현의 코드를 복사하지 않음. D-Bus는 zbus 4.4(MIT)·tokio(MIT) 라이브러리를 의존성으로 사용. 보안 모델은 docs/COMPOSITOR-SCREEN-READER.ko.md |
| `src/a11y_keys.rs`, `src/input/sticky_keys.rs`, `src/input/sticky_keys_tests.rs` | 널리 쓰이는 고정 키·바운스 키의 공개 동작(X Keyboard Extension의 AccessX 설명: 한 번 누르면 다음 키까지 유지, 두 번 누르면 잠금, 같은 키의 빠른 재입력 무시)과 Smithay 0.7 API 문서를 바탕으로 독자 작성. Smithay v0.7.0(`a166cf4c`, MIT)의 `src/input/keyboard/mod.rs`는 공개 API와 필터가 실행되는 시점을 확인하려고 읽었으며 코드를 복사하지 않음. 다른 컴포지터나 X 서버의 구현 코드는 보지 않음. |
| `src/wm/geometry.rs`, `src/shell.rs`, `src/config.rs`, `src/input.rs` (자유 창 위치 정렬) | [Apple 창 배치 단축키 공식 문서](https://support.apple.com/en-gb/guide/mac-help/mchl9674d0b0/26/mac/26)의 중앙 정렬 동작을 참고해 마시멜로의 기존 논리 좌표·사용 영역·포커스 규칙 위에서 독자 작성. 외부 구현 코드를 읽거나 복사하지 않음. |
| `src/wm/geometry.rs`, `src/config.rs` (사용자 정의 스냅 영역) | 마시멜로의 기존 스냅 정책 및 상대 좌표 명세. [Microsoft PowerToys FancyZones 공개 사용 문서](https://learn.microsoft.com/en-us/windows/powertoys/fancyzones)의 사용자 지정 영역 개념을 참고; 외부 코드 복사 없음. |
| `src/backend/kms_recovery.rs`, `src/backend/{mod,headless}.rs`·`src/drm_probe.rs`·`src/native_session.rs`의 KMS 오류 복구 | Linux DRM atomic modesetting UAPI 문서(`DRM_MODE_ATOMIC_NONBLOCK`, `DRM_MODE_ATOMIC_ALLOW_MODESET`, errno 의미)와 마시멜로의 기존 `drm_probe.rs` commit 경로를 바탕으로 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/handlers/text_input_v1.rs`, `src/handlers/text_input_v1_tests.rs` | text-input-unstable-v1·text-input-unstable-v3·input-method-unstable-v2 프로토콜 설명. Smithay v0.7.0(`a166cf4c`, MIT)의 `src/wayland/input_method/`, `src/wayland/text_input/` 소스는 공개 API와 serial·인스턴스 수명을 확인하려고 읽었으며 코드를 복사하지 않음. 다른 컴포지터의 text-input v1 구현은 보지 않음. |
| `src/backend/buffer_age.rs`, `src/backend/headless.rs`의 direct scanout buffer age | Smithay 0.7 `OutputDamageTracker::render_output`의 `age` 인자 문서와 EGL_EXT_buffer_age의 buffer age 정의, 공개 기술 연구 66의 모델을 바탕으로 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/drm_probe/plan.rs`의 `plan_hotplug`·`forget_unplugged`·`next_output_position`, `src/drm_probe.rs`의 `open_native_extra`, `src/backend/{mod,headless}.rs`·`src/native_session.rs`·`src/cli.rs`의 실행 중 모니터 추가와 다중 출력 VT 복귀 | Linux DRM KMS UAPI 문서(connector·CRTC·plane 관계, atomic commit, DRM file description별 이벤트 큐)와 Smithay 0.7 API 문서(`EGLContext::new`, `GlesRenderer::new`, `UdevEvent`). Smithay anvil `udev.rs` 등 다른 컴포지터 코드는 참고하지 않았습니다. |
| `src/drm_probe.rs`의 `offered_modes`·`VkmsOutput::switch_mode`, `src/backend/headless.rs`의 `switch_native_mode`, `src/backend/mod.rs`의 `switch_output_mode`·`set_output_enabled`, `src/handlers/output_management.rs`의 native 모드 변경·끄기 | wlr-output-management-unstable-v1 프로토콜 XML, Linux DRM KMS UAPI 문서, Smithay 0.7 `Output` API 문서와 마시멜로의 기존 `drm_probe.rs`·KMS 복구 경로를 바탕으로 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/drm_probe/plan.rs`의 `fallback_mode`·`unowned_connected`, `src/drm_probe.rs`의 `reprobe_native_connector`, `src/backend/headless.rs`의 `refit_native_mode`, `src/backend/mod.rs`의 `refit_output_mode`, `src/native_session.rs`의 재연결 시 모드 대체 | Linux DRM KMS UAPI 문서(connector probe, mode 목록과 `DRM_MODE_TYPE_PREFERRED`)와 마시멜로의 기존 `switch_mode`·KMS 복구 경로를 바탕으로 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/frame_stats.rs`, `src/backend/mod.rs`의 프레임 시간 기록, `src/ipc.rs`·`src/state.rs`의 `stats` 요청 | Linux DRM page-flip 이벤트(첫 vblank에서 완료)와 wp-presentation-time XML의 표시 시각 정의, 마시멜로의 기존 렌더·IPC 경로를 바탕으로 독자 작성. 외부 compositor 코드를 읽거나 복사하지 않음. |
| `src/handlers/drm_lease_server.rs`, `src/drm_probe.rs`의 `connector_is_non_desktop`과 `auto` 선택의 non-desktop 건너뛰기 | Smithay 0.7 `wayland::drm_lease` 모듈 문서의 예제(MIT), drm-lease-v1 프로토콜 설명, Linux DRM 커넥터 속성 `non-desktop` UAPI 문서 | `DrmLeaseHandler` 구성 순서(요청마다 `DrmLeaseBuilder`에 커넥터·CRTC·primary plane 추가, 활성 lease 보관과 종료 시 제거) | 헤드셋 판별·요청 검사·CRTC/plane 배정을 순수 함수로 분리, 출력과 기존 lease가 쓰는 CRTC·plane 제외, `is_trusted` 필터, 출력과 같은 DRM 파일을 쓰는 `DrmDevice`의 수명 관리, VT 일시 정지·복귀와 커넥터 연결 변화 처리 |

## 입력·수명·설정 개선의 근거

`activation.rs`, `handlers/activation.rs`, `reload.rs`, `touch.rs`와 입력·layer·resize 정책 및
회귀 테스트는 이 프로젝트에서 작성했습니다. Niri·Sway·Hyprland·KWin은 공식 기능
문서로 비교했으며 구현 코드를 복사하지 않았습니다. 비교와 범위는
[`docs/COMPOSITOR-INTERACTION-QUALITY.ko.md`](../docs/archive/COMPOSITOR-INTERACTION-QUALITY.ko.md)에 기록합니다.

API와 상태 수명은 Smithay **v0.7.0**의 고정 커밋
`a166cf4c94b5aedc332a65aa1dd753e8148829c3`(MIT)에서 확인했습니다.

- `src/wayland/xdg_activation/mod.rs`: 토큰은 명시적으로 제거해야 하며 source surface는 선택 사항입니다.
- `src/wayland/shell/wlr_layer/{mod.rs,handlers.rs}`, `src/desktop/wayland/layer.rs`:
  configure 상태와 실제 버퍼 매핑은 컴포지터가 구분해야 합니다.
- `src/wayland/shell/xdg/mod.rs`: `current_serial`은 해당 commit에 적용된 configure를 나타냅니다.
- `src/input/{pointer,keyboard,touch}/`: implicit grab 확인, 키맵 교체의 실패 시점과 입력 정리 API.
- `src/input/touch/{mod.rs,grab.rs}`, `src/wayland/seat/touch.rs`: 완료된 frame 뒤의 기본
  touch grab 취소와 클라이언트별 cancel 전달. 마지막 실제 입력 샘플 보관 및 취소 후
  남은 물리적 접점 폐기 정책은 이 프로젝트에서 작성했습니다.

Smithay [#2174](https://github.com/Smithay/smithay/pull/2174)의 수정 커밋
`ed563d93679ffde1c9707d07041de370c6297d0c`는 이미 파괴된 역할의 pre-commit 검증을
건너뜁니다. Smithay 0.7을 사용하는 동안은 `use_system_lib`를 켜서 libwayland가 파괴된
역할에 대한 오류를 버리도록 합니다. 파괴된 터치 표면의 클라이언트는 libwayland 객체에서
다시 조회할 수 없으므로, 최초 press 때 기록한 클라이언트와 좌석의 살아 있는 `wl_touch`에
취소를 전달합니다. 두 변경에 upstream 코드 복사는 없습니다.

프로토콜 동작의 근거는 upstream
[xdg-shell XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/xdg-shell/xdg-shell.xml),
[xdg-activation XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/staging/xdg-activation/xdg-activation-v1.xml),
[wlr-layer-shell XML](https://gitlab.freedesktop.org/wlroots/wlr-protocols/-/blob/master/unstable/wlr-layer-shell-unstable-v1.xml)입니다.
기존 Smithay 유래 핸들러의 MIT 고지는 유지합니다.

## 창·팝업·터치·유휴 처리 개선의 근거

`src/wm/stack/transient.rs`, `src/shell/transient.rs`, `src/grabs/touch.rs`와
관련 회귀 테스트는 이 프로젝트에서 작성했습니다. 부모 관계와 grab 권한은
xdg-shell XML의 `set_parent`, `move`, `resize`, `xdg_popup.grab`, reactive
positioner 설명을 따릅니다. `src/handlers/popup.rs`의 위치 제한은 위 표에 기록한
Smithay anvil 유래 계산을 분리·확장한 것이며 기존 MIT 고지를 유지합니다.

Smithay v0.7.0, 커밋 `a166cf4c94b5aedc332a65aa1dd753e8148829c3`(MIT)의
`src/desktop/wayland/popup/{manager,grab}.rs`, `src/input/{pointer,touch}/`,
`src/wayland/shell/xdg/`를 읽어 grab 교체·해제 순서와 commit 상태를 확인했습니다.
`src/backend/winit/mod.rs`에서 터치 y 정규화가 창 너비를 사용함을 확인했고,
`src/backend/winit/input.rs`의 `TouchFrameEvent = UnusedEvent`로 별도 TouchFrame이
없음을 확인하여 로컬 어댑터와 회귀 테스트로 보정했습니다.
upstream 구현을 새로 복사한 부분은 없습니다.

이벤트 루프의 무기한 대기·LoopSignal 알림, 작업 결과 게시 순서와 테스트 fixture의
private socketpair 초기화 분리는 기존 calloop/Smithay API를 사용해 작성했습니다.
Niri·Hyprland·Sway·KWin은 공식 README·사용 문서·기능 수용 기준으로 비교했습니다.
비교표, 수정 동작, 검증 범위와 남은 단계는
[`docs/COMPOSITOR-DESKTOP-QUALITY.ko.md`](../docs/archive/COMPOSITOR-DESKTOP-QUALITY.ko.md)에 있습니다.

## 포인터 제약·팝업·중첩 렌더링 개선의 근거

아래 정책·알고리즘·회귀 테스트는 이 저장소에서 새로 작성했습니다. 다른 컴포지터의
구현 코드를 가져오지 않았습니다. Smithay의 기존 API와 수명 규칙은 위와 같은
**v0.7.0**, 커밋 `a166cf4c94b5aedc332a65aa1dd753e8148829c3`의 MIT 소스에서
확인했습니다. 이는 외부 소스를 보지 않았다는 의미의 클린룸 구현 주장이 아닙니다.
기존 Smithay 유래 코드와 MIT 고지는 그대로 유지합니다. 공식 기능 문서에 따른
비교 범위와 실행별 검증 결과는
[`docs/COMPOSITOR-RUNTIME-QUALITY.ko.md`](../docs/archive/COMPOSITOR-RUNTIME-QUALITY.ko.md)에 기록합니다.

| 이 저장소 | 새로 작성한 부분과 확인한 근거 |
| --- | --- |
| `src/pointer_constraints.rs`, `src/input.rs`, `src/state.rs`, `src/handlers/mod.rs` | pointer-constraints의 lock·confine·수명·commit 적용 규칙을 Smithay 핸들러에 연결합니다. 매핑·키보드/포인터 포커스·팝업·잠금·컴포지터 상호작용에 따른 활성화와 해제, 사용자 탈출 및 재활성화 정책, 과도한 영역 연산 수의 제한은 독자 작성했습니다. 상대 이동 전달은 relative-pointer XML을 따릅니다. 중첩 winit의 호스트 절대 위치에서 얻는 이동량은 실제 raw 입력과 구분합니다. |
| `src/pointer_constraints/region.rs` | `wl_region`의 순서 있는 add/subtract, 표면 경계 및 입력 영역과의 교집합을 평가하고, 이동 선분이 처음 영역을 벗어나는 지점에 제한하는 계산은 독자 작성했습니다. 반열린 경계, 빈 영역, 구멍, 떨어진 영역, 좌표 오버플로와 부동소수점 경계를 검증합니다. Smithay 0.7의 표면 적중 시험이 입력 좌표를 정수로 반올림하는 동작도 실제 포커스와 맞춥니다. |
| `src/handlers/xdg.rs`, `src/activation.rs`, `src/handlers/activation.rs`, `src/shell.rs` | xdg-shell XML의 명시적 팝업 grab 및 중첩 부모 규칙을 바탕으로 좌석·매핑·실제 입력 serial·클라이언트·입력 원점과 현재 포커스를 검사하는 정책을 작성했습니다. 기존 입력 기록의 5초 유효 기간을 재사용하며, 살아 있는 중첩 팝업의 원래 trigger도 유지합니다. 요청 검증을 공유 grab 스택 변경보다 먼저 수행하고, 거부된 자식은 정상 부모를 유지하면서 장면에서 제거합니다. 포인터 grab 교체의 unset 훅이 새 키보드 grab을 취소하지 않도록 순서를 정하며, 부모 숨김·제거·독점 레이어 포커스 전환 때의 해제도 독자 작성했습니다. |
| `src/backend/winit.rs`, `src/backend/frame_clock.rs`, `src/backend/mod.rs`, `src/main.rs` | 현재 EGL 컨텍스트/표면 바인딩 후 버퍼 나이를 조회하고, 손상 이력을 재사용하며, 제출 실패 뒤 이력을 초기화하는 통합 코드를 작성했습니다. 타이머 요청부터 호스트 redraw까지 하나의 대기 상태로 합치고 실제 프레임 시작을 기준으로 출력 주사율에 맞춰 요청하는 정책은 독자 작성했습니다. ext-session-lock의 `locked` 통지가 보호 장면 제출 뒤에만 나가도록 강제 다시 그리기도 유지합니다. |
| `src/render/cursor.rs`, `src/render.rs`, `src/input/cursor_render_tests.rs` | 제약된 중첩 포인터의 실제 게스트 위치에 그릴 소프트웨어 커서의 도형·래스터화·캐시·배율 처리와 렌더 검증은 독자 작성했습니다. 외부 커서 테마, 이미지, SVG, 폰트 또는 다른 에셋을 들여오지 않았습니다. Smithay의 `MemoryRenderBuffer` 및 기존 렌더 요소 API를 사용합니다. |
| `src/test_support.rs`, `src/state.rs`의 테스트 생성자, `src/handlers/xdg/popup_tests.rs`, `src/input/pointer_constraint_tests.rs` | 실제 Wayland 클라이언트와 서버가 Unix socketpair로 통신하는 회귀 검사를 작성했습니다. 테스트 생성자만 사용하지 않는 공개 소켓 리스너를 만들지 않으며, 운영 경로의 리스너 생성은 유지합니다. |

확인한 Smithay 소스는 다음과 같습니다. 링크는 모두 같은 고정 커밋을 가리킵니다.

- [`src/wayland/pointer_constraints.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/wayland/pointer_constraints.rs): 제약 객체와 pending/current 영역, 활성화·해제·cursor position hint의 수명.
- [`src/desktop/wayland/popup/grab.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/desktop/wayland/popup/grab.rs), [`manager.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/desktop/wayland/popup/manager.rs): 공유 중첩 grab 스택, 포인터 unset 시 키보드 정리, 팝업 해제. 입력 serial의 정당성 검사는 컴포지터가 추가합니다.
- [`src/input/pointer/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/input/pointer/mod.rs), [`src/input/keyboard/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/input/keyboard/mod.rs), [`src/input/touch/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/input/touch/mod.rs): implicit grab의 serial·입력 원점, grab 교체 및 해제 훅.
- [`src/wayland/seat/pointer.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/wayland/seat/pointer.rs): 표면에서 나갈 때 포인터·제스처·스크롤 상태 및 제약을 정리하는 순서.
- [`src/backend/winit/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/backend/winit/mod.rs), [`src/backend/egl/surface.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/backend/egl/surface.rs), [`src/backend/renderer/gles/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/backend/renderer/gles/mod.rs): EGL 바인딩·렌더 프레임·버퍼 나이 조회·제출의 순서.
- [`src/backend/renderer/damage/mod.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/backend/renderer/damage/mod.rs), [`src/backend/renderer/element/memory.rs`](https://github.com/Smithay/smithay/blob/a166cf4c94b5aedc332a65aa1dd753e8148829c3/src/backend/renderer/element/memory.rs): 손상 이력과 재사용 가능한 메모리 렌더 요소.

프로토콜 근거는 upstream
[pointer-constraints XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/unstable/pointer-constraints/pointer-constraints-unstable-v1.xml),
[relative-pointer XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/unstable/relative-pointer/relative-pointer-unstable-v1.xml),
[xdg-shell XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/stable/xdg-shell/xdg-shell.xml),
[Wayland core XML](https://gitlab.freedesktop.org/wayland/wayland/-/blob/main/protocol/wayland.xml)의
`wl_region`·`wl_surface.set_input_region`,
[ext-session-lock XML](https://gitlab.freedesktop.org/wayland/wayland-protocols/-/blob/main/staging/ext-session-lock/ext-session-lock-v1.xml)입니다.

Smithay 0.7의 표면 leave 훅은 이미 비활성화된 persistent 제약에도 `deactivate`를
호출합니다. 따라서 사용자 탈출 뒤 나중에 표면을 떠나면 종료 통지가 다시 올 수 있습니다.
세션 잠금에서는 포인터 포커스를 먼저 해제한 뒤 내부 정책을 정리해 이 경로의 중복을
피합니다. 일반 leave의 제스처·스크롤·포커스 정리를 생략하는 우회나 의존성 교체는 하지
않습니다. 프로토콜 XML은 종료 통지를 더 이상 활성 상태가 아니라는 알림으로 정의합니다.

검증 범위는 구분합니다. 순수 시간·영역 테스트는 계산 정책을, socketpair 테스트는 실제
프로토콜 이벤트와 포커스·수명 전환을, pixman 렌더 테스트는 손상 이력과 커서 픽셀을
검증합니다. 이 결과만으로 실제 중첩 EGL 창·GPU 드라이버·DRM/KMS 동작을 검증했다고
주장하지 않습니다. 중첩 EGL 검사는 별도 실행 항목이며 실행 여부와 결과를 위 품질 문서에
기록합니다.

## 클린룸 구현

아직 없습니다. GPL-2.0-only이거나 라이선스가 불분명한 프로젝트의 동작이 필요해지면 그 소스를 열지 않고 명세·문서·실행 관찰만으로 `docs/`에 평문 동작 명세를 쓴 뒤 그 명세로 구현하고, 여기에 "clean-room"과 근거 문서를 기록합니다. 이 작업 중 labwc 소스는 읽지 않았습니다.

## Smithay MIT License

```
MIT License

Copyright (c) 2017 Victor Berger and Victoria Brekenfeld

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Overview text

The compositor embeds Marshmallow's existing `data/kwin/tabbox/org.marshmallow.switcher/contents/fonts/NanumSquareRoundR.ttf` (NAVER / NAVER Cultural Foundation). Its original copyright and SIL Open Font License text are in the adjacent `LICENSE-NanumSquareRound.txt`; include that notice when redistributing the compositor binary containing this font. `fontdue` (MIT OR Apache-2.0) and `ttf-parser` (MIT OR Apache-2.0) are separately licensed Cargo dependencies, pinned in Cargo.lock. No new font file is introduced.
