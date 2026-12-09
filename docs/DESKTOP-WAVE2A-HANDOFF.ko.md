# Wave 2A: 데스크톱 탐색·명령 팔레트 통합 인계

## 비교와 결정

비교 기준 HEAD는 `3d6fad2e`입니다. 읽기 전용 Git 명령으로 각 merge-base부터 끝까지 변경 목록을 조사했습니다. 인덱스·브랜치·소유 범위 밖 파일은 수정하지 않았습니다.

- #845: `origin/feat/desktop-navigator`, `7e15ca9bd04ad09378384b75ed8f8e32c1697379`
- #861: `origin/feat/desktop-command-palette`, `0d3dc84904d0003bd4f52b5237ee5608c3fe4496`

Navigator와 Palette는 서로 대체하지 않습니다. Navigator는 v5 카탈로그의 앱 묶음·독립 스냅 그룹 검색과 실시간 페이지 이동을, Palette는 v4 개별 창 검색·오프라인 공간 경로·상태별 프로필 검색을 보존합니다. 둘을 한 결과 모델로 섞으면 앱 대표 창과 개별 창, 실제 공간 전환과 Overview 열기의 의미가 달라집니다. `navigator`·`palette`를 별도 진입점으로 유지하고 공통 관리자·창 찾기·Overview로 연결합니다.

| 공유 파일 | 두 팁의 차이와 최종 선택 |
| --- | --- |
| `GroupProfileLogic.js` | #845의 `exactIndex()`만 차이. 함수와 세 단언을 모두 보존하고 관리자에서도 사용합니다. `selectIndex()`의 기존 폴백 API도 그대로 둡니다. |
| `GroupProfileTool.qml` | #861의 일련번호 진입 요청·조회/제어 세대 검사·숨김 시 정리·자동 복원 포기 후 재조회 유지. #845의 `requestProfile()` 복원. 새 요청은 새 목록을 받기 전까지 선택하지 않으며 사라진 이름은 기본 슬롯으로 바꾸지 않습니다. 일반 제어 실패 중 새 프로필 인계도 다시 조회하도록 보강했습니다. |
| `WindowSearchLogic.js` | 두 팁이 동일합니다. 전체 내용을 보존했습니다. |
| `WindowSearchTool.qml` | #861의 초기화 보호·`entryIntent` 유지. #845의 `openQuery()`·`navigatorRequested`·탐색 버튼 복원. 팔레트 연결도 제공합니다. |
| `WorkspaceOverviewLogic.js` | #861이 추가한 `dragScrollDelta()`와 기존 이동 검사를 모두 보존했습니다. |
| `WorkspaceOverviewTool.qml` | #861의 진입 공간 인계, 세대별 재조회, flick 중단, 드래그 가장자리 스크롤, 포커스 추적 해제, 프로필 수와 개별 이름 버튼, 문자열 delegate 역할 유지. #845의 `navigatorRequested`·탐색 버튼도 유지했습니다. |

QML 실행에서 객체 전개 구문 `{...obj}`가 Qt 6.12.1 파서 오류를 일으켜 해당 구문만 `Object.assign()`으로 바꿨습니다. 배열 전개와 Node 전용 테스트 문법은 유지했습니다. Navigator·Palette·WindowSearch의 확인에서 Esc를 누르면 확인을 취소하고 검색창으로 돌아갑니다.

현재 HEAD에는 `companion-shell/Theme.qml`이 없습니다. 실제 공통 계약인 `Config.qml`, `MotionStyle.qml`, `ToolPage`, `ToolField`, `ToolChoice`, `TouchButton`, `ToolLabel`과 기존 디자인 토큰을 재사용했습니다. 새 테마·모션 체계는 만들지 않았습니다.

## 조사한 비컴포지터 변경과 담당 경계

각 팁의 변경 목록에서 `compositor/**`를 제외한 파일은 아래와 같습니다. 공유 경로는 두 팁 모두 조사했습니다.

