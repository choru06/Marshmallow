// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "DesktopNavigatorLogic.js" as Logic
import "GroupProfileLogic.js" as Profiles
import "SettingIntent.js" as Intent

ToolPage {
    id: nav
    required property var theme
    property bool active: false
    property string query: ""
    property string kind: "all"
    property int page: 0
    property int generation: 0
    property int sentGeneration: -1
    property var sentSpec: null
    property var result: null
    property var acceptedSpec: null
    property var profileRows: []
    property int profileGeneration: 0
    property int profileSentGeneration: -1
    property string actionMessage: ""
    property string profileMessage: ""
    property string message: ""
    property var pending: null
    property var sentAction: null
    property int selectedIndex: -1
    readonly property var localRows: Logic.localRows(spec(),profileRows)
    readonly property var rows: (result?result.entries:[]).concat(localRows)
    readonly property var selected: selectedIndex>=0&&selectedIndex<rows.length?rows[selectedIndex]:null
    readonly property bool actionBusy: !!sentAction&&bridge.running
    signal profileRequested(string name)
    signal windowSearchRequested(string query)
    signal toolRequested(string name)
    Keys.onEscapePressed: event => {
        if (!pending) { event.accepted=false; return; }
        pending=null;
        field.forceActiveFocus(Qt.TabFocusReason);
        event.accepted=true;
    }

    function spec() { return {query:query.trim(),kind:kind,page:page}; }
    function invalidate() {
        generation++; result=null; acceptedSpec=null; pending=null; selectedIndex=-1;
    }
    function schedule(nextPage) {
        page=nextPage; invalidate(); debounce.stop();
        if (!active||!visible||field.inputMethodComposing) return;
        if (!Logic.validSpec(spec())) { message="검색어는 128자·8단어 이하로 입력하세요."; return; }
        if (!Logic.liveKind(kind)) {
            message="저장 프로필과 셸 도구 검색";
            selectedIndex=rows.length?0:-1;
            return;
        }
        message="현재 세션 검색 중…"; debounce.restart();
    }
    function loadProfiles() {
        if (!active||!visible) return;
        profileGeneration++;
        profileRows=[]; pending=null; selectedIndex=-1; profileMessage="저장 프로필 확인 중…";
        if (profileReader.running) return;
        profileSentGeneration=profileGeneration;
        if (!profileReader.start(["marshmallow-compositor","--group-profiles"])) profileMessage="프로필 조회를 시작하지 못했어요.";
    }
    function requestPage() {
        if (!active||!visible||field.inputMethodComposing||bridge.running) return;
        const args=Logic.command(spec());
        if (!args) return;
        sentSpec=spec(); sentGeneration=generation; sentAction=null;
        if (!bridge.start(args)) message="검색 요청을 시작하지 못했어요.";
    }
    function acceptReply(reply,expected) {
        pending=null;
        if (!Logic.validReply(reply,expected)) {
            result=null; acceptedSpec=null;
            message=Profiles.errorLabel(reply?reply.error:"invalid-response");
            selectedIndex=rows.length?0:-1;
            return false;
        }
        const previous=selected;
        result=reply; acceptedSpec=expected;
        selectedIndex=Logic.restoreIndex(rows,previous);
        message="실시간 항목 "+reply.total+"개 · 현재 작업 공간 "+reply.active;
        return true;
    }
    function selectionIntent(row, command) {
        return Intent.navigationIntent(generation,row,command,active && visible && !bridge.running && !field.inputMethodComposing);
    }
    function openIntent(row) {
        if (!row) return "";
        const command = row.kind==="profile" || row.kind==="tool" ? [row.kind,row.key] : Logic.action(result,acceptedSpec,row);
        return selectionIntent(row,command);
    }
    function choose() {
        if (!active||!visible||bridge.running||field.inputMethodComposing||!selected) return;
        const row=selected;
        if (row.kind==="profile") { profileRequested(row.key); return; }
        if (row.kind==="tool") { toolRequested(row.key); return; }
        const args=Logic.action(result,acceptedSpec,row);
        if (!args) return;
        pending={row:row,args:args,generation:generation};
        Qt.callLater(()=>{ if (nav.pending&&nav.active&&nav.visible) cancelButton.forceActiveFocus(Qt.TabFocusReason); });
    }
    function confirm() {
        if (!active||!visible||bridge.running||field.inputMethodComposing||!pending||pending.generation!==generation) return;
        const row=pending.row;
        const args=Logic.action(result,acceptedSpec,row);
        pending=null;
        if (!args) return;
        invalidate();
        sentAction={operation:row.kind==="app"?"window":row.kind,workspace:row.workspace};
        sentGeneration=generation;
        if (!bridge.start(args)) { sentAction=null; message="전환 요청을 시작하지 못했어요."; }
    }
    onQueryChanged: schedule(0)
    onKindChanged: schedule(0)
    onActiveChanged: {
        if (active&&visible) { schedule(0); loadProfiles(); }
        else { debounce.stop(); invalidate(); profileGeneration++; profileRows=[]; actionMessage=""; }
    }
    onVisibleChanged: {
        if (!visible) { debounce.stop(); invalidate(); profileGeneration++; profileRows=[]; actionMessage=""; }
        else if (active) { schedule(0); loadProfiles(); }
    }
    Component.onCompleted: if (active&&visible) { schedule(0); loadProfiles(); }
    Timer { id: debounce; interval: 250; onTriggered: nav.requestPage() }
    BridgeProcess {
        id: profileReader
        timeoutMs: 5000
        onFinished: reply => {
            if (!nav.active||!nav.visible) return;
            if (nav.profileSentGeneration!==nav.profileGeneration) { nav.loadProfiles(); return; }
            const previous=nav.selected;
            nav.pending=null;
            nav.profileRows=Profiles.validReply(reply)?reply.profiles:[];
            nav.profileMessage=Profiles.validReply(reply)?(reply.enabled?"저장 프로필 조회 완료":"프로필 저장 기능 꺼짐"):"저장 프로필을 읽지 못했어요.";
            nav.selectedIndex=Logic.restoreIndex(nav.rows,previous);
        }
    }
    BridgeProcess {
        id: bridge
        objectName: "navigatorBridge"
        timeoutMs: 5000
        onFinished: reply => {
            if (!nav.active||!nav.visible) { nav.sentAction=null; return; }
            if (nav.sentGeneration!==nav.generation) {
                nav.sentAction=null;
                if (!field.inputMethodComposing&&Logic.command(nav.spec())) debounce.restart();
                return;
            }
            if (nav.sentAction) {
                const action=nav.sentAction;
                nav.sentAction=null;
                if (!reply||reply.ok!==true||reply.operation!==action.operation||reply.workspace!==action.workspace) {
                    nav.message=Profiles.errorLabel(reply?reply.error:"invalid-response"); return;
                }
                nav.actionMessage="작업 공간 "+action.workspace+" 전환 요청 완료";
                nav.schedule(nav.page);
                return;
            }
            nav.acceptReply(reply,nav.sentSpec);
        }
    }
    ToolLabel { theme: nav.theme; heading: true; text: "데스크톱 통합 탐색" }
    ToolLabel { theme: nav.theme; text: "실행 중인 앱, 스냅 그룹, 작업 공간, 저장 프로필과 셸 도구를 찾으세요. 실행 중 앱은 대표 창을 표시합니다." }
    ToolField {
        id: field
        objectName: "navigatorField"
        theme: nav.theme; label: "통합 탐색 검색어"
        placeholderText: "Blender, 작업 공간 3, creative…"
        maximumLength: 128; readOnly: nav.actionBusy; text: nav.query
        onTextEdited: nav.query=text
        onInputMethodComposingChanged: {
            if (inputMethodComposing) { debounce.stop(); nav.invalidate(); }
            else if (nav.active) nav.schedule(0);
        }
        Keys.onPressed: event => {
            if (inputMethodComposing||(event.modifiers&~Qt.KeypadModifier)!==Qt.NoModifier) return;
            if (event.key===Qt.Key_Down||event.key===Qt.Key_Up) {
                event.accepted=true; nav.pending=null;
                nav.selectedIndex=Logic.nextIndex(nav.rows,nav.selectedIndex,event.key===Qt.Key_Down?1:-1);
            } else if ((event.key===Qt.Key_Return||event.key===Qt.Key_Enter)&&nav.selected) {
                event.accepted=true; if (!event.isAutoRepeat) nav.choose();
            } else if (event.key===Qt.Key_Escape&&nav.pending) { event.accepted=true; nav.pending=null; }
        }
    }
    ToolChoice {
        id: category
        theme: nav.theme; label: "탐색 범위"; enabled: !nav.actionBusy
        model: [{id:"all",label:"전체"},{id:"apps",label:"실행 중 앱"},{id:"groups",label:"스냅 그룹"},
            {id:"workspaces",label:"작업 공간"},{id:"profiles",label:"저장 프로필"},{id:"tools",label:"셸 도구"}]
        currentIndex: Math.max(0,category.model.findIndex(r=>r.id===nav.kind))
        onActivated: index => { nav.kind=category.model[index].id; currentIndex=Qt.binding(()=>Math.max(0,category.model.findIndex(r=>r.id===nav.kind))); }
    }
    RowLayout {
        Layout.fillWidth: true
        TouchButton { theme: nav.theme; Layout.fillWidth: true; text: "새로고침"; enabled: !bridge.running&&!profileReader.running; onClicked: { nav.schedule(nav.page); nav.loadProfiles(); } }
        TouchButton { theme: nav.theme; Layout.fillWidth: true; text: "창 상세 검색"; enabled: !nav.actionBusy; onClicked: nav.windowSearchRequested(nav.query) }
    }
    ToolLabel { theme: nav.theme; text: nav.message; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: nav.theme; text: nav.actionMessage; visible: text!==""; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: nav.theme; visible: nav.kind==="all"||nav.kind==="profiles"; text: nav.profileMessage }
    ToolLabel {
        theme: nav.theme; heading: true; visible: !!nav.selected
        text: nav.selected?Logic.typeLabel(nav.selected.kind)+" · "+Logic.safeLabel(nav.selected.title):""
    }
    ToolLabel {
        theme: nav.theme; visible: !!nav.selected
        text: nav.selected?Logic.safeLabel(nav.selected.detail)+(nav.selected.workspace?" · 공간 "+nav.selected.workspace+" · "+nav.selected.count+"개":"")+(nav.selected.hidden?" · 최소화 "+nav.selected.hidden+"개":""):""
    }
    NavigationIntentButton {
        objectName: "navigatorOpenSelection"
        actionIntent: nav.openIntent(nav.selected)
        theme: nav.theme; Layout.fillWidth: true
        visible: !!nav.selected
        enabled: !!nav.selected&&!bridge.running&&(nav.selected.kind==="profile"||nav.selected.kind==="tool"||!!Logic.action(nav.result,nav.acceptedSpec,nav.selected))
        text: nav.selected?(nav.selected.kind==="profile"?"프로필 관리자에서 열기":nav.selected.kind==="tool"?"도구 열기":nav.selected.kind==="app"?"대표 창 전환":nav.selected.kind==="group"?"그룹 전환":"작업 공간 전환"):"열기"
        onIntentAccepted: nav.choose()
    }
    NavigationIntentButton {
        actionIntent: nav.selectionIntent(nav.selected,nav.selected && ["search",nav.selected.key])
        theme: nav.theme; Layout.fillWidth: true
        visible: !!nav.selected&&nav.selected.kind==="app"
        enabled: !!nav.selected&&!bridge.running&&Logic.validSpec({query:nav.selected.key,kind:"all",page:0})
        text: "이 앱 관련 창 검색"
        onIntentAccepted: nav.windowSearchRequested(nav.selected.key)
    }
    ToolLabel {
        theme: nav.theme; visible: !!nav.pending
        text: nav.pending?Logic.safeLabel(nav.pending.row.title)+" · 작업 공간 "+nav.pending.row.workspace+" 전환을 확인하세요.":""
    }
    RowLayout {
        Layout.fillWidth: true; visible: !!nav.pending
        NavigationIntentButton { objectName: "navigatorConfirm"; theme: nav.theme; Layout.fillWidth: true; text: "확인"; enabled: !!nav.pending&&!bridge.running; actionIntent: nav.pending ? nav.selectionIntent(nav.pending.row,nav.pending.args) : ""; onIntentAccepted: nav.confirm() }
        TouchButton { id: cancelButton; theme: nav.theme; Layout.fillWidth: true; text: "취소"; onClicked: nav.pending=null }
    }
    Repeater {
        model: nav.rows
        TouchButton {
            required property var modelData
            required property int index
            theme: nav.theme; Layout.fillWidth: true
            accent: nav.selectedIndex===index
            text: Logic.typeLabel(modelData.kind)+" · "+Logic.safeLabel(modelData.title)+(modelData.workspace?" · "+modelData.workspace:"")
            label: text+(modelData.count?" · "+modelData.count+"개":"")
            onClicked: { nav.pending=null; nav.selectedIndex=index; }
        }
    }
    RowLayout {
        Layout.fillWidth: true; visible: !!nav.result&&nav.result.total>8
        TouchButton { theme: nav.theme; Layout.fillWidth: true; text: "이전"; enabled: !!nav.result&&nav.result.page>0&&!bridge.running; onClicked: nav.schedule(nav.result.page-1) }
        ToolLabel { theme: nav.theme; text: nav.result?(nav.result.page+1)+" / "+Math.max(1,Math.ceil(nav.result.total/8)):"" }
        TouchButton { theme: nav.theme; Layout.fillWidth: true; text: "다음"; enabled: !!nav.result&&(nav.result.page+1)*8<nav.result.total&&!bridge.running; onClicked: nav.schedule(nav.result.page+1) }
    }
}
