// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "DesktopPaletteLogic.js" as Palette
import "WindowSearchLogic.js" as Windows
import "GroupProfileLogic.js" as Profiles
import "SettingIntent.js" as Intent

ToolPage {
    id: palette
    required property var theme
    property bool active: false
    property bool initialized: false
    property string query: ""
    property string category: "all"
    property var profileRows: []
    property var windowReply: null
    property var windowSpec: null
    property string selectedKey: ""
    property bool explicitSelection: false
    property string pendingKey: ""
    property string pendingOperation: ""
    property string windowMessage: ""
    property string profileMessage: ""
    property string actionMessage: ""
    property int generation: 0
    property int requestGeneration: -1
    property int profileGeneration: 0
    property int requestProfileGeneration: -1
    property var requestSpec: null
    property var requestAction: null
    readonly property bool actionBusy: !!requestAction&&windowBridge.running
    readonly property var rows: field&&field.inputMethodComposing?[]:Palette.combinedRows(query,category,profileRows,windowReply)
    readonly property var selected: rows?rows.find(r=>r.key===selectedKey)||null:null
    signal routeRequested(var route)
    Keys.onEscapePressed: event => {
        if (!pendingOperation) { event.accepted=false; return; }
        cancelPending();
        field.forceActiveFocus(Qt.TabFocusReason);
        event.accepted=true;
    }

    function cancelPending() { pendingKey=""; pendingOperation=""; }
    function resetWindows() {
        generation++;
        windowReply=null; windowSpec=null;
        cancelPending();
    }
    function wantsWindows() { return category==="all"||category==="window"; }
    function wantsProfiles() { return category==="all"||category==="profile"; }
    function schedule() {
        explicitSelection=false;
        resetWindows();
        debounce.stop();
        if (!active||!visible||field.inputMethodComposing) return;
        if (!Palette.validQuery(query)) { windowMessage="검색어는 128자·8단어 이하로 입력하세요."; return; }
        windowMessage=wantsWindows()?"창 검색 중…":"";
        if (wantsWindows()) debounce.restart();
    }
    function loadProfiles() {
        if (!active||!visible||profileBridge.running) return;
        requestProfileGeneration=profileGeneration;
        profileMessage="저장 프로필 확인 중…";
        if (!profileBridge.start(["marshmallow-compositor","--group-profiles"])) profileMessage="프로필 조회를 시작하지 못했어요.";
    }
    function requestWindows() {
        if (!active||!visible||!wantsWindows()||field.inputMethodComposing||windowBridge.running) return;
        const spec={query:query.trim(),scope:0,filter:"all",page:0};
        const args=Windows.command(spec);
        if (!args) return;
        requestSpec=spec;
        requestGeneration=generation;
        requestAction=null;
        if (!windowBridge.start(args)) windowMessage="창 조회를 시작하지 못했어요.";
    }
    function acceptProfiles(reply) {
        if (!Profiles.validReply(reply)) {
            profileRows=[];
            profileMessage="프로필 조회 불가 · 셸 도구 검색은 계속 사용할 수 있어요.";
            return false;
        }
        profileRows=reply.profiles;
        profileMessage=reply.enabled?"기본 설정의 저장 프로필 "+reply.profiles.length+"개":"작업 그룹 저장 기능이 꺼져 있어요.";
        return true;
    }
    function acceptWindows(reply,spec) {
        cancelPending();
        if (!Windows.validReply(reply,spec)) {
            windowReply=null; windowSpec=null;
            windowMessage="창 조회 불가 · "+Profiles.errorLabel(reply?reply.error:"invalid-response");
            return false;
        }
        windowSpec=spec; windowReply=reply;
        windowMessage="실행 중인 창 "+reply.total+"개"+(reply.total>8?" · 상위 8개 표시":"");
        return true;
    }
    function select(key) {
        explicitSelection=true;
        cancelPending();
        selectedKey=Palette.selection(rows,key);
    }
    function move(delta) {
        select(Palette.moveSelection(rows,selectedKey,delta));
    }
    function selectionIntent(row,operation) {
        if (!row) return "";
        const command = row.kind==="window" ? Windows.actionCommand(windowReply,windowSpec,row.index,operation,0) : Palette.route(row,query);
        return Intent.navigationIntent(generation,row,command,active && visible && !actionBusy && !field.inputMethodComposing);
    }
    function openSelected() {
        if (!active||!visible||actionBusy||field.inputMethodComposing||!selected) return;
        if (selected.kind==="window") { chooseWindow("window"); return; }
        const route=Palette.route(selected,query);
        if (route) { cancelPending(); routeRequested(route); }
    }
    function chooseWindow(operation) {
        if (!active||!visible||windowBridge.running||field.inputMethodComposing||!selected||selected.kind!=="window") return;
        if (!Windows.actionCommand(windowReply,windowSpec,selected.index,operation,0)) return;
        explicitSelection=true;
        pendingKey=selected.key; pendingOperation=operation;
        const key=pendingKey,token=generation;
        Qt.callLater(()=> {
            if (palette.active&&palette.visible&&palette.generation===token&&palette.pendingKey===key)
                cancelButton.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function confirm() {
        if (!active||!visible||windowBridge.running||field.inputMethodComposing||!selected||selected.key!==pendingKey||selected.kind!=="window") return;
        const op=pendingOperation;
        const args=Windows.actionCommand(windowReply,windowSpec,selected.index,op,0);
        if (!args) return;
        const action={operation:op,workspace:windowReply.windows[selected.index].workspace,destination:0};
        resetWindows();
        requestAction=action; requestSpec=null; requestGeneration=generation;
        if (!windowBridge.start(args)) { requestAction=null; actionMessage="요청을 시작하지 못했어요."; }
    }
    function activate() {
        if (!active||!visible) return;
        profileGeneration++;
        profileRows=[];
        loadProfiles();
        schedule();
    }
    function deactivate() {
        debounce.stop(); resetWindows(); profileGeneration++;
        profileRows=[]; actionMessage=""; profileMessage=""; selectedKey="";
    }
    onRowsChanged: {
        if (!rows) return;
        const next=Palette.selection(rows,explicitSelection?selectedKey:"");
        if (next!==selectedKey) { cancelPending(); selectedKey=next; }
    }
    onQueryChanged: if (initialized) schedule()
    onCategoryChanged: if (initialized) schedule()
    onActiveChanged: { if (initialized) { if (active) activate(); else deactivate(); } }
    onVisibleChanged: { if (initialized) { if (visible&&active) activate(); else if (!visible) deactivate(); } }
    Component.onCompleted: { initialized=true; if (active&&visible) activate(); }
    Timer { id: debounce; interval: 250; onTriggered: palette.requestWindows() }
    BridgeProcess {
        id: profileBridge
        timeoutMs: 5000
        onFinished: reply => {
            if (!palette.active||!palette.visible) return;
            if (palette.requestProfileGeneration!==palette.profileGeneration) { palette.loadProfiles(); return; }
            palette.acceptProfiles(reply);
        }
    }
    BridgeProcess {
        id: windowBridge
        objectName: "desktopPaletteWindowBridge"
        timeoutMs: 5000
        onFinished: reply => {
            if (!palette.active||!palette.visible) return;
            if (palette.requestGeneration!==palette.generation) {
                if (palette.wantsWindows()&&!field.inputMethodComposing&&Palette.validQuery(palette.query)) debounce.restart();
                return;
            }
            if (palette.requestAction) {
                const action=palette.requestAction;
                palette.requestAction=null;
                palette.actionMessage=Windows.matchesAction(reply,action)?"전환을 요청했어요.":Profiles.errorLabel(reply?reply.error:"invalid-response");
                palette.schedule();
                return;
            }
            palette.acceptWindows(reply,palette.requestSpec);
        }
    }

    ToolLabel { theme: palette.theme; heading: true; text: "통합 검색 · 명령 팔레트" }
    ToolLabel { theme: palette.theme; text: "창, 작업 환경, 작업 공간, 셸 도구를 한 곳에서 찾으세요. 도구를 열거나 선택한 창의 전환을 확인할 수 있어요." }
    ToolField {
        id: field
        objectName: "desktopPaletteField"
        theme: palette.theme
        label: "통합 검색어"
        placeholderText: "예: 블렌더, ㅈㅇㅎㄱ, workspace 3, 색상"
        maximumLength: 128
        readOnly: palette.actionBusy
        text: palette.query
        onTextEdited: palette.query=text
        onInputMethodComposingChanged: {
            if (!palette.initialized) return;
            if (inputMethodComposing) { debounce.stop(); palette.resetWindows(); }
            else if (palette.active) palette.schedule();
        }
        Keys.onPressed: event => {
            if (inputMethodComposing||(event.modifiers&~Qt.KeypadModifier)!==Qt.NoModifier) return;
            if (event.key===Qt.Key_Down||event.key===Qt.Key_Up) {
                event.accepted=true;
                palette.move(event.key===Qt.Key_Down?1:-1);
            } else if (event.key===Qt.Key_Return||event.key===Qt.Key_Enter) {
                event.accepted=true;
                if (!event.isAutoRepeat) palette.openSelected();
            } else if (event.key===Qt.Key_Escape&&palette.pendingOperation) {
                event.accepted=true; palette.cancelPending();
            }
        }
    }
    ToolChoice {
        id: categoryChoice
        theme: palette.theme
        label: "검색 종류"
        enabled: !palette.actionBusy
        model: [{id:"all",label:"모든 종류"},{id:"window",label:"실행 중인 창"},{id:"profile",label:"작업 환경 프로필"},
            {id:"workspace",label:"작업 공간"},{id:"tool",label:"셸 명령 및 도구"}]
        currentIndex: Math.max(0,categoryChoice.model.findIndex(r=>r.id===palette.category))
        onActivated: index => {
            palette.category=categoryChoice.model[index].id;
            currentIndex=Qt.binding(()=>Math.max(0,categoryChoice.model.findIndex(r=>r.id===palette.category)));
        }
    }
    RowLayout {
        Layout.fillWidth: true
        TouchButton {
            theme: palette.theme; Layout.fillWidth: true; text: "새로고침"
            enabled: !windowBridge.running&&!profileBridge.running
            onClicked: palette.activate()
        }
        TouchButton {
            theme: palette.theme; Layout.fillWidth: true; text: "지우기"
            enabled: !palette.actionBusy&&palette.query!==""
            onClicked: { palette.query=""; field.clear(); field.text=Qt.binding(()=>palette.query); field.forceActiveFocus(); }
        }
        TouchButton {
            theme: palette.theme; Layout.fillWidth: true; text: "고급 창 검색"
            enabled: Palette.validQuery(palette.query)&&!palette.actionBusy
            onClicked: palette.routeRequested({kind:"search",query:palette.query.trim()})
        }
    }
    ToolLabel { theme: palette.theme; visible: palette.wantsWindows()&&text!==""; text: palette.windowMessage; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: palette.theme; visible: palette.wantsProfiles()&&text!==""; text: palette.profileMessage; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: palette.theme; visible: text!==""; text: palette.actionMessage; Accessible.role: Accessible.AlertMessage }
    ToolLabel {
        objectName: "desktopPaletteSelection"
        theme: palette.theme; heading: true
        text: palette.selected?"선택: "+palette.selected.title:"검색 결과 "+palette.rows.length+"개"
    }
    ToolLabel { theme: palette.theme; visible: !!palette.selected; text: palette.selected?palette.selected.detail:"" }
    RowLayout {
        visible: !!palette.selected
        Layout.fillWidth: true
        NavigationIntentButton {
            objectName: "desktopPaletteOpenSelection"
            actionIntent: palette.selectionIntent(palette.selected,"window")
            theme: palette.theme; Layout.fillWidth: true
            text: palette.selected&&palette.selected.kind==="window"?"창 전환":"열기"
            enabled: !!palette.selected&&!palette.actionBusy&&(palette.selected.kind!=="window"||!!Windows.actionCommand(palette.windowReply,palette.windowSpec,palette.selected.index,"window",0))
            onIntentAccepted: palette.openSelected()
        }
        NavigationIntentButton {
            actionIntent: palette.selectionIntent(palette.selected,"group")
            theme: palette.theme; Layout.fillWidth: true
            text: "그룹 전환"
            visible: !!palette.selected&&palette.selected.kind==="window"
            enabled: !!palette.selected&&palette.selected.kind==="window"&&!windowBridge.running&&!!Windows.actionCommand(palette.windowReply,palette.windowSpec,palette.selected.index,"group",0)
            onIntentAccepted: palette.chooseWindow("group")
        }
    }
    ToolLabel {
        theme: palette.theme; visible: palette.pendingOperation!==""
        text: palette.pendingOperation&&palette.selected?palette.selected.title+(palette.pendingOperation==="group"?"의 가시 그룹 창을 전환할까요?":" 창으로 전환할까요?"):""
    }
    RowLayout {
        visible: palette.pendingOperation!==""
        Layout.fillWidth: true
        NavigationIntentButton { objectName: "desktopPaletteConfirm"; theme: palette.theme; Layout.fillWidth: true; text: "확인"; enabled: !!palette.selected&&palette.selected.key===palette.pendingKey&&!windowBridge.running; actionIntent: palette.pendingOperation && palette.selected && palette.selected.key===palette.pendingKey ? palette.selectionIntent(palette.selected,palette.pendingOperation) : ""; onIntentAccepted: palette.confirm() }
        TouchButton { id: cancelButton; theme: palette.theme; Layout.fillWidth: true; text: "취소"; onClicked: palette.cancelPending() }
    }
    Repeater {
        model: palette.rows
        TouchButton {
            required property var modelData
            required property int index
            objectName: "desktopPaletteResult_"+index
            theme: palette.theme; Layout.fillWidth: true
            accent: palette.selectedKey===modelData.key
            text: (accent?"● ":"")+modelData.title+" · "+modelData.detail
            label: modelData.title+" · "+modelData.detail
            enabled: !palette.actionBusy
            onClicked: palette.select(modelData.key)
        }
    }
}