| 경로 | 처리 |
| --- | --- |
| `companion-shell/DesktopNavigator{Logic.js,Tool.qml}` | #845에서 가져옴 |
| `companion-shell/DesktopPalette{Logic.js,Tool.qml}` | #861에서 가져옴 |
| `companion-shell/GroupProfile{Logic.js,Tool.qml}` | 양쪽 합성 |
| `companion-shell/WindowSearch{Logic.js,Tool.qml}` | 양쪽 합성 |
| `companion-shell/WorkspaceOverview{Logic.js,Tool.qml}` | 양쪽 합성 |
| `tests/test_desktop_navigator_logic.js` | #845 전체 보존 |
| `tests/test_desktop_palette_logic.js` | #861 전체 보존 |
| `tests/test_group_profile_logic.js` | #845의 추가 단언까지 보존 |
| `tests/test_window_search_logic.js` | 공통 전체 보존 |
| `tests/test_workspace_overview_logic.js` | #861의 가장자리 스크롤 검사까지 보존 |
| `tests/qml/tst_everyday_tools.qml` | 기존 파일을 수정하지 않고 소유 범위의 독립 스위트 5개로 관련 컴포넌트 검사를 옮김. ToolsPanel 경로 검사는 아래의 Wave 2B 작업 |
| `docs/COMPOSITOR.ko.md` | 원래 파일 대신 `DESKTOP-SEARCH.ko.md`, `SNAP-GROUP-PROFILES.ko.md`, `WORKSPACE-OVERVIEW.ko.md`에 현재 기능과 제약을 합쳐 기록 |
| `companion-shell/ToolsPanel.qml` | Wave 2B 연결 필요; 아래 코드 참고 |
| `companion-shell/ScreenShell.qml` | Wave 2B 허용 탭 목록 확장 필요 |
| `.github/workflows/everyday-tools.yml` | Wave 2B Node·QML 검사 명령 추가 필요 |
| `.github/workflows/compositor.yml` | Wave 2B 양쪽 paths에 그룹 제어 프로토콜 추가 필요 |
| `protocols/marshmallow-group-control-v1.xml` | Wave 2B가 #845의 v5 및 `catalog since="5"`를 보존해야 함. #861의 v4로 교체하면 Navigator가 작동하지 않음 |

문서·모듈·테스트는 모두 이 작업의 소유 경로에만 추가했습니다. 최종 생성 파일은 모듈 10개, Node 테스트 5개, QML 스위트 5개, 문서 4개입니다.

## Wave 2B: ToolsPanel.qml

추가 import:

```qml
import "DesktopPaletteLogic.js" as Palette
import "GroupProfileLogic.js" as Profiles
```

기존 `tabs`를 다음 전체 목록으로 확장합니다. 아래 인덱스와 pane 선언은 이 순서를 기준으로 합니다.

```qml
readonly property var tabs: [["units", "단위"], ["ratio", "비율"], ["color", "색상"],
    ["date", "날짜"], ["text", "글자"], ["world", "세계"], ["split", "정산"],
    ["zones", "창 배치"], ["profiles", "작업 환경"], ["overview", "작업 공간"],
    ["window-search", "창 검색"], ["navigator", "통합 탐색"], ["palette", "통합 검색"],
    ["random", "뽑기"]]
property int routeSerial: 0
property var profileIntent: null
property var overviewIntent: null
property var searchIntent: null
function openRoute(route) {
    if (!route) return;
    if (route.kind==="profile"&&Profiles.validName(route.name)) {
        profileIntent={serial:++routeSerial,name:route.name};
        stateModel.toolTab="profiles";
    } else if (route.kind==="workspace"&&Number.isInteger(route.workspace)&&route.workspace>=1&&route.workspace<=9) {
        overviewIntent={serial:++routeSerial,workspace:route.workspace};
        stateModel.toolTab="overview";
    } else if (route.kind==="search"&&Palette.validQuery(route.query)) {
        searchIntent={serial:++routeSerial,query:route.query};
        stateModel.toolTab="window-search";
    } else if (route.kind==="tool"&&tabs.some(row=>row[0]===route.tab)) {
        stateModel.toolTab=route.tab;
    }
}
```

`zones` pane 뒤에 다음 다섯 pane을 추가하고 기존 RandomTool pane의 `index`를 **13**으로 바꿉니다. 진입 데이터는 imperative Loader 접근 대신 바인딩으로 전달하므로 아직 로드되지 않은 목적지와 같은 탭의 반복 이동도 처리합니다. 두 소스 브랜치의 `ToolPane` 애니메이션 구현은 현재 HEAD 그대로 둡니다.

