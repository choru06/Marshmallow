// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "GroupProfileLogic.js" as Logic

ToolPage {
    id: manager
    required property var theme
    property bool active: false
    property bool ready: false
    property bool enabledProfiles: false
    property var profiles: []
    property string selectedName: ""
    property string message: ""
    property var live: null
    property string controlMessage: ""
    property string pendingOperation: ""
    property string sentOperation: ""
    property string sentName: ""
    readonly property bool controlBusy: controller.running
    readonly property int selectedIndex: Logic.selectIndex(profiles,selectedName)
    readonly property var selected: selectedIndex>=0?profiles[selectedIndex]:null
    signal copyRequested(string text)

    function refresh() {
        if (reader.running||controller.running) return;
        live=null;
        pendingOperation="";
        ready=false;
        profiles=[];
        enabledProfiles=false;
        // Read-only subcommand; no fallback to arbitrary command execution.
        if (!reader.start(["marshmallow-compositor","--group-profiles"]))
            message="프로필 조회를 시작하지 못했어요.";
    }
    function acceptReply(reply) {
        if (!Logic.validReply(reply)) {
            ready=false;
            enabledProfiles=false;
            profiles=[];
            message="프로필을 읽지 못했어요. 자체 컴포지터 바이너리와 기본 설정을 확인하세요.";
            return false;
        }
        profiles=reply.profiles;
        enabledProfiles=reply.enabled;
        ready=true;
        if (selected) selectedName=selected.name;
        message=enabledProfiles?"기본 설정과 저장 파일을 읽었어요. 실행 중인 세션의 확인 응답은 아닙니다.":"기본 설정에서 작업 그룹 저장 기능이 꺼져 있어요.";
        return true;
    }
    onSelectedNameChanged: { live=null; pendingOperation=""; }
    onActiveChanged: {
        live=null;
        pendingOperation="";
        if (active&&!reader.running&&!controller.running) refresh();
    }
    Component.onCompleted: if (active&&!reader.running&&!ready) refresh()
    BridgeProcess {
        id: reader
        timeoutMs: 5000
        onFinished: result => manager.acceptReply(result)
    }

    function inspectControl() {
        if (!active||!selected||reader.running||controller.running) return;
        live=null;
        pendingOperation="";
        sentOperation="inspect";
        sentName=selected.name;
        controlMessage="";
        if (!controller.start(["marshmallow-compositor","--group-control","inspect",sentName||"-"]))
            controlMessage="제어 조회를 시작하지 못했어요.";
    }
    function chooseOperation(operation) {
        if (active&&!reader.running&&!controller.running&&Logic.canControl(selected,live,operation))
            pendingOperation=operation;
    }
    function executeControl() {
        const operation=pendingOperation;
        pendingOperation="";
        if (!active||reader.running||controller.running||!Logic.canControl(selected,live,operation)) return;
        sentName=selected.name;
        sentOperation=operation;
        const args=["marshmallow-compositor","--group-control",operation,sentName||"-",
            String(live.workspace),live.target,live.revision,live.epoch];
        live=null;
        if (!controller.start(args)) controlMessage="요청을 시작하지 못했어요.";
    }
    BridgeProcess {
        id: controller
        timeoutMs: 5000
        onFinished: result => {
            const operation=manager.sentOperation;
            if (operation==="inspect") {
                if (!manager.active||!manager.selected||manager.selected.name!==manager.sentName) return;
                if (!Logic.validControl(result,manager.sentName)) {
                    manager.controlMessage=Logic.errorLabel(result.error);
                    return;
                }
                if (result.revision!==manager.selected.revision) {
                    manager.controlMessage="실행 중인 세션의 저장본과 조회 결과가 달라요. 새로고침하세요.";
                    return;
                }
                manager.live=result;
                manager.controlMessage="현재 컴포지터의 작업 공간과 대상 그룹을 확인했어요.";
                return;
            }
            if (!Logic.validOutcome(result,operation)) {
                manager.controlMessage=Logic.errorLabel(result.error);
                return;
            }
            manager.controlMessage=operation==="save"?"그룹 "+result.count+"개 창을 저장했어요."
                :operation==="restore"?"창 "+result.count+"개의 배치를 요청했어요. 앱의 크기 변경 응답은 별도입니다."
                :"앱 "+result.count+"개의 실행을 요청했어요. 실제 창이 열린 뒤 다시 확인하세요.";
            if (manager.active) manager.refresh();
        }
    }

    ToolLabel { theme: manager.theme; heading: true; text: "작업 환경 관리자" }
    ToolLabel { theme: manager.theme; text: "저장된 앱 구성과 배치를 확인하세요. 제어 기능을 허용한 자체 컴포지터에서는 직접 요청할 수도 있어요." }
    TouchButton { objectName: "groupProfilesRefresh"; theme: manager.theme; Layout.fillWidth: true; enabled: !reader.running&&!manager.controlBusy; text: reader.running?"읽는 중…":"새로고침"; onClicked: manager.refresh() }
    ToolLabel { theme: manager.theme; text: manager.message; visible: text!==""; Accessible.role: Accessible.AlertMessage }
    ToolChoice {
        objectName: "groupProfileChoice"
        theme: manager.theme
        label: "작업 환경 선택"
        visible: manager.ready&&manager.enabledProfiles
        enabled: !manager.controlBusy
        model: manager.profiles.map(p=>({id:p.name,label:(p.name||"기본 슬롯")+" · "+Logic.statusLabel(p.status)}))
        currentIndex: manager.selectedIndex
        onModelChanged: currentIndex=Qt.binding(()=>manager.selectedIndex)
        onActivated: index => {
            if (manager.profiles[index]) manager.selectedName=manager.profiles[index].name;
            currentIndex=Qt.binding(()=>manager.selectedIndex);
        }
    }
    ToolLabel {
        theme: manager.theme
        visible: !!manager.selected
        heading: true
        text: manager.selected?(manager.selected.name||"기본 슬롯")+" · "+Logic.statusLabel(manager.selected.status):""
    }
    ToolLabel {
        objectName: "groupProfileWorkspace"
        theme: manager.theme
        visible: !!manager.selected&&manager.selected.status==="saved"
        text: visible?"작업 공간 "+manager.selected.workspace+" · 앱 "+manager.selected.members.length+"개":""
    }
    Rectangle {
        id: preview
        objectName: "groupProfilePreview"
        Layout.fillWidth: true
        implicitHeight: Math.max(120,width*0.56)
        visible: !!manager.selected&&manager.selected.status==="saved"
        color: manager.theme.card
        border.color: manager.theme.stroke
        radius: manager.theme.radius
        clip: true
        Repeater {
            model: manager.selected?manager.selected.members:[]
            Rectangle {
                id: tile
                required property var modelData
                required property int index
                x: preview.width*modelData.bounds[0]/10000
                y: preview.height*modelData.bounds[1]/10000
                width: preview.width*(modelData.bounds[2]-modelData.bounds[0])/10000
                height: preview.height*(modelData.bounds[3]-modelData.bounds[1])/10000
                color: manager.theme.tint
                border.color: manager.theme.berry
                clip: true
                Text {
                    anchors.centerIn: parent
                    width: Math.max(0,parent.width-4)
                    text: String(tile.index+1)
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignHCenter
                    color: manager.theme.ink
                    font.pixelSize: manager.theme.typeScale.caption
                }
            }
        }
    }
    Repeater {
        model: manager.selected?manager.selected.members:[]
        ToolLabel {
            required property var modelData
            required property int index
            theme: manager.theme
            text: (index+1)+". "+Logic.displayId(modelData.appId)+" · "+(modelData.allowed?"실행 허용 목록 등록":"직접 실행 필요")
        }
    }
    ToolLabel { theme: manager.theme; heading: true; visible: !!manager.selected; text: "실행 중인 컴포지터 제어" }
    TouchButton {
        objectName: "groupControlInspect"
        theme: manager.theme; Layout.fillWidth: true
        visible: !!manager.selected
        enabled: manager.active&&!reader.running&&!manager.controlBusy
        text: manager.controlBusy?"확인 중…":"현재 세션 확인"
        onClicked: manager.inspectControl()
    }
    ToolLabel { theme: manager.theme; visible: manager.controlMessage!==""; text: manager.controlMessage; Accessible.role: Accessible.AlertMessage }
    ToolLabel {
        theme: manager.theme; visible: !!manager.live
        text: manager.live?"현재 작업 공간 "+manager.live.workspace+" · 저장 대상 "+manager.live.count+"개 창"
            +(manager.live.count?" · "+Logic.displayId(manager.live.summary):""):""
    }
    Repeater {
        model: [{op:"save",label:"현재 그룹 저장"},{op:"launch",label:"필요한 앱 실행"},{op:"restore",label:"창 배치 복원"}]
        TouchButton {
            required property var modelData
            objectName: "groupControl_"+modelData.op
            theme: manager.theme
            Layout.fillWidth: true
            visible: !!manager.live
            enabled: manager.active&&!manager.controlBusy&&Logic.canControl(manager.selected,manager.live,modelData.op)
            text: modelData.label
            onClicked: manager.chooseOperation(modelData.op)
        }
    }
    ToolLabel {
        theme: manager.theme
        visible: manager.pendingOperation!==""
        text: manager.pendingOperation==="save"?"표시된 그룹으로 선택한 저장 슬롯을 교체할까요?"
            :manager.pendingOperation==="launch"?"허용 목록에 등록된 필요한 앱의 실행을 요청할까요?"
            :"저장된 배치로 창을 이동할까요?"
    }
    RowLayout {
        Layout.fillWidth: true
        visible: manager.pendingOperation!==""
        TouchButton { objectName: "groupControlConfirm"; theme: manager.theme; Layout.fillWidth: true; text: "확인"; onClicked: manager.executeControl() }
        TouchButton { theme: manager.theme; Layout.fillWidth: true; text: "취소"; onClicked: manager.pendingOperation="" }
    }
    ToolLabel { theme: manager.theme; heading: true; visible: !!manager.selected; text: "작업 단축키" }
    Repeater {
        model: manager.selected?[
            {label:"현재 그룹 저장",keys:manager.selected.save,available:true},
            {label:"필요한 앱 실행",keys:manager.selected.launch,available:manager.selected.status==="saved"},
            {label:"창 배치 복원",keys:manager.selected.restore,available:manager.selected.status==="saved"}
        ]:[]
        ColumnLayout {
            id: actionRow
            required property var modelData
            Layout.fillWidth: true
            ToolLabel { theme: manager.theme; text: actionRow.modelData.label+" · "+(actionRow.modelData.keys.length?actionRow.modelData.keys.join(" / "):"단축키 미설정") }
            TouchButton {
                theme: manager.theme
                Layout.fillWidth: true
                text: "단축키 복사"
                enabled: actionRow.modelData.available&&actionRow.modelData.keys.length>0
                onClicked: manager.copyRequested(actionRow.modelData.keys[0])
            }
        }
    }
    ToolLabel {
        theme: manager.theme
        visible: !!manager.selected
        text: "저장: 패널을 닫고 원하는 그룹의 창에 포커스를 둔 뒤 저장 키를 누르세요. 실행·복원: 저장된 작업 공간에서 실행 키를 누르고 앱이 열린 뒤 복원 키를 누르세요. 제어 기능이 꺼져 있으면 이 단축키를 사용하세요. 복사 버튼은 입력을 합성하지 않습니다."
    }
}
