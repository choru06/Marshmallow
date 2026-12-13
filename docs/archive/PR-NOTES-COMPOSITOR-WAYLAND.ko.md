# 전용 Wayland 컴포지터·렌더링·출력 PR 기록

> [문서 아카이브 목차](README.ko.md) · [공개 기술 연구 목차](../research/README.ko.md) · 통합 항목: **19건**

`compositor/` (`marshmallow-compositor`), 뷰포트·Overview, 버퍼·커서·DRM/DPMS/감마·Wayland 프로토콜 관련 PR 설계·검증 메모 통합본입니다.

## 수록 항목

| 원본 파일명 | 요약 제목 |
| --- | --- |
| `COMPOSITOR-IPC-BOUNDED-CAPTURE.ko.md` | 독립 세션 compositor IPC 출력 경계 |
| `CURSOR-BOUNDED-SEGMENTS.ko.md` | Cursor raster: bounded segment rejection |
| `DPMS-BACKEND-CAPABILITY.ko.md` | DPMS: backend power confirmation 이전 허위 Off 및 렌더 정지 방지 |
| `FOREIGN-TOPLEVEL-OUTPUT-MEMBERSHIP.ko.md` | 외부 창 관리 프로토콜의 출력 멤버십 |
| `FRAME-CALLBACK-SINGLE-VISIBILITY-PASS.ko.md` | 프레임 콜백 visibility 단일 순회 |
| `GAMMA-HARDWARE-CAPABILITY.ko.md` | Gamma control: 실제 CRTC ramp 크기와 하드웨어 실패 전달 |
| `GAMMA-TABLE-FD-CONTRACT.ko.md` | Gamma control: mmap table FD contract |
| `OUTPUT-MANAGEMENT-FIXED-TARGET.ko.md` | 출력 관리 Test/Apply의 실제 backend 계약 |
| `OUTPUT-MODE-BACKING.ko.md` | Output Mode Backing — 발표된 모드와 실제 렌더 타깃 일치 |
| `OUTPUT-SELECTOR-IDENTITY.ko.md` | 출력 변경의 전체 토폴로지 selector 검증 |
| `OVERVIEW-GLYPH-CACHE.ko.md` | Overview text의 반복 glyph rasterization 제거 |
| `OVERVIEW-GLYPH-CLIPPED-ROWS.ko.md` | Overview glyph clipped row blend |
| `OVERVIEW-GLYPH-ROW-CLIP.ko.md` | Overview 글리프 coverage 합성의 row clipping |
| `OVERVIEW-UNIFORM-PIXELS.ko.md` | Overview plate: uniform pixel fast path |
| `SCREENCOPY-LOCK-EPOCH.ko.md` | Screencopy 광고 및 잠금 세대 경계 |
| `VIEWPORT-GESTURE-TIME-CONSISTENCY.ko.md` | 스와이프의 시간 일관성과 즉시 관성 취소 |
| `VIEWPORT-GRAB-RELEASE-CLOCK.ko.md` | 뷰포트 모션: 입력 grab 해제 프레임의 시간 경계 |
| `VIEWPORT-OCCLUDED-FRAME-PROGRESS.ko.md` | 뷰포트 밖에 주차된 창의 프레임 콜백 복구 |
| `WAYLAND-OUTPUT-PROXY-OWNERSHIP.ko.md` | Wayland display proxy ownership |

---

## `COMPOSITOR-IPC-BOUNDED-CAPTURE` — 독립 세션 compositor IPC 출력 경계

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. MIT `companion-shell/standalone/compositor_ipc.py`는 기존 MAX_OUTPUT_BYTES=262144를 subprocess.run(capture_output=True)가 stdout/stderr 전체를 메모리에 보관한 뒤 적용했다. stderr도 표시 글자 수만 제한했다. 잘못된 helper는 메모리와 응답 시간을 불필요하게 소비할 수 있다.

대안: 임시 파일로 redirect하면 메모리는 절감하지만 디스크 쓰기가 제한되지 않는다. 스트림 하나씩 읽으면 다른 pipe가 채워져 교착할 수 있다. Linux 표준 라이브러리 selectors로 두 pipe를 독립적으로 drain, 각 256 KiB 저장 상한 및 추가 1 byte 판정, 64 KiB 이하 read. EOF 이후에도 같은 monotonic deadline으로 wait; timeout, cap 초과 및 예외 발생 시 직접 시작한 child만 kill/reap한다. process group이나 외부 daemon을 signal하지 않는다. 정상 JSON/argv/exit error 형식과 GPL compositor의 별도 프로세스 경계 보존. 의도적 계약 변경: stdout/stderr 초과는 즉시 해당 오류, invalid/nonfinite/None timeout은 실행하지 않고 invalid timeout. 과대 출력이 exit error/timeout보다 먼저 검출되면 크기 오류가 우선. 새로운 외부 코드/의존성 없음.

#### 실제 검증

Git blob SHA로 원본 모듈과 전체 unittest 파일을 byte-for-byte 복원했다 (74f834994077e403d29dc74046656f81dfb31bce, d0898a112f5d9e8d2f3efe2b1a04757c0c125608). Python 3.13.5, Linux. 실제 subprocess executable fixtures를 추가한 RED 17/19 (stdout/stderr limit 초과 시 기존 timeout). 별도 invalid-timeout RED 0/1. 최종 `python -B -W error::ResourceWarning tests/test_compositor_ipc.py -v` 20/20, 0 failures, 3.269s. 정확한 상한 2 streams, timeout after EOF, trickle output, child reap 및 기존 13 테스트 유지.

후보 blob: 352e63f79c250c392bb6ae1d334c8a9eb475e170, 9eed291ba169da83e86db9d37e6d28a10a21bb7e.

5 paired trials, one warmup, 각각 새 Python process에서 query 측정, Linux ru_maxrss(KiB, helper process 자체). 32 MiB synthetic stdout fixture (64 KiB writes 512회, 기존/후보 모두 reply too large). 아래 값은 container의 높은 startup RSS/스케줄링 영향을 포함하며 실기기 UI 성능 주장 아님.