```qml
ToolPane {
    index: 8
    form: Component { GroupProfileTool {
        theme: tools.theme; active: tools.currentTool==="profiles"
        entryIntent: tools.profileIntent
        onCopyRequested: text => tools.copy(text)
    } }
}
ToolPane {
    index: 9
    form: Component { WorkspaceOverviewTool {
        theme: tools.theme; active: tools.currentTool==="overview"
        entryIntent: tools.overviewIntent
        onProfilesRequested: tools.openRoute({kind:"tool",tab:"profiles"})
        onProfileRequested: name => tools.openRoute({kind:"profile",name:name})
        onSearchRequested: tools.openRoute({kind:"search",query:""})
        onNavigatorRequested: tools.openRoute({kind:"tool",tab:"navigator"})
        onPaletteRequested: tools.openRoute({kind:"tool",tab:"palette"})
    } }
}
ToolPane {
    index: 10
    form: Component { WindowSearchTool {
        theme: tools.theme; active: tools.currentTool==="window-search"
        entryIntent: tools.searchIntent
        onOverviewRequested: tools.openRoute({kind:"tool",tab:"overview"})
        onNavigatorRequested: tools.openRoute({kind:"tool",tab:"navigator"})
        onPaletteRequested: tools.openRoute({kind:"tool",tab:"palette"})
    } }
}
ToolPane {
    index: 11
    form: Component { DesktopNavigatorTool {
        theme: tools.theme; active: tools.currentTool==="navigator"
        onProfileRequested: name => tools.openRoute({kind:"profile",name:name})
        onWindowSearchRequested: query => tools.openRoute({kind:"search",query:query})
        onToolRequested: name => tools.openRoute({kind:"tool",tab:name})
    } }
}
ToolPane {
    index: 12
    form: Component { DesktopPaletteTool {
        theme: tools.theme; active: tools.currentTool==="palette"
        onRouteRequested: route => tools.openRoute(route)
    } }
}
```

## Wave 2B: ScreenShell.qml / shell.qml / ShortcutCatalog.js

`ScreenShell.qml`의 기존 `openTools(tab)` 분기를 확장합니다.

```qml
function openTools(tab) {
    if (["units", "ratio", "color", "date", "text", "world", "split", "zones",
         "profiles", "overview", "window-search", "navigator", "palette", "random"].includes(tab)) toolTab=tab;
    openPage("tools");
}
```

`shell.qml`은 이 클러스터에서 변경이 필요하지 않습니다. 기존 `ScreenShell` → `Surface` → `ToolsPanel` 경로를 사용합니다. 두 팁 모두 새 전역 단축키를 정의하지 않았으므로 기존 IPC `showTools()`의 동작도 유지할 수 있습니다. 전역 키를 임의로 배정하지 않습니다.

`ShortcutCatalog.js`에는 전역 단축키 대신 기존 `tools` 그룹의 `entries` 뒤에 실제 검색창 키만 추가할 수 있습니다.

```javascript
{id: "search-result", keys: [["↑"], ["↓"]], label: "검색창에서 결과 선택", needs: "any"},
{id: "search-open", keys: [["Enter"]], label: "검색창에서 고른 결과 열기", needs: "any"},
{id: "search-cancel", keys: [["Esc"]], label: "검색 전환 확인 취소", needs: "any"}
```

## Wave 2B: CI와 남은 연결 검사

`.github/workflows/everyday-tools.yml`의 오프라인 계산 단계에 아래 명령을 추가합니다. 포괄 명령 `node --test tests/test_*.js`를 이미 실행하는 단계가 있다면 중복 실행은 필요하지 않습니다.

```sh
node --test tests/test_desktop_navigator_logic.js tests/test_desktop_palette_logic.js tests/test_group_profile_logic.js tests/test_window_search_logic.js tests/test_workspace_overview_logic.js
```

실제 Qt 입력 단계에 다음 명령을 추가합니다. 현재 전체 QML 자동 발견 실행을 제공하는 `.github/workflows/check.yml`도 다섯 스위트를 발견합니다.

```sh
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python -B tests/shell_components.py --require-runtime --suite desktop_navigator --suite desktop_palette --suite group_profile --suite window_search --suite workspace_overview
```

`.github/workflows/compositor.yml`의 `on.push.paths`와 `on.pull_request.paths`에 각각 `'protocols/marshmallow-group-control-v1.xml'`을 추가합니다. 서버/프로토콜은 #845의 v5 `catalog`와 #861의 v1–v4 동작을 모두 유지해야 합니다.

컴포넌트 밖의 다음 원본 경로 검사는 Wave 2B가 `tests/qml/tst_everyday_tools.qml`에 복구해야 합니다. 원본은 #861의 `test_palette_route_validation_and_destination()`이며 아래 내용 그대로입니다. Navigator의 세 신호도 같은 `openRoute()`로 들어가는지 추가로 확인하고 전체 QML 검사를 실행합니다.

