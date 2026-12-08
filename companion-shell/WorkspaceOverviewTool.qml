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
    property var snapshot: null
    property string message: ""
    property string requestKind: ""
    property int requestedWorkspace: 0
    property string pendingOperation: ""
    property string pendingTarget: ""
    property int generation: 0
    property int requestGeneration: -1
    signal profilesRequested()

    function clearPending() { pendingOperation=""; pendingTarget=""; }
    function refresh(workspace,page) {
        if (!active||!visible||bridge.running) return;
        clearPending();
        snapshot=null;
        requestKind="overview";
        requestGeneration=generation;
        requestedWorkspace=workspace;
        message="작업 공간을 확인하고 있어요.";
        if (!bridge.start(["marshmallow-compositor","--group-control","overview",String(workspace),String(page)]))
            message="조회 요청을 시작하지 못했어요.";
    }
    function acceptInventory(result) {
        clearPending();
        if (!Logic.validReply(result)||(requestedWorkspace!==0&&result.selected!==requestedWorkspace)) {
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
        pendingOperation=operation;
        pendingTarget=target;
        Qt.callLater(() => {
            if (overview.active&&overview.visible&&overview.pendingOperation===operation&&overview.pendingTarget===target)
                cancelConfirmation.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function confirm() {
        const command=Logic.command(snapshot,pendingOperation,pendingTarget);
        const operation=pendingOperation;
        clearPending();
        if (!active||!visible||bridge.running||!command) return;
        requestedWorkspace=snapshot.selected;
        requestKind=operation;
        requestGeneration=generation;
        snapshot=null;
        if (!bridge.start(command)) message="이동 요청을 시작하지 못했어요.";
    }
    onActiveChanged: {
        generation++;
        clearPending();
        snapshot=null;
        if (active&&visible&&!bridge.running) refresh(0,0);
    }
    onVisibleChanged: {
        if (!visible) { generation++; clearPending(); snapshot=null; }
        else if (active&&!bridge.running&&!snapshot) refresh(0,0);
    }
    Component.onCompleted: if (active&&visible&&!bridge.running&&!snapshot) refresh(0,0)
    BridgeProcess {
        id: bridge
        timeoutMs: 5000
        onFinished: result => {
            if (!overview.active||!overview.visible) return;
            if (overview.requestGeneration!==overview.generation) {
                overview.refresh(0,0);
                return;
            }
            if (overview.requestKind==="overview") { overview.acceptInventory(result); return; }
            if (!Logic.matchesOutcome(result,overview.requestKind,overview.requestedWorkspace)) {
                overview.message=Profiles.errorLabel(result.error);
                return;
            }
            overview.message="작업 공간 이동 또는 창 전환을 요청했어요. 새로고침해 확인하세요.";
        }
    }
    ToolLabel { theme: overview.theme; heading: true; text: "작업 공간 Overview" }
    ToolLabel { theme: overview.theme; text: "9개 작업 공간의 창과 그룹, 저장된 작업 환경을 한눈에 확인하세요. 실제 화면 캡처가 아닌 상대 배치 미리보기입니다." }
    TouchButton {
        theme: overview.theme; Layout.fillWidth: true
        enabled: !bridge.running
        text: bridge.running?"확인 중…":"현재 세션 새로고침"
        onClicked: overview.refresh(overview.snapshot?overview.snapshot.selected:0,overview.snapshot?overview.snapshot.page:0)
    }
    ToolLabel { theme: overview.theme; text: overview.message; Accessible.role: Accessible.AlertMessage }
    GridLayout {
        columns: 3
        Layout.fillWidth: true
        visible: !!overview.snapshot
        Repeater {
            model: overview.snapshot?overview.snapshot.workspaces:[]
            TouchButton {
                required property var modelData
                theme: overview.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 0
                enabled: !bridge.running
                accent: !!overview.snapshot&&overview.snapshot.selected===modelData.number
                text: (overview.snapshot&&overview.snapshot.active===modelData.number?"● ":"")+modelData.number+" · "+modelData.windows+"개"
                label: "작업 공간 "+modelData.number+", 창 "+modelData.windows+"개, 최소화 "+modelData.hidden+"개, 그룹 "+modelData.groups+"개"
                onClicked: overview.refresh(modelData.number,0)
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
                Text {
                    anchors.centerIn: parent
                    text: String(tile.index+1)
                    color: overview.theme.ink
                    font.pixelSize: overview.theme.typeScale.caption
                }
            }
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
        text: overview.snapshot?(overview.snapshot.profiles.map(n=>n||"기본 슬롯").join(" · ")||"저장된 프로필 없음"):""
    }
    TouchButton { theme: overview.theme; Layout.fillWidth: true; text: "작업 환경 관리자 열기"; onClicked: overview.profilesRequested() }
    ToolLabel {
        theme: overview.theme
        visible: overview.pendingOperation!==""
        text: {
            if (!overview.snapshot||!overview.pendingOperation) return "";
            const row=overview.snapshot.windows.find(w=>w.id===overview.pendingTarget);
            const name=row?Logic.safeLabel(row.title||row.app||"제목 없는 창"):"";
            return overview.pendingOperation==="group"?name+"의 그룹을 함께 전환할까요? 최소화된 창은 유지됩니다."
                :overview.pendingOperation==="window"?name+" 창으로 전환할까요?"
                :"작업 공간 "+overview.snapshot.selected+"으로 이동할까요?";
        }
    }
    RowLayout {
        visible: overview.pendingOperation!==""
        Layout.fillWidth: true
        TouchButton { objectName: "overviewConfirm"; theme: overview.theme; Layout.fillWidth: true; text: "확인"; onClicked: overview.confirm() }
        TouchButton { id: cancelConfirmation; theme: overview.theme; Layout.fillWidth: true; text: "취소"; onClicked: overview.clearPending() }
    }
}