| fixture | 기존 median ms / peak KiB | 후보 median ms / peak KiB |
| --- | ---: | ---: |
| 정상 JSON | 684.973 / 95628 | 654.757 / 95756 |
| 32 MiB reply | 776.462 / 161040 | 518.048 / 96012 |

Raw normal baseline: [[746.217,95628],[789.627,95636],[684.452,95624],[684.973,95632],[625.358,95500]], candidate: [[643.59,95884],[654.757,95760],[650.439,95756],[662.169,95756],[709.042,95756]]. Large baseline: [[736.677,161048],[788.214,161040],[776.462,161036],[682.889,161032],[824.434,161160]], candidate: [[492.657,96016],[517.678,96012],[570.162,96012],[518.048,96012],[541.883,96012]]. 전체 checkout/실제 compositor 및 CI는 미실행.

## `CURSOR-BOUNDED-SEGMENTS` — Cursor raster: bounded segment rejection

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. confined nested fallback cursor의 실제 9개 shape와 scale 1–4는 기존과 동일. 각 segment는 endpoint AABB 안에 있고 최대 stroke threshold는 1.75 logical px다. AABB에서 2px 밖의 sample은 정확한 distance 호출이 불필요하다. threshold 부근은 기존 hypot 수식 유지; dark stroke는 다른 segment에 의해 덮이지 않으므로 즉시 반환 가능. Arrow polygon fill의 crossing 계산은 그대로 유지. 캐시 hit, hotspot, premultiplied RGBA, damage/texture ID 및 scale 정책 변화 없음.