```qml
function test_palette_route_validation_and_destination() {
    create(toolsComponent);
    widget.openRoute({kind:"tool",tab:"exec"});
    compare(sampleState.toolTab,"units");
    widget.openRoute({kind:"workspace",workspace:10});
    compare(sampleState.toolTab,"units");
    widget.openRoute({kind:"tool",tab:"world"});
    compare(sampleState.toolTab,"world");
    widget.openRoute({kind:"workspace",workspace:3});
    compare(sampleState.toolTab,"overview");
    compare(widget.overviewIntent.workspace,3);
    widget.openRoute({kind:"profile",name:"creative"});
    compare(sampleState.toolTab,"profiles");
    compare(widget.profileIntent.name,"creative");
    widget.openRoute({kind:"search",query:"blender"});
    compare(sampleState.toolTab,"window-search");
    compare(widget.searchIntent.query,"blender");
    widget.openRoute({kind:"search",query:"a b c d e f g h i"});
    compare(widget.searchIntent.query,"blender");
}
```

실제 Wayland 서버 연결과 설치 목록·원격 도구 파일 동기화는 이 작업에서 검증하지 않았습니다. `--group-profiles`와 v2–v5 제어 CLI가 PATH에서 동작하도록 서버 통합 후 확인해야 합니다. 상위 통합 작업에서 설치 코드가 파일을 열거한다면 위 모듈 10개를 함께 배포해야 합니다.

## 실행 결과

최종 재검증 결과는 아래에 기록합니다. offscreen·Quickshell 대역을 사용하므로 실제 Wayland 세션 결과와 구분합니다.

2026-12-09, WSL `Marshmallow`, Qt/QtTest 6.12.1, offscreen 소프트웨어 렌더링:

| 검사 | 결과 |
| --- | --- |
| 대상 Node 파일 5개 | 21 통과, 0 실패, 0 건너뜀 |
| `desktop_navigator` | 9 통과 |
| `desktop_palette` | 8 통과 |
| `group_profile` | 12 통과 |
| `window_search` | 8 통과 |
| `workspace_overview` | 9 통과 |
| QML 합계 | 스위트 5/5, 46 통과, 0 실패, 0 건너뜀, QML 경고 0 |
| 저장소 전체 Node | 947개 중 933 통과, 14 실패, 0 건너뜀, 종료 코드 1 |

QML 46건에는 데이터 행을 포함한 동작 검사 36건과 초기화·정리 10건이 포함됩니다. 가로/세로 배치(620×300, 300×620), 야간 테마, 모션 설정 변경과 움직임 줄이기, 표시된 버튼의 48×48 영역·가로 넘침을 검사했습니다. 실제 키 입력, 확인 영역 Esc 취소·검색창 초점 복원, 오래된 카탈로그 응답 재조회, 프로필 조회/제어 중 인계, 드래그 가장자리 스크롤과 취소 후 중단도 검사했습니다. 실제 한글 IME 세션·실기기·Wayland 서버 연결과 전체 기존 QML 스위트는 이 작업에서 검증하지 않았습니다.

대상 검사 재현 명령:

```powershell
wsl -d Marshmallow -- bash -lc "cd /mnt/d/_Dev/Linux-Marshmallow && node --test tests/test_desktop_*.js tests/test_group_profile*.js tests/test_window_search*.js tests/test_workspace_overview*.js"
wsl -d Marshmallow -- bash -lc "cd /mnt/d/_Dev/Linux-Marshmallow && QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software /home/dev/.venvs/marshmallow/bin/python -B tests/shell_components.py --require-runtime --suite desktop_navigator --suite desktop_palette --suite group_profile --suite window_search --suite workspace_overview"
```

전체 Node 실패는 다음 소유 범위 밖 검사에 있습니다. 이 작업에서는 아래 소스나 검사를 수정하지 않았으며, 따라서 저장소 전체가 100% 통과했다고 보고하지 않습니다. 최종 전체 Node 출력은 WSL `/tmp/w2a-shell-node-all-final.log`에 있습니다.

| 검사 파일 | 실패 수 | 관찰 |
| --- | --- | --- |
| `tests/test_app_lab_transport.js` | 8 | `app_lab_transport_fixture.js`의 deadline fixture 추출 단언 실패 |
| `tests/test_favorite_launcher_route.js` | 1 | ScreenShell 메서드/콜백 추출의 파일 초기 단언 실패 |
| `tests/test_hig_motion.js` | 1 | NotificationCard의 `onClicked: card.requestClose()` 문자열 단언 실패 |
| `tests/test_pairing_recovery.js` | 1 | `companion-shell/pairing/backend/windowpair.js` 파일 없음 |
| `tests/test_profile_launch_queue.js` | 2 | 같은 AppLabTransport deadline fixture 단언 실패 |
| `tests/test_shortcut_catalog.js` | 1 | session_profile.py의 전역 키 목록 추출 결과가 null |

이 14건의 수정과 이후 전체 Node·QML·실제 서버 검증은 담당 작업자와 상위 통합 단계에 남습니다.
