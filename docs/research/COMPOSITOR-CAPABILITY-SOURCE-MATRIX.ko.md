# 공개 기술 연구 31 — 독립 셸 컴포지터 5종의 실제 기능 계약 비교

2026-12-04 · WIN-E01–05 / INT-R04 · [기존 창 관리 연구](WAYLAND-WORKSPACE-STATE.ko.md)
#14의 최신 head [26b9c16](https://github.com/choru06/Marshmallow/tree/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0) (base refactor/standalone) 기준. 6개 Rust 모듈을 connector로 직접 읽어 snapshot capability와 dispatch 구현을 비교했다. 컴포지터 자체의 모든 가능한 기능 목록이 아니라 **현재 마시멜로 Rust adapter가 노출하는 범위**다. Rust compile, tests 및 실제 Wayland 세션은 미실행.

## 1. 고정 소스 근거

| 소스 (companion-shell/standalone/rust/src/) | blob |
| --- | --- |
| [lib.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/lib.rs) | 20cc4fd6df459e978cd56ac63140b9d00fd947cc |
| [kwin.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/kwin.rs) | 79fc1bdc96c4bf30c471e1ddf9dad91721a96283 |
| [niri.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/niri.rs) | 1a59c4de3b89de5f7579c82ddf69792daba48c04 |
| [wayfire.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/wayfire.rs) | be40f8bb2e9af095dc5a750c7d517adb3751081c |
| [labwc.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/labwc.rs) | bc53c2fde1394bb667e966f9570e3bd9af6d4acb |
| [ext_toplevel.rs](https://github.com/choru06/Marshmallow/blob/26b9c16e1f541e64d61d200dee5fb7f5eb1d42b0/companion-shell/standalone/rust/src/ext_toplevel.rs) | 8c074765dae65b607efd135b383f672379fa2c50 |

## 2. 현재 Rust snapshot capability

Y = 현재 코드에서 광고할 수 있음 (유효한 backend 연결 전제), C = 추가 조건 충족 시, — = 해당 adapter의 현재 광고 없음. Y도 실행 성공/현재 window의 개별 허용을 보장하지 않는다. fallback은 주력 후보 5종과 구분한다.

| 기능 | KWin | Hyprland | Niri | Wayfire | Labwc | ext-toplevel fallback |
| --- | --- | --- | --- | --- | --- | --- |
| 창 목록 | Y | Y | Y | Y | Y | Y |
| active-window / output-list | Y | Y | Y | Y | Y | — |
| 활성화 | Y | Y | Y | C | C | — |
| 닫기 | Y | Y | Y | C | Y | — |
| minimize / restore | Y | — | — | C | Y | — |
| maximize / unmaximize | Y | — | — | C | Y | — |
| fullscreen / unfullscreen | Y | — | — | C | C | — |
| 좌우 snap | — | — | — | C | — | — |
| 숫자 workspace 이동 | — | Y | — | — | — | — |
| workspace 목록·focus·ref 이동 | — | C | C | — | — | — |

KWin은 Plasma window management 기반 flags/UUID로 개별 가능 동작을 제한. Labwc의 focus는 seat가 정확히 하나일 때만 광고, fullscreen은 manager_version>=2. Wayfire는 list-methods 결과에 의존하며 maximize는 grid/slot_c와 grid/restore 모두 필요. Wayfire의 grid/slot_c는 plugin grid semantics이지 타 backend의 maximize와 완전히 같은 정책이라고 단정하지 않는다. Hyprland/Niri의 workspace ref 기능은 normalize 결과의 유효한 workspace 목록 및 해당 코드 조건에 의존. Hyprland는 번호 workspace만 지원하는 경로가 있으며 Niri의 u64 ID는 문자열로 유지한다.

공개 참조:
- [Hyprland dispatchers 0.54](https://wiki.hypr.land/0.54.0/configuring/dispatchers/)의 focuswindow/closewindow 및 movetoworkspacesilent. 실제 마시멜로는 typed verb/검증된 hex address 및 번호를 사용. 다른 dispatcher 임의 실행 없음.
- [Niri IPC](https://niri-wm.github.io/niri/IPC.html), [Action](https://niri-wm.github.io/niri/niri_ipc/enum.Action.html), [IPC crate](https://niri-wm.github.io/niri/niri_ipc/index.html): 요청 사이 상태가 달라질 수 있으며 현재 focus에 의존하는 연쇄 동작은 정확한 대상 보장을 못 한다.
- [wlr foreign toplevel management](https://wayland.app/protocols/wlr-foreign-toplevel-management-unstable-v1)과 [ext foreign toplevel list](https://wayland.app/protocols/ext-foreign-toplevel-list-v1)는 다른 프로토콜이다. 후자는 목록 fallback이며 활성화/닫기/geometry 제어를 발명하지 않는다.

## 3. 이전 연구 이후의 변경점

- Hyprland/Niri에 workspace-list/workspace-focus/window-move-workspace-ref가 추가됐다. 이전 문서의 목록·활성화 중심 snapshot 설명을 이 head 기준으로 갱신한다.
- Niri next_change는 WindowLayoutsChanged, WindowFocusTimestampChanged, WindowUrgencyChanged, WorkspaceUrgencyChanged, WorkspaceActiveWindowChanged를 snapshot 재요청 대상으로 삼지 않는다. 현재 snapshot이 소유하지 않는 geometry/urgency/focus timestamp 등을 무시해 불필요한 refresh를 줄인다. 기존 연구 02에서 제안한 전체 event reducer를 구현했다고 주장하지 않는다.
- lib.rs session_action_reply는 sessionEpoch 및 requestId를 범위 확인하고 workspaceRef 및 backend snapshot의 capability/target을 확인한다. batch close 등에서 부분 완료를 반환하며 중간 session 교체 및 target 변경을 검사하는 기존 테스트가 있다. 이를 보존한다.

## 4. Workspace Engine의 수용 조건

현재 capability 없는 동작은 숨김 또는 비활성으로 표시하고, 없는 geometry/active 상태를 임의 계산하지 않는다. 새 workspace는 UI상 레시피와 실제 backend 생성 권한을 구분한다. workspaceRef와 window ID는 영구 저장 키로 사용하지 않고 desktop ID/role/user-selected zone을 별도 recipe로 저장한다. 실제 이동/활성화 요청의 성공 응답은 postcondition 보장과 구분하고 새로운 snapshot에서 확인한다. 사용자 창을 닫거나 앱을 실행하는 동작에 대해 실패 시 자동 반복 금지.

- COMP-S01: #14 Rust 기존 fake backend 및 per-window capability/partial batch/sessionEpoch 테스트를 실제 cargo test에서 검증.
- COMP-S02: 5개 동일 장치·버전의 wayland-info/adapter snapshot 및 실제 actions, unsupported, reconnect, removed output·workspace, multi-seat.
- COMP-S03: Plasma fallback의 기존 KWinWindowFeed와 standalone KWin adapter 사이 state 계약 비교. IPC가 존재하는 것과 GUI에서 기능이 되는 것은 별개.
- COMP-S04: workspace recipe를 capability별로 degraded/partial preview 처리. 실제 창 geometry·app activation·IME·잠금·Portal·HDR·XWayland·Blender 평가.
- COMP-S05: 동일 장비에서 CPU/PSS, snapshot/IPC rate, p95 frame, input, idle power, 유지비까지 평가하고 주력 backend 선정. 이 문서로 순위나 승자를 정하지 않는다.

검증 수준은 실제 코드의 정적 기능 계약이다. 5개 컴포지터를 설치하거나 실행하지 않았고 Rust test/CI도 실행하지 않았다.