검증: 실제 Rust shape 좌표를 추출한 독립 V8 모델에서 모든 scale의 모든 4x supersample 1105920개가 일치. distance 호출 5529600→493367 (91.08% 감소). 동일 모델 27 cursor/sample, 2 warmup, 11 paired alternating, P50 1867→1531ms/P95 2074→1598ms. 실제 Rust wall time 또는 cursor latency 아님. Rust 원본 sample/raster를 보존한 전수 비교와 release benchmark 추가, 미실행. 기존 cache tests 유지. 외부 코드 없음. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml segment_rejection_preserves_all_supported_cursor_samples
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_bounded_segments -- --ignored --nocapture
```

## `DPMS-BACKEND-CAPABILITY` — DPMS: backend power confirmation 이전 허위 Off 및 렌더 정지 방지

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 신규 output-power SetMode는 logical HashMap만 변경하고 Off event를 보냅니다. 실제 backend는 connector/CRTC power commit을 하지 않으며 primary render_frame이 early return해서 마지막 framebuffer를 그대로 보여 줍니다. secondary는 해당 상태를 보지도 않고, wake_all은 production input 경로에 연결되지 않았습니다. 화면이 실제로 꺼지지 않고 조작 불가능하게 보일 수 있습니다.

현재 backend capability를 명시하고 지원되지 않은 경우 global을 광고하지 않음. handler bind/mutation에 같은 방어, render_frame에서 phantom Off early-return 제거. 권한을 넓히거나 가짜 DPMS를 소프트웨어 blank로 대체하지 않습니다. 실제 CRTC power transaction, pending flip/watchdog, lock protection, resume/wake ownership을 구현할 때에만 capability를 활성화해야 합니다. [wlr output power protocol](https://wayland.app/protocols/wlr-output-power-management-unstable-v1). 이 PR은 지원되지 않는 기능을 fail-closed로 표시하는 안전 복구이며 실제 DPMS 구현이 아닙니다.

TestServer trusted registry regression 및 stale internal flag render 경로 검사 추가. Rust/실기기 미실행.

## `FOREIGN-TOPLEVEL-OUTPUT-MEMBERSHIP` — 외부 창 관리 프로토콜의 출력 멤버십

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 wlr-foreign-toplevel-management는 visible stack window 전부를 primary output에만 연결합니다. 다중 출력에서 보조 화면에 배치된 창도 primary로 보고되며 spanning window, parked viewport cell의 출력 멤버십도 잘못됩니다. [protocol](https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1)과 [Smithay 0.7 Space](https://docs.rs/smithay/0.7.0/smithay/desktop/space/struct.Space.html) 기준.

실제 committed surface bbox와 output geometry의 양의 면적 교차, viewport cell clip을 교차합니다. 출력 경계에 닿기만 한 경우 제외. 현재 viewport 애니메이션, Overview thumbnail, occlusion, DPMS 상태가 논리 배치를 변경했다고 보고하지 않음. hidden/minimized/workspace unmap 제외. 클라이언트별 wl_output resource로 변환하여 기존 selective done 및 leave/enter 순서 유지. subscriber가 없으면 snapshot 생성 생략. #1705 창-workspace 멤버십 권한, #1683 mode 전환과 별도.

Rust pure 교차 9 cases, TestServer 실제 mapped window의 primary/secondary/span/edge/offscreen/minimize, 기존 black-box protocol에 output enter/leave/restore assertions 추가. Rust compiler/실제 compositor 실행 환경이 없어 미실행. 실제 다중 출력 dock/panel 검증 및 main 통합 CI 필요. 출력별 power 정책 및 전면 fullscreen occlusion의 새 의미는 도입하지 않습니다.

## `FRAME-CALLBACK-SINGLE-VISIBILITY-PASS` — 프레임 콜백 visibility 단일 순회

Smithay Window/LayerSurface send_frame은 각 surface tree에 primary scanout 또는 throttle 조건을 적용한다. 기존 렌더 프레임은 send_occluded_frames를 먼저 호출하고 동일 창/레이어 visibility를 다시 평가했다. 이제 렌더 프레임에서 창 및 layer를 한 번만 순회하고 동일한 visibility 조건으로 기존 primary closure 또는 None closure를 선택한다. idle heartbeat용 send_occluded_frames는 변경하지 않는다. lock surface와 pointer overlays도 동일 경로를 유지한다. 창/레이어 개별 surface callback timestamp, 1초 throttle, viewport/overview/lock 조건은 변경하지 않는다. 서로 다른 surface tree 간 호출 순서만 바뀌며 wl_surface.frame의 동일 surface 순서는 Smithay가 유지한다.

공식 참고:
- Wayland wl_surface.frame: https://wayland.freedesktop.org/docs/html/apa.html#protocol-spec-wl_surface-request-frame
- Smithay send_frame: https://smithay.github.io/smithay/smithay/desktop/struct.Window.html#method.send_frame

검증: 독립 V8 모델 637923개 surface 조건에서 기존/변경 콜백 적격 여부 일치, visibility 평가 1275846→637923회. 이는 실제 compositor wall-clock 측정이 아닌 구조적 연산량이다. 실제 headless viewport/strip 회귀에 보이는 창의 연속 콜백과 숨은 창의 throttle 공존 검사를 추가했다. Rust/Wayland 런타임이 없어 cargo/headless 실행은 CI 필요. #1597의 idle maintenance 동작을 보존한다.

## `GAMMA-HARDWARE-CAPABILITY` — Gamma control: 실제 CRTC ramp 크기와 하드웨어 실패 전달

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 이전 handler는 등록되지 않은 output에 256을 기본값으로 보내고 hardware 크기를 2..4096으로 clamp했습니다. Winit/순수 headless에는 실제 감마 경로가 없지만 gamma_size를 보내며, secondary CRTC의 크기는 초기화에서 누락됩니다. 하드웨어 적용 실패는 log만 남겨 client는 성공으로 오인할 수 있습니다.

실제 mapped Output과 backend identity에서 매 acquire 시 ramp 크기를 조회, 중복 이름/미지원/상한 외 크기 거부. 정확한 크기만 전달, 크기 변경은 기존 controller 실패 및 reset. apply_pending_gamma에서도 현재 hardware 크기를 재검증하고 실패 시 owner를 failed로 retire하며 한 번의 identity reset을 예약; reset 실패 시 무한 재시도 없음. 백엔드가 없는 경우 no-op 성공 제거. 기존 최대 할당/권한/exclusive 계약 유지. [wlr gamma protocol](https://wayland.app/protocols/wlr-gamma-control-unstable-v1)의 unsupported/failed 계약. #1681 FD 읽기와 독립이나 동일 파일의 일부 import/constant hunk 인접하므로 통합 시 두 변경 유지. VT 재개 때의 원래 calibration 복원과 실제 driver gamma 동작은 별도 검증이 필요합니다.

Rust unit tests: unsupported 4종, 정확 크기 4종, 기존 owner size 변경/실패/reset 1회/다른 output 격리. Rust compiler/DRM 미실행.

#### Wave 9 통합 검증

Wave 3의 `focus_ring_paint`, `super_tap_armed`, `input_reloader`, `reapply_input_config()`와 `add_extra_outputs()`의 `output_config::apply_output_configs(self)` 호출을 그대로 보존했습니다. 기존 gamma FD의 positional read 및 스트림 거부도 유지했습니다.

WSL에서 `CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-comp3`, `RUSTFLAGS="-D warnings"`로 지정된 gamma_control 단위 검사 13개가 통과했습니다. 미등록 출력 거부 회귀 검사는 변경 전 실패, 변경 후 통과를 확인했습니다. 위 원본 PR의 "Rust compiler/DRM 미실행" 기록과 구분하며 실제 DRM/CRTC 적용은 아직 검증하지 않았습니다.

전체 검사에서 `compositor/tests/prototype_protocols.rs::wlr_gamma_control_enforces_exclusivity_and_resets_on_disconnect`는 882행의 `gamma_size advertised`에서 실패했습니다. 순수 headless에는 감마 하드웨어가 없으므로 `failed`를 받고 크기를 받지 않는 계약으로 테스트를 갱신해야 합니다. 배타 소유권·disconnect reset의 프로토콜 검사는 감마 지원 백엔드가 있는 별도 fixture에서 검증해야 합니다. 해당 테스트 파일은 이번 작업의 소유 범위 밖이므로 수정하지 않았습니다.

MSRV 검증: 같은 WSL 환경과 `RUSTFLAGS="-D warnings"`로 `cargo +1.80.1 build --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor`가 통과했습니다. 전체 컴포지터 검사는 1088개 통과, 4개 실패, 22개 생략입니다. 실패는 위 감마 프로토콜 검사, `wlr_output_power_toggles_dpms_and_broadcasts`, `continuous_strip_reveals_wide_focused_tile_and_preserves_partially_visible_neighbor`, `viewport_clips_oversized_current_page_buffer_to_its_assigned_cell`이며 해당 통합 테스트 파일들은 수정하지 않았습니다.

## `GAMMA-TABLE-FD-CONTRACT` — Gamma control: mmap table FD contract

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 신규 gamma handler는 set_gamma에서 read_to_end를 동기 호출합니다. 바이트 한도는 EOF 대기를 제한하지 않으므로 writer가 열려 있는 pipe/socket은 compositor event loop를 정지시킬 수 있습니다. 정상 memfd의 공유 offset이 끝에 있으면 잘못된 길이로 판정됩니다. [wlr protocol](https://wayland.app/protocols/wlr-gamma-control-unstable-v1)은 memory-mappable RGB table을 정의하고 [wlroots example](https://github.com/swaywm/wlroots/blob/master/examples/gamma-control.c)은 anonymous file을 mmap합니다.

FD metadata의 regular file/정확한 크기 검증, bounded read_exact_at(0), 마지막 크기 검증. 동일 OFD offset을 변경하지 않고 FD 소유권 RAII 보존. pipe/socket을 읽지 않음. 기존 invalid-gamma/release/reset 처리 유지. concurrent same-size mutation이나 FUSE regular file의 임의 blocking까지 해결한다고 주장하지 않음. Rust unit tests: 실제 memfd/offset/길이와 writer가 열린 pipe/socket. Rust compiler 미설치로 cargo 미실행. 별도 로컬 Linux FD oracle 검증은 PR에 기록.

## `OUTPUT-MANAGEMENT-FIXED-TARGET` — 출력 관리 Test/Apply의 실제 backend 계약

기준 ea85ec5a15775cec6fbdb750ffbe4d824bf0d967. 기존 신규 output-management handler는 mode/enable을 Smithay Output/Space에만 변경하고 succeeded를 보냅니다. Headless render target(Pixman image/GLES buffer/direct KMS framebuffer)은 초기 할당된 크기를 사용하고 winit은 host resize가 target을 정합니다. FramePacer도 초기 refresh를 사용합니다. secondary unmap은 scanout을 해제하지 않으며 render_virtual은 해당 output의 lock/dirty를 계속 처리합니다. 논리 state만 변경하면 실제 mode/enable과 어긋나며 렌더/lock 실패를 초래할 수 있습니다.

[wlr output management protocol](https://wayland.app/protocols/wlr-output-management-unstable-v1)의 Test/Apply 응답 계약에 따라 공통 preflight를 추가. 현재 구현에서 지원되는 논리 position/scale/transform과 기존 mode 명시(동일 mode, custom refresh 0 포함)는 보존. 실제 backend 재할당/DRM modeset/blank가 필요한 전환은 어떠한 mutation 전에 failed. 기본 validation의 geometry/serial/전체 head 규칙은 유지. 향후 backend transaction이 구현되면 이 guard를 그 capability/preflight로 대체해야 합니다. 실제 mode switching 구현이 아니라 허위 성공과 화면 손상 방지입니다.

Rust regression: advertised/custom mode, refresh wildcard, enable/disable, 논리 32개 조합. 실제 Rust/Wayland/DRM은 현재 환경에서 미실행.

## `OUTPUT-MODE-BACKING` — Output Mode Backing — 발표된 모드와 실제 렌더 타깃 일치

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 새 TOML output 설정은 논리 Mode만 갱신한다. 가상 출력의 Pixman/GLES framebuffer는 초기 크기이고 FramePacer는 초기 refresh로 남는다. VKMS/DRM lease 및 winit도 native 판정만으로 다른 모드를 허용했다. 이 경우 compositor가 실제 지원하지 않는 해상도·주사율을 보고할 수 있다.

- KMS(일반, VKMS, lease, suspended) 및 winit은 실제 backend resize/modeset 없이는 다른 mode를 발표하지 않음. scale/transform/position 정책은 기존대로.
- 순수 headless는 먼저 새 Pixman/GLES buffer를 할당하고 성공한 경우에만 mode 게시. 최대 16M pixels(기존 screenshot budget과 동일). 실패하면 기존 mode/target/pacer 유지. 현재 geometry로 damage reset.
- 실제 프레임 주기를 변경하고 이미 예약된 timer는 최신 slower deadline을 재검사한다. 새 타이머 중복 없음. 기존 더 늦은 timer가 한 번 늦게 발화할 수는 있음.
- TestServer에서 실제 output mode 전환, render_frame 및 screenshot bytes, 과대 요청 이후 이전 모드 유지 검증 추가. FramePacer에서 예약된 timer의 slower period 검사 추가.
- 이 PR은 TOML 경로만 다룬다. wlr output management는 별도 #1683의 수정 영역이다. 로컬 Rust/Cargo 부재로 컴파일/실행 미확인; 실제 compositor CI 필요.

## `OUTPUT-SELECTOR-IDENTITY` — 출력 변경의 전체 토폴로지 selector 검증

기준 a71d92b0f9588771014f91f1316386182dcb86b1. #1258 Niri 단계별 확인과 기존 안전 rollback 보존. 기존 parser는 enabled subset에서만 이름 중복을 검사했습니다. 특히 KWin은 CLI가 numeric ID를 받으므로 다른 이름의 disabled 출력이 같은 ID를 가지면 하나의 활성 화면으로 잘못 인정합니다. wlr output head 이름은 활성 상태와 무관하게 유일해야 합니다([protocol](https://wayland.app/protocols/wlr-output-management-unstable-v1)); [kscreen-doctor](https://github.com/KDE/libkscreen/blob/master/src/doctor/doctor.cpp)는 JSON과 output selector를 제공합니다.

전체 raw records의 name 및 KWin numeric ID를 필터 이전 검증. wlr 비활성 head의 이름도 검증. KWin connected 및 연결된 head enabled, Hyprland disabled의 비Boolean 오염을 거부. Hyprland disabled field 생략은 기존 버전 호환을 위해 유지. 정상 inactive head는 활성 결과/기존 UI에 추가하지 않음. Niri map-key identity와 JSON duplicate-field 검사는 그대로 유지. 새 IPC나 변경 명령 없음. 권한이나 connector name 재사용의 원자적 예약을 보장하지 않음.

회귀: 5개 backend parser, KWin disabled/connected alias, Hyprland disabled alias, wlr 양쪽 순서 및 정상 inactive, malformed state, 실제 CLI preview/apply에서 managed/write 미호출. 로컬 Python 실행 범위와 결과는 PR에 후속 기록. 실제 Wayland compositor 및 화면 복구 실기기 검증 미완료.

## `OVERVIEW-GLYPH-CACHE` — Overview text의 반복 glyph rasterization 제거

기준 `8c1df618aee53ad01af8330087ff28e29db6db86`. Overview의 기존 label slot cache는 전체 text/width/scale이 같을 때만 재사용한다. 검색어 입력, 제목 변경, 슬롯 전환 시 전체 glyph bitmap을 다시 rasterize한다. 정적 번들 폰트의 coverage는 char+integer scale에만 의존하므로 11개 label slot과 공유하는 Glyphs cache를 도입한다. 512 entries/2MiB coverage payload 상한, FIFO eviction, 빈 coverage도 재사용, oversize bypass, renderer에 속한 buffer identity 및 기존 label cache 그대로. 색·clip·advance·ellipsis·premultiplied coverage·fallback 문자/scale 변경 유지. 새 dependency 없음. 실제 전체 label 메모리 상한이 아니라 추가 glyph coverage payload 상한임.

신규 Rust tests: 이전 raster 함수 원문과 10가지 제목 × 4폭 × 4scale의 전체 픽셀 bytes 비교; 폭/슬롯 변경에서 raster miss 불변, scale 분리, 3072 glyph churn에서 entry/byte bound 및 퇴출 후 재래스터 일치. 기존 Pixman label tests 유지. 별도 release 비교 `CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target cargo test --release --locked --manifest-path compositor/Cargo.toml compare_overview_glyph_cost -- --ignored --nocapture` (120개 변경 제목, 7회 교차 + warmup; 실제 title raster 경로). UI 프레임/실제 GPU 지표는 미측정.

CI 추가 제안: 기존 debug test binary의 비교 test를 별도로 실행한다(`cargo test --locked --manifest-path compositor/Cargo.toml compare_overview_glyph_cost -- --ignored --nocapture`). debug timing이며 release 비교는 위 명령으로 별도 재현. 테스트 전후 pixel equality와 miss count가 gate이고 timing은 runner 부하에 따라 달라지므로 hard wall-clock threshold를 두지 않는다. 통합 작업의 파일 소유 범위에 따라 `.github/workflows/compositor.yml`은 변경하지 않았다.

2026-12-09 WSL 통합 검증: Rust MSRV 1.80.1 build 성공. `RUSTFLAGS="-D warnings"`의 headless 43개, multi_output 4개, group_control 5개, config_cli 2개 통과(실기기·중첩 세션용 16개 기본 제외). 전체 Cargo 단위 검사는 소유 범위 밖 `compositor/src/wm/magnet.rs:124`의 `super::geometry` 경로 오류(E0433)에 차단되어, 이 오류 수정 뒤 재검증이 필요하다.

대체 단위 검증은 원본 파일을 수정하지 않고 `rustc --test -D warnings`의 임시 crate root에서 overview_text 및 wm의 focus/geometry/batch_layout/snap_assist/stack/snap_groups를 직접 참조했다. 255개 통과, 비교 벤치마크 1개 기본 제외 후 별도 실행 1개 통과. 해당 모듈의 전체 픽셀 비교와 기하 순서 비교도 통과했다. 최적화하지 않은 이 대체 바이너리의 120개 제목 비교 중앙값은 31.824ms → 11.139ms, distinct rasterization은 22개였다. Cargo 전체 단위 검사나 실제 입력·GPU 측정의 대체 통과로 간주하지 않는다.

## `OVERVIEW-GLYPH-CLIPPED-ROWS` — Overview glyph clipped row blend

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 bundled font glyph bitmap 합성은 모든 pixel에서 destination bounds 확인 및 4-byte write를 수행. glyph rect와 label rect의 교집합을 한번 계산한 뒤 row slice로 처리; 이미 동일 또는 더 높은 alpha는 premultiplied white RGBA invariant에 의해 변화 없음. Fontdue metrics/advance/fallback/ellipsis/cache keys와 eviction, glyph raster, 색, damage ID 및 GPU 경로 그대로. #1589 plate raster, #1594 cursor raster와 별개. 기존 실제 font byte reference test 그대로 사용.

독립 JS 모델: 8192 overlapping/offscreen synthetic glyphs, 누적 52199424 bytes 비교 전부 일치. 방문 2035238→260899, RGBA write 260899→27012; 합성 work count이지 actual Rust time이 아님. Rust 기존 160 font title/width/scale pixel tests + synthetic 8192 differential cases 추가, 컴파일러 없음으로 미실행. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml clipped_row_blend_matches_reference_for_overlapping_and_offscreen_glyphs
cargo test --locked --manifest-path compositor/Cargo.toml shared_glyph_cache_is_pixel_exact_across_titles_widths_and_scales
```

