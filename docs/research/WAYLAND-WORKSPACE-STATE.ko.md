# 공개 기술 연구 02 — Wayland 창 관리·이벤트 상태·독립 세션

2026-12-04 · R-WIN-02 / WIN-01 · [기술 전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: Niri 공개 IPC와 #14 Rust adapter 소스 정적 대조, 합성 이벤트 모델 실행. 독립 로그인 세션이나 실제 compositor 미실행.

## 1. Niri: 현재 adapter의 이벤트와 snapshot 비용

[#14 niri.rs @ed8e728](https://github.com/choru06/Marshmallow/blob/ed8e728536818cf02c49b894740e804988351273/companion-shell/standalone/rust/src/niri.rs)의 snapshot()은 Windows, Workspaces, Outputs 세 요청을 따로 읽어 normalize한다. subscribe()는 EventStream 응답을 읽은 BufReader를 유지하며 별도 action 연결을 사용한다. next_change()는 Window/Workspace/Output으로 시작하는 이벤트를 변경 신호로 반환한다. 절대 읽기 deadline, 분할 프레임, u64 ID 문자열화, buffered event 보존 테스트가 있다. 기존 보호를 유지해야 한다.

[Niri IPC](https://niri-wm.github.io/niri/IPC.html)와 [niri_ipc Event 26.4.0](https://niri-wm.github.io/niri/niri_ipc/enum.Event.html)을 대조하면 EventStream은 연결 초기에 현재 상태를 전달하고 이후 상태 변경을 보낸다. 각각의 이벤트는 완전히 원자적이지 않을 수 있고, workspace 삭제가 창 이동보다 먼저 도착할 수 있다. 따라서 모든 이벤트마다 별도 snapshot을 다시 요청하는 대신 이벤트 reducer를 연구할 여지가 있다. 이는 현재 adapter에 실제 오류가 재현되었다는 뜻은 아니다.

| 이벤트 | reducer 계약 |
| --- | --- |
| WorkspacesChanged | 전체 workspace map 교체, 없는 ID 삭제 |
| WindowsChanged | 전체 window map 교체, 없는 ID 삭제 |
| WindowOpenedOrChanged | ID별 upsert; focused이면 나머지 focus 해제 |
| WindowClosed | ID별 제거, 관련 focus 무효화 |
| WindowFocusChanged | 지정 ID만 focused; null이면 모두 해제 |
| WorkspaceActivated | 출력별 active와 전역 focused를 구분 |
| WorkspaceActiveWindowChanged | workspace 내 active window 별도 |
| WindowLayoutsChanged | 기존 ID의 geometry만 반영; 미확인 ID는 안전하게 재동기화 |

초기 WindowsChanged/WorkspacesChanged를 모두 받은 뒤에만 해당 부분 ready. output 정보는 별도 조회가 필요할 수 있으므로 출력 정보의 freshness/ready 상태를 따로 둔다. 이벤트에 등장하는 workspace ID가 아직 없으면 output=null로 표시하고 삭제나 다른 출력으로 임의 이동시키지 않는다. 완전한 초기 이벤트 목록과 지원 버전은 실제 대상 compositor에서 확인한다. 모르는 이벤트는 버전 정책에 따라 무시/진단, 알려진 필드 오류나 EOF는 재연결·기존 snapshot 폐기. 문자열 ID를 JS Number로 변환하지 않는다.

## 2. 실행한 합성 reducer 연구

다음 7개 이벤트 시나리오를 JavaScript Map 기반 모델로 실행했다. 실제 Niri/Rust adapter 실행은 아니다. ID는 JSON bridge에서 문자열로 변환한 가상 ID를 사용했다.

```js
let windows = new Map(), workspaces = new Map(), ready = new Set();
function apply(e) {
    const [type,v] = Object.entries(e)[0];
    if(type === "WindowsChanged") {
        windows = new Map(v.windows.map(w=>[w.id,{...w}]));
        ready.add("w");
    } else if(type === "WorkspacesChanged") {
        workspaces = new Map(v.workspaces.map(w=>[w.id,w.output]));
        ready.add("s");
    } else if(type === "WindowOpenedOrChanged") {
        if(v.window.is_focused) for(const w of windows.values()) w.is_focused=false;
        windows.set(v.window.id,{...v.window});
    } else if(type === "WindowClosed") {
        windows.delete(v.id);
    } else if(type === "WindowFocusChanged") {
        for(const w of windows.values()) w.is_focused=(w.id===v.id);
    }
    return {ready:ready.size===2,windows:[...windows.values()].map(
        w=>[w.id,workspaces.get(w.workspace_id)??null,w.is_focused])};
}
const events=[
 {WorkspacesChanged:{workspaces:[{id:"10",output:"DP-1"}]}},
 {WindowsChanged:{windows:[{id:"1",workspace_id:"10",is_focused:true},
                           {id:"2",workspace_id:"10",is_focused:false}]}},
 {WorkspacesChanged:{workspaces:[{id:"11",output:"DP-2"}]}},
 {WindowOpenedOrChanged:{window:{id:"1",workspace_id:"11",is_focused:true}}},
 {WindowFocusChanged:{id:"2"}},
 {WindowClosed:{id:"2"}},
 {WindowFocusChanged:{id:null}}
];
for(const e of events) console.log(apply(e));
```

| 이벤트 | ready | 창 1 출력 / focus | 창 2 출력 / focus |
| --- | --- | --- | --- |
| 초기 workspace | false | 없음 | 없음 |
| 초기 windows | true | DP-1 / Y | DP-1 / N |
| 기존 workspace 삭제 | true | unknown / Y | unknown / N |
| 창 1 이동 | true | DP-2 / Y | unknown / N |
| 창 2 focus | true | DP-2 / N | unknown / Y |
| 창 2 닫기 | true | DP-2 / N | 없음 |
| focus null | true | DP-2 / N | 없음 |

모델의 ready는 초기 두 타입 수신 여부일 뿐 모든 필드가 일관되거나 쓰기 허용이라는 뜻이 아니다. unknown 출력에 대한 배치/이동은 별도 capability+freshness 검증 후 처리해야 한다. 테스트에서 workspace 삭제 직후 창을 잃지 않고, focus는 최대 하나이며, 닫힌 창은 남지 않았다. 이 모델은 malformed/중복/재연결/실제 raw u64 JSON을 처리하지 않으므로 생산 구현으로 복사하지 않는다.

## 3. Workspace restore와 Wayland 활성화

[PowerToys Workspaces](https://learn.microsoft.com/en-us/windows/powertoys/workspaces)는 앱 시작 이후 실제 창을 이동시키고, 기존 창 사용 여부와 앱별 실행 인자에 따라 결과가 달라진다. [FancyZones](https://learn.microsoft.com/en-us/windows/powertoys/fancyzones)는 layout 및 zone 정보를 저장하지만 여러 DPI의 출력에는 제약이 있다. 마시멜로는 좌표를 고정 절대 픽셀로 저장하지 않고 출력의 logical work area 대비 비율로 zone을 보존한다.

- manifest: version, workspace 이름, desktop ID, role, output preference, zone (x,y,w,h in [0,1]), launch policy. 사용자 선택 파일 grant는 별도 저장. raw shell command/CLI 임의 입력 제외.
- exact desktop ID와 실제 compositor app_id 연결이 다를 수 있으므로 별도 매핑/사용자 확인. 기존 앱 catalog의 case-sensitive desktop ID를 보존하고 compositor의 normalized appId를 원본 ID로 간주하지 않는다.
- action 처리: session+generation+opaque target ID+capability+deadline. dispatch 성공은 요청 접수일 수 있으므로 재관찰로 실제 위치/상태 확인. timeout은 unknown outcome. 창이 중간에 닫히면 복원할 수 없는 항목을 표시.
- [Desktop Entry Specification](https://specifications.freedesktop.org/desktop-entry/latest-single/)의 DBusActivatable·TryExec·Exec 필드 코드 규칙을 따른 기존 launch 경로 사용. desktop 파일 내용을 shell eval하지 않는다.
- [GlobalShortcuts Portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.GlobalShortcuts.html)은 사용자 및 backend가 허용한 shortcut 등록과 activation token을 지원한다. 단축키 설정 UI는 실제 backend/승인에 따르며 root 키 감청으로 대체하지 않는다.

## 4. 독립 로그인·잠금의 출시 조건

[Session lock protocol](https://wayland.app/protocols/ext-session-lock-v1)은 lock 요청만으로 잠겼다고 확정하지 않는다. compositor의 locked 또는 finished 확인, 모든 출력 lock surface, 첫 configure/ack 이후 buffer, 새 출력의 lock surface 생성이 필요하다. locked 이후 일반 destroy가 아니라 인증 완료 후 unlock_and_destroy를 사용한다. 이 프로토콜은 인증 구현 자체가 아니다. 기존 Plasma 잠금 화면 또는 검증된 locker를 사용하고 MallowKit의 일반 장식 창을 인증 화면으로 사용하지 않는다.

[Portal System Integration](https://flatpak.github.io/xdg-desktop-portal/docs/system-integration.html)의 desktop별 backend 선택 설정을 조사했다. 독립 세션은 XDG_CURRENT_DESKTOP 및 해당 portal 설정을 정확히 구성해야 하며 Plasma의 사용 중인 D-Bus 서비스/portal 설정을 강제로 교체하지 않는다. FileChooser, ScreenCast, RemoteDesktop, GlobalShortcuts는 backend별 독립 capability로 검증한다. 시작/종료 시 세션 ID 변경, AI lease 폐기, 알림 소유권 반환 및 fcitx5 후보창 확인.

## 5. 후속 구현 티켓

| ID | 수용 조건 |
| --- | --- |
| WIN-E01 | #14의 기존 timeout/EOF/frame 테스트 유지; EventStream 전체/증분 reducer를 opt-in 비교 |
| WIN-E02 | workspace 삭제→창 이동, focus null, 중복 full snapshot, u64 최대치, unknown ID, reconnect generation fixture |
| WIN-E03 | 이벤트 1k/10k synthetic replay에서 snapshot 요청 수와 CPU/RSS/p95; 실제 Niri에서 idle 및 burst 대조 |
| WIN-E04 | zone import/preview/restore, negative origin·회전·출력 제거·분수 배율·중복 앱 창 fixture |
| WIN-E05 | 5개 compositor 기존 평가표를 실제 장치에서 수행; lock/portal/IME/Blender 통과 여부 우선 |
| WIN-E06 | shortcut permission·취소·backend 미지원, focus activation 오류, 종료 후 접근 권한 정리 |

현재 연구는 이벤트의 의미와 별도 모델만 검증했다. #14의 실제 결함이나 성능 개선 수치, 최적 compositor를 단정하지 않는다. 생산 adapter 변경은 #14/standalone 통합 이후 별도 PR에서 검토한다.
