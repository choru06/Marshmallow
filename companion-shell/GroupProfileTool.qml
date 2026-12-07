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
    readonly property int selectedIndex: Logic.selectIndex(profiles,selectedName)
    readonly property var selected: selectedIndex>=0?profiles[selectedIndex]:null
    signal copyRequested(string text)

    function refresh() {
        if (reader.running) return;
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
    onActiveChanged: if (active&&!reader.running) refresh()
    Component.onCompleted: if (active&&!reader.running&&!ready) refresh()
    BridgeProcess {
        id: reader
        timeoutMs: 5000
        onFinished: result => manager.acceptReply(result)
    }

    ToolLabel { theme: manager.theme; heading: true; text: "작업 환경 관리자" }
    ToolLabel { theme: manager.theme; text: "저장된 앱 구성과 배치를 확인하세요. 실제 작업은 아래 단축키로 수행하며, 이 화면은 기본 설정만 읽습니다." }
    TouchButton { objectName: "groupProfilesRefresh"; theme: manager.theme; Layout.fillWidth: true; enabled: !reader.running; text: reader.running?"읽는 중…":"새로고침"; onClicked: manager.refresh() }
    ToolLabel { theme: manager.theme; text: manager.message; visible: text!==""; Accessible.role: Accessible.AlertMessage }
    ToolChoice {
        objectName: "groupProfileChoice"
        theme: manager.theme
        label: "작업 환경 선택"
        visible: manager.ready&&manager.enabledProfiles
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
        text: "저장: 패널을 닫고 원하는 그룹의 창에 포커스를 둔 뒤 저장 키를 누르세요. 실행·복원: 저장된 작업 공간에서 실행 키를 누르고 앱이 열린 뒤 복원 키를 누르세요. 이 화면의 복사 버튼은 앱을 실행하거나 창을 이동하지 않습니다."
    }
}