## `OVERVIEW-GLYPH-ROW-CLIP` — Overview 글리프 coverage 합성의 row clipping

#1633의 원래 기준은 `16a4d8c568bd56edc8df0052e80f53591b2b710f`이다.
#1626이 적용된 통합 HEAD에는 같은 최적화가 `blend_glyph`로 이미 들어 있으므로,
production helper를 하나만 유지하고 두 변경의 테스트를 합친다.

#### 합성 경로와 유지 조건

기존 glyph cache를 그대로 쓰고 glyph마다 output intersection을 한 번 계산한 뒤
연속 row slice로 합성한다. HEAD의 source 좌표 기준 clipping과 #1633의 destination
좌표 기준 clipping은 같은 교집합을 순회한다. HEAD 구현은 좌표를 `i64`로 확장하고
glyph 범위에서 교집합을 구하므로 음수 bearing과 완전히 화면 밖인 좌표를 처리한다.
픽셀마다 범위 검사를 반복하거나 별도 coverage 배열을 할당하지 않는다.

출력은 투명한 RGBA에서 시작하고 모든 쓰기는 premultiplied white의 네 성분을
같은 coverage로 채운다. 따라서 기존 alpha보다 coverage가 클 때만 네 바이트를
쓰면 기존 max coverage 합성과 바이트 단위로 같다. 투명 픽셀과 이미 덮인 픽셀은
쓰기를 생략한다. 일반적인 유색 RGBA 합성에 적용하는 최적화는 아니다.

