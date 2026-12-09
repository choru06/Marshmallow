// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "WorkspaceOverviewLogic.js" as Logic
import "GroupProfileLogic.js" as Profiles

ToolPage {
    id: overview
    required property var theme
    property bool active: false
    property bool entryReady: false
    property var entryIntent: null
    property int consumedIntent: 0
    property int entryWorkspace: 0
    property var snapshot: null
    property string message: ""
    property string requestKind: ""
    property int requestedWorkspace: 0
    property int requestedPage: 0
    property string pendingOperation: ""
    property string pendingTarget: ""
    property int generation: 0
    property int requestGeneration: -1
    property int pendingDestination: 0
    property int requestedDestination: 0
    property var dragOwner: null
    property string dragTarget: ""
    property string dragOperation: ""
    property int dragDestination: 0
    property point dragStart: Qt.point(0,0)
    property bool dragging: false
    property point dragPoint: Qt.point(0,0)
    signal profilesRequested()
    signal profileRequested(string name)
    signal searchRequested()
    signal paletteRequested()
    signal navigatorRequested()

    function clearPending() { pendingOperation=""; pendingTarget=""; pendingDestination=0; }
    // Each physical MouseArea owns its own contact. A late release/cancel
    // from another grip must never complete or clear the current drag.
    function ownsDrag(owner) {
        return dragTarget!=="" && dragOwner===(owner===undefined?null:owner);
    }
    function clearDrag(owner) {
        if (owner!==undefined&&!ownsDrag(owner)) return;
        dragTarget=""; dragOperation=""; dragDestination=0; dragging=false; dragOwner=null;
    }
    onSnapshotChanged: clearDrag()
    function startDrag(operation,target,point,owner) {
        if (dragTarget||!active||!visible||bridge.running||!Logic.movable(snapshot,operation,target)) return;
        clearPending();
        clearDrag();
        dragOwner=owner===undefined?null:owner;
        dragTarget=target;
        dragOperation=operation;
        dragStart=point;
        dragPoint=point;
        scroller.cancelFlick();
    }
    function updateDrag(point,owner) {
        if (!ownsDrag(owner)) return;
        if (!dragTarget||!active||!visible||bridge.running) { clearDrag(); return; }
        dragPoint=point;
        const dx=point.x-dragStart.x,dy=point.y-dragStart.y;
        if (!dragging&&dx*dx+dy*dy<64) return;
        dragging=true;
        followFocus=false;
        dragDestination=0;
        const scrollPoint=overview.mapToItem(overview.scroller,point.x,point.y);
        if (scrollPoint.x<0||scrollPoint.y<0||scrollPoint.x>=overview.scroller.width||scrollPoint.y>=overview.scroller.height) return;
        for (let i=0;i<workspaceButtons.count;i++) {
            const item=workspaceButtons.itemAt(i);
            if (!item||!item.visible||!snapshot||i+1===snapshot.selected) continue;
            const pos=overview.mapToItem(item,point.x,point.y);
            if (pos.x>=0&&pos.y>=0&&pos.x<item.width&&pos.y<item.height) { dragDestination=i+1; break; }
        }
    }
    Timer {
        interval: 16
        repeat: true
        running: overview.dragging&&overview.active&&overview.visible&&!bridge.running
        onTriggered: {
            const p=overview.mapToItem(overview.scroller,overview.dragPoint.x,overview.dragPoint.y);
            if (p.x<0||p.x>=overview.scroller.width) return;
            const dy=Logic.dragScrollDelta(p.y,overview.scroller.height);
            const before=overview.scroller.contentY;
            const maxY=Math.max(0,overview.scroller.contentHeight-overview.scroller.height);
            const next=Math.max(0,Math.min(maxY,before+dy));
            if (next!==before) {
                overview.scroller.contentY=next;
                overview.updateDrag(overview.dragPoint,overview.dragOwner);
            }
        }
    }
    function finishDrag(point,owner) {
        if (!ownsDrag(owner)) return;
        updateDrag(point,owner);
        if (!ownsDrag(owner)) return;
        const operation=dragOperation,target=dragTarget,destination=dragDestination;
        const drop=dragging&&destination!==0;
        clearDrag();
        if (drop) chooseMove(operation,target,destination);
    }
    function chooseMove(operation,target,destination) {
        if (!active||!visible||bridge.running||!Logic.movable(snapshot,operation,target)) return;
        clearPending();
        pendingOperation="move-"+operation;
        pendingTarget=target;
        pendingDestination=Logic.destinations(snapshot).includes(destination)?destination:0;
        if (pendingDestination) focusConfirmation(pendingOperation,target);
        else Qt.callLater(() => {
            if (overview.active&&overview.visible&&overview.pendingOperation==="move-"+operation&&overview.pendingTarget===target)
                destinationChoice.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function focusConfirmation(operation,target) {
        Qt.callLater(() => {
            if (overview.active&&overview.visible&&overview.pendingOperation===operation&&overview.pendingTarget===target)
                cancelConfirmation.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function consumeIntent() {
        if (entryIntent&&Number.isInteger(entryIntent.serial)&&entryIntent.serial>0&&entryIntent.serial!==consumedIntent
                &&Logic.integer(entryIntent.workspace,1,9)) {
            consumedIntent=entryIntent.serial;
            entryWorkspace=entryIntent.workspace;
        }
        return entryWorkspace;
    }
    function openEntry() {
        if (!active||!visible||bridge.running) return;
        const workspace=consumeIntent();
        entryWorkspace=0;
        refresh(workspace,0);
    }
    onEntryIntentChanged: if (entryReady&&active&&visible) { generation++; consumeIntent(); openEntry(); }
    function refresh(workspace,page) {
        if (!active||!visible||bridge.running) return;
        clearPending();
        clearDrag();
        snapshot=null;
        requestKind="overview";
        requestGeneration=generation;
        requestedWorkspace=workspace;
        requestedPage=page;
        message="작업 공간을 확인하고 있어요.";
        if (!bridge.start(["marshmallow-compositor","--group-control","overview",String(workspace),String(page)]))
            message="조회 요청을 시작하지 못했어요.";
    }
    function acceptInventory(result) {
        clearPending();
        clearDrag();
        if (!Logic.matchesInventory(result,requestedWorkspace,requestedPage)) {
            snapshot=null;
            message=Profiles.errorLabel(result?result.error:"invalid-response");
            return false;
        }
        snapshot=result;
        message="현재 세션의 작업 공간을 확인했어요.";
        return true;
    }
    function choose(operation,target) {
        if (!active||!visible||bridge.running||!Logic.command(snapshot,operation,target)) return;
        clearPending();
        pendingOperation=operation;
        pendingTarget=target;
        focusConfirmation(operation,target);
    }
    function confirm() {
        const operation=pendingOperation;
        const move=operation.startsWith("move-");
        const destination=pendingDestination;
        const command=move?Logic.relocationCommand(snapshot,operation.slice(5),pendingTarget,destination)
            :Logic.command(snapshot,operation,pendingTarget);
        clearPending();
        if (!active||!visible||bridge.running||!command) return;
        requestedWorkspace=move?snapshot.active:snapshot.selected;
        requestedDestination=move?destination:0;
        requestKind=operation;
        requestGeneration=generation;
        snapshot=null;
        if (!bridge.start(command)) message="이동 요청을 시작하지 못했어요.";
    }
    onActiveChanged: {
        if (!entryReady) return;
        generation++;
        clearPending();
        clearDrag();
        snapshot=null;
        if (active&&visible&&!bridge.running) openEntry();
    }
    onVisibleChanged: {
        if (!entryReady) return;
        if (!visible) { generation++; clearPending(); clearDrag(); snapshot=null; }
        else if (active&&!bridge.running&&!snapshot) openEntry();
    }
    Component.onCompleted: { entryReady=true; if (active&&visible&&!bridge.running&&!snapshot) openEntry(); }
    BridgeProcess {
        id: bridge
        objectName: "overviewBridge"
        timeoutMs: 5000
        onFinished: result => {
            if (!overview.active||!overview.visible) return;
            if (overview.requestGeneration!==overview.generation) {
                overview.openEntry();
                return;
            }
            if (overview.requestKind==="overview") { overview.acceptInventory(result); return; }
            const moved=overview.requestKind.startsWith("move-");
            const ok=moved?Logic.matchesRelocation(result,overview.requestKind.slice(5),overview.requestedWorkspace,overview.requestedDestination)
                :Logic.matchesOutcome(result,overview.requestKind,overview.requestedWorkspace);
            if (!ok) {
                overview.message=Profiles.errorLabel(result.error);
                return;
            }
            overview.message=moved?"작업 공간 "+overview.requestedDestination+"으로 이동했어요. 현재 작업 공간은 유지됩니다. 새로고침해 확인하세요.":"작업 공간 이동 또는 창 전환을 요청했어요. 새로고침해 확인하세요.";
        }
    }
    ToolLabel { theme: overview.theme; heading: true; text: "작업 공간 Overview" }
    RowLayout {
        Layout.fillWidth: true
        TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "창 검색"; onClicked: overview.searchRequested() }
        TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "통합 검색"; onClicked: overview.paletteRequested() }
        TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "통합 탐색"; onClicked: overview.navigatorRequested() }
    }
    ToolLabel { theme: overview.theme; text: "9개 작업 공간의 창과 그룹, 저장된 작업 환경을 한눈에 확인하세요. 실제 화면 캡처가 아닌 상대 배치 미리보기입니다." }
    TouchButton {
        theme: overview.theme; Layout.fillWidth: true
        enabled: !bridge.running
        text: bridge.running?"확인 중…":"현재 세션 새로고침"
        onClicked: overview.refresh(overview.snapshot?overview.snapshot.selected:0,overview.snapshot?overview.snapshot.page:0)
    }
    ToolLabel { theme: overview.theme; text: overview.message; Accessible.role: Accessible.AlertMessage }
    ToolLabel { theme: overview.theme; visible: !!overview.snapshot&&overview.snapshot.canRelocate===true; text: overview.dragging?"이동할 작업 공간으로 끌어 놓으세요.": "창 미리보기 또는 이동 손잡이를 다른 공간에 끌어 놓거나 이동 버튼을 사용하세요." }
    GridLayout {
        columns: 3
        Layout.fillWidth: true
        visible: !!overview.snapshot
        Repeater {
            id: workspaceButtons
            model: overview.snapshot?overview.snapshot.workspaces:[]
            TouchButton {
                required property var modelData
                theme: overview.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                enabled: !bridge.running
                accent: overview.dragging?overview.dragDestination===modelData.number:!!overview.snapshot&&overview.snapshot.selected===modelData.number
                text: (overview.snapshot&&overview.snapshot.active===modelData.number?"● ":"")+modelData.number+" · "+modelData.windows+"개"
                label: "작업 공간 "+modelData.number+", 창 "+modelData.windows+"개, 최소화 "+modelData.hidden+"개, 그룹 "+modelData.groups+"개"
                onClicked: if (!overview.dragging) overview.refresh(modelData.number,0)
            }
        }
    }
    ToolLabel {
        theme: overview.theme; heading: true
        visible: !!overview.snapshot
        text: overview.snapshot?"작업 공간 "+overview.snapshot.selected+(overview.snapshot.selected===overview.snapshot.active?" · 현재":"")+" · 창 "+overview.snapshot.total+"개":""
    }
    TouchButton {
        theme: overview.theme; Layout.fillWidth: true
        visible: !!overview.snapshot&&overview.snapshot.active!==overview.snapshot.selected
        enabled: !bridge.running
        text: "이 작업 공간으로 전환"
        onClicked: overview.choose("workspace","")
    }
    Rectangle {
        id: preview
        Layout.fillWidth: true
        implicitHeight: Math.max(120,width*0.56)
        visible: !!overview.snapshot&&overview.snapshot.windows.length>0
        color: overview.theme.card
        border.color: overview.theme.stroke
        radius: overview.theme.radius
        clip: true
        Repeater {
            model: overview.snapshot?overview.snapshot.windows:[]
            Rectangle {
                id: tile
                required property var modelData
                required property int index
                visible: !!modelData.bounds
                x: modelData.bounds?preview.width*modelData.bounds[0]/10000:0
                y: modelData.bounds?preview.height*modelData.bounds[1]/10000:0
                width: modelData.bounds?preview.width*(modelData.bounds[2]-modelData.bounds[0])/10000:0
                height: modelData.bounds?preview.height*(modelData.bounds[3]-modelData.bounds[1])/10000:0
                z: 8-index
                color: overview.theme.tint
                opacity: modelData.hidden?0.45:0.86
                border.color: modelData.group?overview.theme.berry:overview.theme.stroke
                clip: true
                MouseArea {
                    id: tileDrag
                    anchors.fill: parent
                    enabled: !!tile.modelData.id&&!!overview.snapshot&&overview.snapshot.canRelocate===true
                    acceptedButtons: Qt.LeftButton
                    preventStealing: true
                    cursorShape: pressed?Qt.ClosedHandCursor:Qt.OpenHandCursor
                    onPressed: mouse => overview.startDrag("window",tile.modelData.id,mapToItem(overview,mouse.x,mouse.y),tileDrag)
                    onPositionChanged: mouse => { if (pressed) overview.updateDrag(mapToItem(overview,mouse.x,mouse.y),tileDrag); }
                    onReleased: mouse => overview.finishDrag(mapToItem(overview,mouse.x,mouse.y),tileDrag)
                    onCanceled: overview.clearDrag(tileDrag)
                }
                Text {
                    anchors.centerIn: parent
                    text: String(tile.index+1)
                    color: overview.theme.ink
                    font.pixelSize: overview.theme.typeScale.caption
                }
            }
        }
    }
    // Dedicated grip avoids stealing scroll gestures from the rest of a row.
    component MoveGrip: Rectangle {
        id: grip
        required property string operation
        required property string target
        Layout.minimumWidth: 48
        Layout.preferredWidth: 48
        Layout.preferredHeight: 48
        radius: overview.theme.radius
        color: mouse.pressed?overview.theme.pressed:overview.theme.card
        border.color: overview.theme.stroke
        Text { anchors.centerIn: parent; text: "↕"; color: overview.theme.ink; font.pixelSize: 22 }
        MouseArea {
            id: mouse
            anchors.fill: parent
            acceptedButtons: Qt.LeftButton
            preventStealing: true
            cursorShape: pressed?Qt.ClosedHandCursor:Qt.OpenHandCursor
            onPressed: event => overview.startDrag(grip.operation,grip.target,mapToItem(overview,event.x,event.y),mouse)
            onPositionChanged: event => { if (pressed) overview.updateDrag(mapToItem(overview,event.x,event.y),mouse); }
            onReleased: event => overview.finishDrag(mapToItem(overview,event.x,event.y),mouse)
            onCanceled: overview.clearDrag(mouse)
        }
    }
    ToolLabel { theme: overview.theme; visible: !!overview.snapshot&&overview.snapshot.total===0; text: "이 작업 공간에는 창이 없어요." }
    Repeater {
        model: overview.snapshot?overview.snapshot.windows:[]
        ColumnLayout {
            id: entry
            required property var modelData
            required property int index
            Layout.fillWidth: true
            ToolLabel {
                theme: overview.theme
                heading: true
                text: (entry.index+1)+". "+Logic.safeLabel(entry.modelData.title||entry.modelData.app||"제목 없는 창")
            }
            ToolLabel {
                theme: overview.theme
                text: Logic.safeLabel(entry.modelData.app)+(entry.modelData.hidden?" · 최소화":"")
                    +(entry.modelData.group&&overview.snapshot?" · 그룹 "+Logic.groupNumber(overview.snapshot.windows,entry.modelData.group):"")
            }
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    theme: overview.theme; Layout.fillWidth: true
                    enabled: !!entry.modelData.id&&!bridge.running
                    text: entry.modelData.hidden?"창 복원":"창 전환"
                    onClicked: overview.choose("window",entry.modelData.id)
                }
                TouchButton {
                    theme: overview.theme; Layout.fillWidth: true
                    visible: !!entry.modelData.group
                    enabled: !!entry.modelData.id&&entry.modelData.groupVisible&&!bridge.running
                    text: "그룹 전환"
                    onClicked: overview.choose("group",entry.modelData.id)
                }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: !!overview.snapshot&&overview.snapshot.canRelocate===true&&!!entry.modelData.id
                TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "창 이동"; onClicked: overview.chooseMove("window",entry.modelData.id,0) }
                MoveGrip { operation: "window"; target: entry.modelData.id }
            }
            RowLayout {
                Layout.fillWidth: true
                visible: !!overview.snapshot&&overview.snapshot.canRelocate===true&&!!entry.modelData.id&&!!entry.modelData.group
                TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "그룹 이동"; onClicked: overview.chooseMove("group",entry.modelData.id,0) }
                MoveGrip { operation: "group"; target: entry.modelData.id }
            }
        }
    }
    RowLayout {
        visible: !!overview.snapshot&&overview.snapshot.total>8
        Layout.fillWidth: true
        TouchButton {
            theme: overview.theme; Layout.fillWidth: true
            enabled: !!overview.snapshot&&overview.snapshot.page>0&&!bridge.running
            text: "이전"
            onClicked: overview.refresh(overview.snapshot.selected,overview.snapshot.page-1)
        }
        ToolLabel {
            theme: overview.theme
            text: overview.snapshot?(overview.snapshot.page+1)+" / "+Math.max(1,Math.ceil(overview.snapshot.total/8)):""
        }
        TouchButton {
            theme: overview.theme; Layout.fillWidth: true
            enabled: !!overview.snapshot&&(overview.snapshot.page+1)*8<overview.snapshot.total&&!bridge.running
            text: "다음"
            onClicked: overview.refresh(overview.snapshot.selected,overview.snapshot.page+1)
        }
    }
    ToolLabel {
        theme: overview.theme; heading: true
        visible: !!overview.snapshot
        text: "이 작업 공간의 저장 프로필"
    }
    ToolLabel {
        theme: overview.theme
        visible: !!overview.snapshot
        text: overview.snapshot?(overview.snapshot.profiles.length?"저장된 프로필 "+overview.snapshot.profiles.length+"개":"저장된 프로필 없음"):""
    }
    Repeater {
        model: overview.snapshot?overview.snapshot.profiles:[]
        TouchButton {
            required property string modelData
            theme: overview.theme
            Layout.fillWidth: true
            text: (modelData||"기본 슬롯")+" 열기"
            onClicked: overview.profileRequested(modelData)
        }
    }
    TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "작업 환경 관리자 열기"; onClicked: overview.profilesRequested() }
    ToolLabel {
        theme: overview.theme
        visible: overview.pendingOperation!==""
        text: {
            if (!overview.snapshot||!overview.pendingOperation) return "";
            const row=overview.snapshot.windows.find(w=>w.id===overview.pendingTarget);
            const name=row?Logic.safeLabel(row.title||row.app||"제목 없는 창"):"";
            if (overview.pendingOperation.startsWith("move-")) {
                const where=overview.pendingDestination?"작업 공간 "+overview.pendingDestination:"이동할 작업 공간";
                return overview.pendingOperation==="move-group"?name+"의 전체 그룹 → "+where+" · 최소화 상태 유지"
                    :name+" → "+where+(row&&row.group?" · 기존 그룹에서 분리":"");
            }
            return overview.pendingOperation==="group"?name+"의 그룹을 함께 전환할까요? 최소화된 창은 유지됩니다."
                :overview.pendingOperation==="window"?name+" 창으로 전환할까요?"
                :"작업 공간 "+overview.snapshot.selected+"으로 이동할까요?";
        }
    }
    ToolChoice {
        id: destinationChoice
        objectName: "overviewDestination"
        theme: overview.theme
        label: "이동할 작업 공간"
        visible: overview.pendingOperation.startsWith("move-")
        model: [{id:0,label:"작업 공간 선택"}].concat(Logic.destinations(overview.snapshot).map(n=>({id:n,label:"작업 공간 "+n})))
        currentIndex: Math.max(0,destinationChoice.model.findIndex(row=>row.id===overview.pendingDestination))
        onActivated: index => {
            overview.pendingDestination=destinationChoice.model[index].id;
            currentIndex=Qt.binding(()=>Math.max(0,destinationChoice.model.findIndex(row=>row.id===overview.pendingDestination)));
        }
    }
    RowLayout {
        visible: overview.pendingOperation!==""
        Layout.fillWidth: true
        TouchButton { objectName: "overviewConfirm"; theme: overview.theme; Layout.fillWidth: true; text: "확인"; enabled: !overview.pendingOperation.startsWith("move-")||overview.pendingDestination!==0; onClicked: overview.confirm() }
        TouchButton { id: cancelConfirmation; theme: overview.theme; Layout.fillWidth: true; text: "취소"; onClicked: overview.clearPending() }
    }
}
