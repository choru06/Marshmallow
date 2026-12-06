// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: card
    required property var theme
    property var policy: null
    readonly property bool saved: theme.autoPowerMode === true
    readonly property bool saving: theme.optionsSaving === true
    property bool submitted: false
    property bool requestedValue: false
    property string saveMessage: ""
    Layout.fillWidth: true
    spacing: 6
    onSavingChanged: if (!saving && submitted) settle()
    function settle() {
        saveMessage = saved === requestedValue ? qsTr("자동 전원 모드 설정을 저장했습니다.")
            : qsTr("저장하지 못했습니다. 기존 설정이 유지됩니다.");
        submitted = false;
    }
    function toggle() {
        if (!policy || policy.busy || saving || theme.settingsWritable !== true || (!saved && !policy.available)) return false;
        requestedValue = !saved;
        submitted = true;
        saveMessage = "";
        const accepted = theme.setOption("autoPowerMode", requestedValue);
        if (!accepted || !saving) settle();
        return accepted;
    }
    ToolLabel {
        theme: card.theme
        heading: true
        text: qsTr("자동 전원 모드")
    }
    ToolLabel {
        theme: card.theme
        text: qsTr("배터리로 전환하면 절전, 전원을 연결하면 균형 모드로 바꿉니다.")
    }
    TouchButton {
        objectName: "autoPowerModeToggle"
        theme: card.theme
        Layout.fillWidth: true
        text: card.saved ? qsTr("자동 전원 모드 끄기") : qsTr("자동 전원 모드 켜기")
        enabled: !!card.policy && !card.policy.busy && !card.saving && card.theme.settingsWritable === true
            && (card.saved || card.policy.available)
        onClicked: card.toggle()
    }
    ToolLabel {
        objectName: "autoPowerModeStatus"
        theme: card.theme
        text: !card.policy || !card.policy.available ? qsTr("전원 상태 또는 전원 모드를 확인할 수 없습니다.")
            : card.saved ? qsTr("다음 전원 연결 변화부터 적용됩니다.") : qsTr("자동 전원 모드 꺼짐")
    }
    ToolLabel {
        theme: card.theme
        visible: card.saving && card.submitted
        text: qsTr("설정을 저장하는 중…")
    }
    ToolLabel {
        theme: card.theme
        visible: card.saveMessage !== ""
        text: card.saveMessage
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        theme: card.theme
        visible: !!card.policy && card.policy.message !== ""
        text: card.policy ? card.policy.message : ""
        Accessible.role: Accessible.AlertMessage
    }
}