font, advance/ellipsis, cache key/size, texture/damage identity는 변경하지 않는다.
새 의존성과 `unsafe`를 추가하지 않으며 MSRV는 Rust 1.80.1을 유지한다.

#### 보존한 검증

- HEAD의 `raster` 참조 함수 및 모든 기존 테스트와 `compare_overview_glyph_cost`를 유지한다.
- HEAD의 `clipped_row_blend_matches_reference_for_overlapping_and_offscreen_glyphs`는
  네 출력 크기별 2,048개 합성(총 8,192개)과 `i32::MIN`/`i32::MAX` 좌표를 검사한다.
- #1633의 `reference_cached_blit` 참조 함수와
  `clipped_coverage_matches_per_pixel_reference_with_overlap`을 유지한다.
  후자는 이미 coverage가 있는 출력에 signed clipping, overlap, 폭/높이 0을 포함한
  10,000개 조합을 기존 per-pixel reference와 비교한다.
- #1633의 `compare_clipped_glyph_blit_cost`를 유지한다. reference와 candidate 모두
  같은 glyph cache를 먼저 채운 뒤 120개 label을 합성하며, warmup 이후 순서를 번갈아
  15회 비교한다. 이 수치는 label CPU microbenchmark이며 일반 frame time이 아니다.

원래 #1633 문서의 V8 모델 수치(5,877,184 bytes 일치, pixel loop
3,786,024→86,018, RGBA writes 86,018→42,877)는 해당 브랜치의 과거 fixture 결과다.
이번 통합에서 V8 모델은 재실행하지 않았으므로 Rust/renderer 측정값으로 해석하지 않는다.

