// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "WindowSearchLogic.js" as Logic
import "GroupProfileLogic.js" as Profiles

ToolPage {
    id: search
    required property var theme
    property bool active: false
    property bool entryReady: false
    property var entryIntent: null
    property int consumedIntent: 0
    property string query: ""
    property int scope: 0
    property string filter: "all"
    property var result: null
    property var acceptedSpec: null
    property int selectedIndex: -1
    readonly property var selected: result&&selectedIndex>=0&&selectedIndex<result.windows.length?result.windows[selectedIndex]:null
    readonly property bool actionBusy: !!requestAction&&bridge.running
    property string preferredId: ""
    property string message: ""
    property string actionMessage: ""
    property string pendingOperation: ""
    property int destination: 0
    property int generation: 0
    property int requestGeneration: -1
    property var requestSpec: null
    property var requestAction: null
    property int queuedPage: 0
    signal overviewRequested()
    signal navigatorRequested()
    signal paletteRequested()
    Keys.onEscapePressed: event => {
        if (!pendingOperation) { event.accepted=false; return; }
        clearPending();
        field.forceActiveFocus(Qt.TabFocusReason);
        event.accepted=true;
    }

    function openQuery(value) {
        if (typeof value!=="string") return false;
        const text=Array.from(value).slice(0,128).join("");
        if (!Logic.validSpec({query:text,scope:0,filter:"all",page:0})) return false;
        query=text; scope=0; filter="all";
        field.text=Qt.binding(()=>search.query);
        schedule(0);
        return true;
    }

    function spec(page) { return {query:query.trim(),scope:scope,filter:filter,page:page}; }
    function clearPending() { pendingOperation=""; destination=0; }
    function invalidate() {
        generation++;
        result=null;
        acceptedSpec=null;
        selectedIndex=-1;
        clearPending();
    }
    function schedule(page,preserve) {
        preferredId=preserve&&selected?selected.id:"";
        invalidate();
        queuedPage=page;
        debounce.stop();
        if (!active||!visible||field.inputMethodComposing) return;
        if (!Logic.validSpec(spec(page))) { message="검색어는 128자·8단어 이하로 입력하세요."; return; }
        message="검색 중…";
        debounce.restart();
    }
    function requestPage() {
        if (!active||!visible||field.inputMethodComposing||bridge.running) return;
        const next=spec(queuedPage);
        const args=Logic.command(next);
        if (!args) return;
        requestGeneration=generation;
        requestSpec=next;
        requestAction=null;
        if (!bridge.start(args)) message="검색 요청을 시작하지 못했어요.";
    }
    function acceptReply(reply,expected) {
        clearPending();
        if (!Logic.validReply(reply,expected)) {
            result=null; acceptedSpec=null; selectedIndex=-1;
            message=Profiles.errorLabel(reply?reply.error:"invalid-response");
            return false;
        }
        const previous=preferredId||(selected?selected.id:"");
        preferredId="";
        acceptedSpec=expected;
        result=reply;
        selectedIndex=Logic.selectedIndex(reply.windows,previous);
        message=reply.total?"창 "+reply.total+"개 · 현재 작업 공간 "+reply.active:"검색 조건에 맞는 창이 없어요.";
        return true;
    }
    function navigate(delta) {
        if (!result) return;
        clearPending();
        selectedIndex=Logic.nextIndex(result.windows,selectedIndex,delta);
    }
    function choiceIntent(operation) {
        return Logic.actionIntent(result,acceptedSpec,selectedIndex,operation,0,generation,false);
    }
    readonly property string confirmationIntent: Logic.actionIntent(result,acceptedSpec,selectedIndex,
        pendingOperation,destination,generation,true)

    // Capture the visible action at contact. A replacement, even one which
    // returns to its original values before release, retires that contact.
    component SearchIntentButton: TouchButton {
        id: guarded
        required property string actionIntent
        property var heldAction: null
        signal intentAccepted()
        onPressed: heldAction=Logic.beginAction(actionIntent)
        onActionIntentChanged: heldAction=Logic.observeAction(heldAction,actionIntent)
        onEnabledChanged: if (!enabled && heldAction) heldAction=Logic.observeAction(heldAction,"")
        onCanceled: heldAction=null
        onClicked: {
            const allowed=Logic.acceptsAction(heldAction,actionIntent);
            heldAction=null;
            if (allowed) intentAccepted();
        }
    }
    function choose(operation) {
        if (!active||!visible||bridge.running||field.inputMethodComposing||!selected) return;
        if (operation.startsWith("move-")) {
            if (operation==="move-group"&&!selected.group) return;
            if (!selected.id) return;
            clearPending();
            pendingOperation=operation;
        } else {
            if (!Logic.actionCommand(result,acceptedSpec,selectedIndex,operation,0)) return;
            clearPending();
            pendingOperation=operation;
        }
        const token=generation,index=selectedIndex;
        Qt.callLater(() => {
            if (search.generation===token&&search.selectedIndex===index&&search.pendingOperation===operation&&search.active&&search.visible) {
                if (operation.startsWith("move-")) destinationChoice.forceActiveFocus(Qt.TabFocusReason);
                else cancelButton.forceActiveFocus(Qt.TabFocusReason);
            }
        });
    }
    function confirm() {
        if (!active||!visible||bridge.running||field.inputMethodComposing||!selected) return;
        const args=Logic.actionCommand(result,acceptedSpec,selectedIndex,pendingOperation,destination);
        if (!args) return;
        const move=pendingOperation.startsWith("move-");
        const action={operation:move?pendingOperation.slice(5):pendingOperation,
            workspace:move?result.active:selected.workspace,destination:move?destination:0};
        invalidate();
        requestGeneration=generation;
        requestAction=action;
        requestSpec=null;
        message="컴포지터 응답을 확인하고 있어요.";
        if (!bridge.start(args)) { requestAction=null; message="요청을 시작하지 못했어요."; }
    }
    onQueryChanged: if (entryReady) schedule(0)
    onScopeChanged: if (entryReady) schedule(0)
    onFilterChanged: if (entryReady) schedule(0)
    function consumeIntent() {
        if (!entryIntent||!Number.isInteger(entryIntent.serial)||entryIntent.serial<=0
                ||entryIntent.serial===consumedIntent
                ||!Logic.validSpec({query:entryIntent.query,scope:0,filter:"all",page:0})) return;
        consumedIntent=entryIntent.serial;
        openQuery(entryIntent.query);
    }
    onEntryIntentChanged: if (entryReady&&active&&visible) { consumeIntent(); schedule(0); }
    onActiveChanged: {
        if (!entryReady) return;
        if (active&&visible) { consumeIntent(); schedule(0); }
        else { debounce.stop(); invalidate(); actionMessage=""; }
    }
    onVisibleChanged: {
        if (!entryReady) return;
        if (!visible) { debounce.stop(); invalidate(); actionMessage=""; }
        else if (active) { consumeIntent(); schedule(0); }
    }
    Component.onCompleted: { entryReady=true; if (active&&visible) { consumeIntent(); schedule(0); } }
    Timer { id: debounce; interval: 250; onTriggered: search.requestPage() }
    BridgeProcess {
        id: bridge
        objectName: "windowSearchBridge"
        timeoutMs: 5000
        onFinished: reply => {
            if (!search.active||!search.visible) return;
            if (search.requestGeneration!==search.generation) {
                // The latest edit wins even if its debounce expired while the
                // old subprocess was still running. Never expose old rows.
                if (!field.inputMethodComposing&&Logic.validSpec(search.spec(search.queuedPage))) debounce.restart();
                return;
            }
            if (search.requestAction) {
                const action=search.requestAction;
                search.requestAction=null;
                if (!Logic.matchesAction(reply,action)) {
                    search.actionMessage=Profiles.errorLabel(reply.error);
                    search.message="현재 상태를 다시 확인하세요.";
                    return;
                }
                search.actionMessage=action.destination?"작업 공간 "+action.destination+"으로 이동했어요.":"창 전환을 요청했어요.";
                search.schedule(0);
                return;
            }
            search.acceptReply(reply,search.requestSpec);
        }
    }
    ToolLabel { theme: search.theme; heading: true; text: "전체 작업 공간 창 검색" }
    ToolLabel { theme: search.theme; text: "창 제목, 앱 ID, 한글 초성, 영문 약어로 검색하세요. 여러 단어는 모두 일치해야 하며 같은 스냅 그룹의 앱도 검색합니다." }
    ToolField {
        id: field
        objectName: "windowSearchField"
        theme: search.theme
        label: "창 검색어"
        placeholderText: "예: 블렌더, ㅂㄹㄷ, krita"
        maximumLength: 128
        readOnly: search.actionBusy
        text: search.query
        onTextEdited: search.query=text
        onInputMethodComposingChanged: {
            if (!search.entryReady) return;
            if (inputMethodComposing) { debounce.stop(); search.invalidate(); }
            else if (search.active) search.schedule(0);
        }
        Keys.onPressed: event => {
            if (inputMethodComposing||(event.modifiers&~Qt.KeypadModifier)!==Qt.NoModifier) return;
            if (event.key===Qt.Key_Down||event.key===Qt.Key_Up) {
                event.accepted=true;
                search.navigate(event.key===Qt.Key_Down?1:-1);
            } else if ((event.key===Qt.Key_Return||event.key===Qt.Key_Enter)&&search.selected) {
                event.accepted=true;
                if (!event.isAutoRepeat) search.choose("window");
            } else if (event.key===Qt.Key_Escape&&search.pendingOperation) {
                event.accepted=true; search.clearPending();
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        ToolChoice {
            id: scopeChoice
            theme: search.theme
            label: "검색할 작업 공간"
            enabled: !search.actionBusy
            model: [{id:0,label:"모든 작업 공간"}].concat(Array.from({length:9},(_,i)=>({id:i+1,label:"작업 공간 "+(i+1)})))
            currentIndex: search.scope
            onActivated: index => { search.scope=index; currentIndex=Qt.binding(()=>search.scope); }
        }
        TouchButton { theme: search.theme; text: "지우기"; enabled: search.query!==""&&!search.actionBusy; onClicked: { search.query=""; field.clear(); field.text=Qt.binding(()=>search.query); field.forceActiveFocus(); } }
    }
    ToolChoice {
        id: filterChoice
        theme: search.theme
        label: "창 상태 필터"
        enabled: !search.actionBusy
        model: [{id:"all",label:"모든 창"},{id:"visible",label:"최소화 제외"},{id:"minimized",label:"최소화된 창"},
            {id:"grouped",label:"스냅 그룹 소속"},{id:"ungrouped",label:"개별 창"}]
        currentIndex: Math.max(0,filterChoice.model.findIndex(row=>row.id===search.filter))
        onActivated: index => { search.filter=filterChoice.model[index].id; currentIndex=Qt.binding(()=>Math.max(0,filterChoice.model.findIndex(row=>row.id===search.filter))); }
    }
    RowLayout {
        Layout.fillWidth: true
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "새로고침"; enabled: !bridge.running; onClicked: search.schedule(search.result?search.result.page:0,true) }
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "Overview"; onClicked: search.overviewRequested() }
    }
    RowLayout {
        Layout.fillWidth: true
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "통합 탐색"; onClicked: search.navigatorRequested() }
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "통합 검색"; onClicked: search.paletteRequested() }
    }
    ToolLabel { theme: search.theme; text: search.message; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: search.theme; visible: search.actionMessage!==""; text: search.actionMessage; Accessible.role: Accessible.AlertMessage }
    ToolLabel {
        objectName: "windowSearchSelection"
        theme: search.theme
        heading: true
        visible: !!search.selected
        text: search.selected?"선택: "+Logic.safeLabel(search.selected.title||search.selected.app||"제목 없는 창"):""
    }
    ToolLabel {
        theme: search.theme
        visible: !!search.selected
        text: search.selected?Logic.safeLabel(search.selected.app)+" · 작업 공간 "+search.selected.workspace
            +(search.selected.group?" · 그룹 "+search.selected.groupSize+"개":""):""
    }
    SearchIntentButton {
        theme: search.theme
        actionIntent: search.choiceIntent("workspace")
        Layout.fillWidth: true
        text: "이 작업 공간으로 전환"
        visible: !!search.selected&&search.selected.workspace!==search.result.active
        enabled: !bridge.running
        onIntentAccepted: search.choose("workspace")
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !!search.selected
        SearchIntentButton { theme: search.theme; Layout.fillWidth: true; actionIntent: search.choiceIntent("window"); text: search.selected&&search.selected.hidden?"창 복원":"창 전환"; enabled: !!search.selected&&!!search.selected.id&&!bridge.running; onIntentAccepted: search.choose("window") }
        SearchIntentButton { theme: search.theme; Layout.fillWidth: true; actionIntent: search.choiceIntent("group"); text: "그룹 전환"; visible: !!search.selected&&!!search.selected.group; enabled: !!search.selected&&!!search.selected.id&&search.selected.groupVisible&&!bridge.running; onIntentAccepted: search.choose("group") }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !!search.selected
        SearchIntentButton { theme: search.theme; Layout.fillWidth: true; actionIntent: search.choiceIntent("move-window"); text: "창 이동"; enabled: !!search.selected&&!!search.selected.id&&!bridge.running; onIntentAccepted: search.choose("move-window") }
        SearchIntentButton { theme: search.theme; Layout.fillWidth: true; actionIntent: search.choiceIntent("move-group"); text: "그룹 이동"; visible: !!search.selected&&!!search.selected.group; enabled: !!search.selected&&!!search.selected.id&&!bridge.running; onIntentAccepted: search.choose("move-group") }
    }
    ToolLabel {
        theme: search.theme
        visible: search.pendingOperation!==""
        text: {
            if (!search.selected||!search.pendingOperation) return "";
            const name=Logic.safeLabel(search.selected.title||search.selected.app||"제목 없는 창");
            if (search.pendingOperation.startsWith("move-"))
                return name+(search.pendingOperation==="move-group"?"의 전체 그룹":" 창")+
                    (search.destination?" → 작업 공간 "+search.destination:" · 목적지 선택")+
                    (search.pendingOperation==="move-window"&&search.selected.group?" · 기존 그룹에서 분리":"");
            if (search.pendingOperation==="workspace") return "작업 공간 "+search.selected.workspace+"으로 전환할까요?";
            return name+(search.pendingOperation==="group"?"의 그룹을 전환할까요? 최소화 창은 유지됩니다.":" 창으로 전환할까요?");
        }
    }
    ToolChoice {
        id: destinationChoice
        objectName: "windowSearchDestination"
        theme: search.theme
        label: "이동할 작업 공간"
        visible: search.pendingOperation.startsWith("move-")
        model: [{id:0,label:"작업 공간 선택"}].concat(Array.from({length:9},(_,i)=>i+1)
            .filter(n=>!search.selected||n!==search.selected.workspace).map(n=>({id:n,label:"작업 공간 "+n})))
        currentIndex: Math.max(0,destinationChoice.model.findIndex(row=>row.id===search.destination))
        onActivated: index => { search.destination=destinationChoice.model[index].id; currentIndex=Qt.binding(()=>Math.max(0,destinationChoice.model.findIndex(row=>row.id===search.destination))); }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: search.pendingOperation!==""
        SearchIntentButton { objectName: "windowSearchConfirm"; theme: search.theme; Layout.fillWidth: true; text: "확인"; actionIntent: search.confirmationIntent; enabled: actionIntent!==""&&!bridge.running; onIntentAccepted: search.confirm() }
        TouchButton { id: cancelButton; theme: search.theme; Layout.fillWidth: true; text: "취소"; onClicked: search.clearPending() }
    }
    Repeater {
        model: search.result?search.result.windows:[]
        TouchButton {
            id: resultButton
            required property var modelData
            required property int index
            objectName: "windowSearchResult_"+index
            theme: search.theme
            Layout.fillWidth: true
            accent: search.selectedIndex===index
            text: (search.selectedIndex===index?"● ":"")+Logic.safeLabel(modelData.title||modelData.app||"제목 없는 창")
                +" · "+modelData.workspace+(modelData.hidden?" · 최소화":"")+(modelData.group?" · 그룹 "+modelData.groupSize+"개":"")
            label: Logic.safeLabel(modelData.title||"제목 없는 창")+" · "+Logic.safeLabel(modelData.app)
                +" · 작업 공간 "+modelData.workspace+(modelData.hidden?" · 최소화":"")+(modelData.group?" · 그룹 "+modelData.groupSize+"개":"")
            onClicked: { search.clearPending(); search.selectedIndex=index; }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !!search.result&&search.result.total>8
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "이전"; enabled: !!search.result&&search.result.page>0&&!bridge.running; onClicked: search.schedule(search.result.page-1) }
        ToolLabel { theme: search.theme; text: search.result?(search.result.page+1)+" / "+Math.max(1,Math.ceil(search.result.total/8)):"" }
        TouchButton { theme: search.theme; Layout.fillWidth: true; text: "다음"; enabled: !!search.result&&(search.result.page+1)*8<search.result.total&&!bridge.running; onClicked: search.schedule(search.result.page+1) }
    }
}