검증 환경은 WSL2 `Marshmallow`이며 외부 target 디렉터리는 사용자에게 허용된
`/mnt/d/_Dev/.marshmallow-cargo-target-comp2`를 사용한다. Rust 단위 검사 결과와
renderer·중첩 Wayland 세션의 실제 동작 검증은 구분한다.

```sh
export CARGO_TARGET_DIR=/mnt/d/_Dev/.marshmallow-cargo-target-comp2
export RUSTFLAGS='-D warnings'
cargo test --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor overview_text
cargo +1.80.1 test --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor overview_text
cargo test --locked --manifest-path compositor/Cargo.toml
cargo test --locked --release --manifest-path compositor/Cargo.toml --bin marshmallow-compositor compare_clipped_glyph_blit_cost -- --ignored --nocapture
```

#### 통합 검증 결과 (2026-12-09)

모든 Cargo 검사에 위의 `CARGO_TARGET_DIR`와 `RUSTFLAGS='-D warnings'`를 적용했다.

- stable (`rustc 1.100.1`): focused `overview_text` 검사 종료 코드 0,
  **6 passed, 0 failed, 2 ignored, 963 filtered out**.
- MSRV (`cargo +1.80.1 test`): 같은 focused 검사 종료 코드 0,
  **6 passed, 0 failed, 2 ignored, 963 filtered out**.
- `cargo test --locked --manifest-path compositor/Cargo.toml` 전체 검사는
  `src/group_overview.rs`의 `group_marker`(69행), `window_marker`(90행)가
  사용되지 않는다는 `dead_code` 오류로 non-test binary 컴파일에 실패했다.
  로그 저장용 pipeline 없이 명령을 직접 다시 실행해 실패와 실행 도구의 종료 코드 1을 확인했다.
  두 함수는 이번 담당 파일 밖에 있어 수정하지 않았다. 전체 검사를 통과한 것으로
  보고하지 않으며, 해당 경고 해결 후 재실행이 필요하다.
- 두 브랜치의 테스트 이름과 본문, `raster`와 `reference_cached_blit`을 모두 보존했다.
  HEAD production 소스는 그대로 유지했으며 #1633 테스트의 helper 이름은
  테스트 모듈 내부의 `use super::blend_glyph as blit_coverage`로 연결했다.
- 두 ignored timing 검사는 실행하지 않았다. release benchmark와 실제 renderer·중첩
  Wayland 세션도 실행하지 않았으므로 새 frame time 또는 성능 우위 수치를 주장하지 않는다.

전체 Cargo 로그는 외부 target 디렉터리의 `w8-overview-full-suite.log`에 남긴다.

## `OVERVIEW-UNIFORM-PIXELS` — Overview plate: uniform pixel fast path

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 SDF, AA coverage, 색 및 그림자 수식은 그대로 유지한다. outer=inner=1이면 원래 premultiplied RGBA가 정확히 [fill RGB,255]임이 확정된다. 그림자가 없는 outer=0이면 초기화된 투명 texel 그대로다. 이 두 경우에만 불필요한 채널별 곱셈·반올림·alpha clamp를 생략한다. 중간 coverage, rim, shadow에는 기존 계산. Skins LRU, texture identity, logical geometry, 렌더러, 외부 의존성 변화 없음. #1528의 QML CrystalFinish 및 #1543 GlyphCache와 별개다.

검증: 독립 JS 수식 모델 216개 plate, 81130896 RGBA bytes 모두 동일. 총 20282724 texel 중 17850534 uniform fill, 13432 transparent texel 빠른 경로. 동일 모델 12 plate/표본, 3 warmup, 15쌍 교대로 P50 1006→766ms, P95 1044→873ms. 이는 V8 모델만의 CPU raster time이며 Rust/GLES 또는 프레임 성능 주장이 아니다. Rust 원본 blend differential 216 조합과 release benchmark 추가, compiler/Qt/GPU 없음으로 미실행. Rust MSRV 1.80.1 유지. Draft.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml uniform_pixels_preserve_every_rgba_byte
cargo test --locked --release --manifest-path compositor/Cargo.toml benchmark_uniform_pixels -- --ignored --nocapture
```

## `SCREENCOPY-LOCK-EPOCH` — Screencopy 광고 및 잠금 세대 경계

기준 main 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. [wlr-screencopy protocol](https://wayland.app/protocols/wlr-screencopy-unstable-v1)은 frame별 SHM buffer event를 한 번 보내도록 정의합니다. 기존 구현은 ARGB와 XRGB를 두 번 광고해 v1~v3 클라이언트가 버퍼 할당·copy를 중복 처리할 수 있습니다. 원래 첫 광고인 ARGB8888만 발행하여 wire 계약을 맞춥니다. 기존 converter의 XRGB 지원은 호환성을 위해 유지합니다.

lock handler는 기존 lock_epoch를 lock/unlock마다 갱신합니다. frame 준비 시 이를 고정하고 copy 전 및 readback 후 재검사합니다. lock/unlock 사이에 보류된 요청은 실패하고 공유 메모리를 수정하지 않으며 quota는 기존 single-use take로 반환됩니다. 신규 요청은 정상 작동. trusted-client 제한 및 이미 완료된 캡처의 권한은 그대로입니다. 별도 capture cache나 protocol 확장은 없습니다.

실제 headless prototype protocol 회귀: v3 SHM event 1회, lock 전 frame 생성 → lock/confirm → unlock → stale copy 실패 및 sentinel SHM 전체 보존 → fresh copy 성공. Rust/Wayland runtime 부재로 미실행. v1/v2 및 실제 grim/portal/다중 출력 검증도 필요합니다.

## `VIEWPORT-GESTURE-TIME-CONSISTENCY` — 스와이프의 시간 일관성과 즉시 관성 취소

2026-12-09 · 기준 main `a71d92b0f9588771014f91f1316386182dcb86b1` · compositor GPL-3.0-or-later / Smithay 0.7 / Rust 1.80.1.

#### 선정과 비교

기존 [샘플링 연구](../research/VIEWPORT-GESTURE-SAMPLING-RESEARCH.ko.md)는 동일한 이동이 이벤트 간격에 따라 다른 페이지에 정착하는 수식을 재현했습니다. main의 `wm/gesture.rs`에 그 고정 EMA가 아직 존재합니다. #492, #512, #561의 연속 뷰포트 및 스트립, #1032의 취소와 입력 정책, #1192의 손상 기반 렌더링을 유지합니다. #1415의 검색 정렬, #1410의 Overview 응답 검증과는 다른 경로입니다.

| 공식 자료 | 적용할 원칙 및 한계 |
| --- | --- |
| [Windows Snap](https://learn.microsoft.com/en-us/windows/apps/desktop/modernize/ui/apply-snap-layout-menu) | 배치 선택과 확정을 분리. 정해진 영역은 자유 연속 이동과는 다른 모델. |
| [macOS/iPadOS Motion](https://developer.apple.com/design/human-interface-guidelines/motion), [focus](https://developer.apple.com/design/human-interface-guidelines/focus-and-selection/) | 움직임은 결과와 상태를 설명해야 하며 키보드 및 모션 감소를 보존. 공개 UI 지침은 WindowServer 내부 추정기의 명세가 아님. |
| [Android predictive back](https://developer.android.com/guide/navigation/custom-back/predictive-back-gesture) | 미리보기와 확정/취소의 분리. 앱의 지원 및 시스템 전환과 연결되며 데스크톱 자유 타일링의 규격은 아님. |
| [GNOME Overview](https://help.gnome.org/gnome-help/shell-workspaces-switch.html) | 일관된 작업 공간 탐색과 키보드 경로. 페이지 공간과 연속 창 스트립은 별개. |
| [KWin focus](https://docs.kde.org/trunk_kf6/en/kwin/kcontrol/windowbehaviour/index.html) | 사용자 초점 권한과 자유로운 정책. 설정 자유도 자체로 입력의 시간 일관성이 보장되지는 않음. |
| [COSMIC](https://system76.com/support/pop-basics), [cosmic-comp](https://github.com/pop-os/cosmic-comp) | 작업 공간별 타일링과 스택, Smithay 기반 구성. Marshmallow 고유의 배치 정책을 대체하지 않음. |
| [Hyprland](https://wiki.hypr.land/configuring/core/config-options/) | 스와이프 거리와 입력 설정 자유도. 동일 설정이라도 장치 입력 샘플 특성은 다를 수 있음. |
| [Niri](https://niri-wm.github.io/niri/Gestures.html), [redraw loop](https://niri-wm.github.io/niri/Development%3A-Redraw-Loop.html) | 연속 스트립을 직접 조작하며 프레임과 입력을 구분. Niri의 계수나 코드를 복사하지 않음. |
| [libinput gesture API](https://wayland.freedesktop.org/libinput/doc/latest/api/group__event__gesture.html) | begin/update/end 및 취소 경계 유지. finger count 변경은 새 시퀀스. |

이 자료는 공개 기능/계약 비교이며 실제 장치 간 UX 순위나 폐쇄 플랫폼 내부 구현을 입증하지 않습니다.

#### 구현

20 ms에서 기존 가중치 0.65를 보존하고 retention = 0.35^(dt/20), alpha = 1-retention으로 바꿉니다. 일정 속도에 대한 연속 샘플의 retention 곱은 전체 시간의 retention과 같으므로 양의 dt(1~100 ms), 동일 방향, 비포화 상태의 일정 속도 입력에서 샘플 수와 무관합니다. 20 ms는 기존 응답을 보존하기 위해 선택한 설계 기준이지 실측 입력 장치 주기는 아닙니다. 긴 공백은 기존처럼 관성을 폐기합니다. 동일 timestamp는 속도를 만들지 않되 정지/반전 시 이전 관성을 즉시 제거합니다. 위치는 계속 실제 delta를 따릅니다.

입력 장치 ID, 축 잠금, overscroll debt 제거, 100 ms stale gate, 0.65 px/ms flick threshold, 최대 120 ms projection/한 화면, 취소, 기존 화면 경계 및 모션 감소 정책은 그대로입니다. 페이지와 자유 폭 스트립이 동일 필터를 공유합니다. `input.rs`의 장치/시퀀스 라우팅과 `shell.rs`의 현재 배치 재검증/정착은 변경하지 않습니다. 새 의존성/프로토콜/타이머/외부 코드 없음.

#### 전후 재현과 검증 범위

동일 조건: 1000 논리 px 화면, 초기 -1370 px (200 ms 간격으로 관성 없음), 이후 -40 px/40 ms, 1~40 ms 간격, 즉시 release. V8 독립 산술 모델(원본과 후보 수식 전사, 실제 Rust 실행 아님).

| 간격 | 이전 속도(px/ms) | 후보 속도(px/ms) | 이전→후보 페이지 |
| ---: | ---: | ---: | ---: |
| 4 ms | -0.9999724 | -0.8775 | 2→2 |
| 10 ms | -0.9849938 | -0.8775 | 2→2 |
| 20 ms | -0.8775 | -0.8775 | 2→2 |
| 40 ms | -0.65 | -0.8775 | 1→2 |

양 방향·두 모드·8 간격·두 시간 원점의 64개 모델 비교에서 후보 정착 불일치 0 (기존 32). 동일 timestamp의 정지/반전 8개 모델에서 기존 ±312 px 관성이 남았으나 후보 0. 이 수치는 연산 모델이며 GPU/입력 지연의 실측치가 아닙니다. 동일 timestamp의 같은 방향 delta는 위치에만 반영하므로 일반적인 임의 가속/동일 시간 이벤트 병합까지 동등하다고 주장하지 않습니다.

Rust 회귀 3개를 기존 `wm::gesture::tests`에 추가: timestamp wrap, 양 방향, 두 모드, 불규칙 interval, 취소, 101 ms stale, 동일 timestamp 정지/반전/계속 이동. 기존 compositor CI의 기본 및 native-session 빌드, Rust 1.80.1 빌드, 전체 단위/headless 검사 대상에 포함됩니다. 로컬 컨테이너는 네트워크 및 cargo/rustc, Qt, 실제 Wayland/GPU/터치패드가 없어 컴파일 및 실기기 실행은 미확인입니다. 추가 측정 없이 UX 우월성 또는 CPU/GPU 개선율을 주장하지 않습니다.

병합 전: CI 성공, 실제 60/120/144 Hz 출력과 저/고 샘플률 터치패드에서 동일 논리 궤적 비교, 빠른/느린 제스처 및 reversals, 작업 공간 경계, 잠금/VT/hotplug/취소 및 reduced motion. 동일 장비에서 입력부터 presentation까지 p50/p95/p99와 오정착 비율, CPU 비용(새 powf 포함)을 전후 교차 측정. 실측으로 감도가 부적절하면 20 ms 기준을 재검토합니다.

## `VIEWPORT-GRAB-RELEASE-CLOCK` — 뷰포트 모션: 입력 grab 해제 프레임의 시간 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 viewport slide/strip settle은 grab 중 offset을 freeze하지만 매 dispatch의 tick만 갱신합니다. 이벤트 루프가 idle 상태에서 250ms 후 release를 받으면 grab이 이미 해제되어 그 250ms를 전환 경과시간에 포함합니다. 180ms slide는 첫 release frame에서 곧바로 끝나며 입력 local coordinate가 크게 뛰는 문제가 있습니다.

공통 AnimationClock은 현재 또는 직전 sample이 grab 중이면 delta=0을 반환합니다. 첫 release frame은 이전의 표시된 offset 유지, 다음 정상 frame부터 진행. 새 전환의 clock은 새로 초기화; 기존 논리 geometry와 render/hit-test shared offset 유지. 포인터 및 터치 모두 기존 grab 판정 재사용. 추가 타이머/렌더 부하 없음. 같은 dispatch 안에서 끝난 grab은 독립 표시 sample이 없으므로 별도 pause 처리하지 않습니다. #1523 설정 변경과 #1489 secondary recovery는 별도 경계.

순수 clock 회귀(1/16/250/500/30000ms gap), TestServer 실제 pointer grab viewport/strip 회귀 추가. Rust/Qt/GPU 로컬 미설치, 실제 cargo/실기기 실행 필요.

## `VIEWPORT-OCCLUDED-FRAME-PROGRESS` — 뷰포트 밖에 주차된 창의 프레임 콜백 복구

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [wl_surface.frame](https://wayland.freedesktop.org/docs/html/apa.html)에서는 숨은 surface에 정상 속도의 callback을 강제하지 않지만 Marshmallow는 lock/Overview에서 1초 throttle로 제한된 진행을 제공하고 있습니다. 기존 render::window_visible_in_scene은 viewport/strip hidden tile도 분류하지만 250ms maintenance의 service_occluded_frames는 lock/Overview에만 진입합니다. 숨은 tile callback-only commit이 throttle 만료 전에 처리되면 이후 출력이 idle이 되어 다음 callback이 정체됩니다.

기존 maintenance 진입 조건에 active viewport layout을 포함(continuous strip도 viewport_enabled). 기존 scene visibility, Smithay per-surface throttle 및 모든 visible callback 경로는 그대로. 새 타이머/강제 repaint 없음. 일반 floating workspace의 기존 idle fast path 유지. 이미 있는 #1489 secondary recovery와 같은 파일의 다른 독립 함수 수정; 통합 시 둘 다 보존 필요.

headless integration test는 viewport/strip 각각 1 column, 두 실제 Wayland 클라이언트, focus 이동 후 숨은 창의 연속 callback 두 건을 display.sync 없이 읽고 간격 >=1000ms 검증. 기존 render visibility/throttle 및 event loop heartbeat를 정적으로 확인했으나 Cargo/Rust runtime 및 실제 Wayland 테스트 실행하지 못함. Callback latency 실제 계측 및 viewport의 background CPU 비용 검증 필요.

## `WAYLAND-OUTPUT-PROXY-OWNERSHIP` — Wayland display proxy ownership

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. wl_registry global name은 현재 광고되는 global의 이름이며 wl_output proxy identity와 다르다. [Wayland protocol](https://wayland.freedesktop.org/docs/book/Protocol.html), [registry specification](https://wayland.freedesktop.org/docs/html/apa.html). 기존 Dispatch는 userdata인 global name으로만 output을 찾아 event를 적용했다. 제거된 proxy의 늦은 event가 같은 이름을 다시 사용한 새 output의 초기 done을 오염시키지 않도록 실제 bound proxy equality도 확인한다. 현재 관측하는 wl_output/legacy/idle protocol 이름 중 중복 광고는 feed.failed로 종료한다. 기존 done transaction, 128개 상한, 완전 inventory 정책, 정상 제거/재광고를 보존한다. #1548/#1588의 QML output 경계와 별개 daemon protocol ingress이다.

검증: 독립 V8 state/event 모델 5,000 traces ×48 events (240000); 후보 관측은 owner-filtered oracle과 동일, 이전 방식은 4841 traces에서 다른 최종 상태. 실제 Rust helper 회귀 2개 추가(늦은 Name/Scale/Done, duplicate, 정상 재광고), 기존 done 테스트 유지. Rust/Wayland 서버 통합 미실행, Draft. 신규 의존성 없음.

```sh
cargo test --locked --manifest-path companion-shell/standalone/rust/Cargo.toml wayland_outputs
```
