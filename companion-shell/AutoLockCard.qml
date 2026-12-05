// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

Group {
    id: card
    property var policy: null
    readonly property var durations: [{id:0,label:qsTr("사용 안 함")},{id:5,label:qsTr("5분")},
        {id:10,label:qsTr("10분")},{id:15,label:qsTr("15분")},{id:30,label:qsTr("30분")}]
    readonly property int savedMinutes: typeof theme.autoLockMinutes === "number" ? theme.autoLockMinutes : 0
    readonly property bool saving: theme.optionsSaving === true
    property int selectedMinutes: savedMinutes
    property bool submitted: false
    property int submittedMinutes: 0
    property string saveMessage: ""
    onSavingChanged: {
        if (!saving && submitted) {
            saveMessage = savedMinutes === submittedMinutes ? qsTr("자동 잠금 설정을 저장했습니다.")
                : qsTr("저장하지 못했습니다. 기존 설정이 유지됩니다.")
            submitted = false;
        }
    }
    onSavedMinutesChanged: selectedMinutes = savedMinutes
    onPolicyChanged: selectedMinutes = savedMinutes

    function apply() {
        if (!policy || saving || policy.busy || selectedMinutes === savedMinutes
                || !durations.some(row => row.id === selectedMinutes)
                || (selectedMinutes !== 0 && !policy.available) || theme.settingsWritable !== true) return false;
        submittedMinutes = selectedMinutes;
        submitted = true;
        saveMessage = "";
        if (!theme.setOption("autoLockMinutes", selectedMinutes)) {
            submitted = false;
            saveMessage = qsTr("저장하지 못했습니다. 기존 설정이 유지됩니다.");
            return false;
        }
        if (!saving && submitted) {
            saveMessage = savedMinutes === submittedMinutes ? qsTr("자동 잠금 설정을 저장했습니다.")
                : qsTr("저장하지 못했습니다. 기존 설정이 유지됩니다.");
            submitted = false;
        }
        return true;
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            heading: true
            text: card.savedMinutes > 0 ? qsTr("%1분 동안 사용하지 않으면 잠금").arg(card.savedMinutes) : qsTr("자동 잠금 꺼짐")
        }
        ToolLabel {
            objectName: "autoLockStatus"
            theme: card.theme
            text: !card.policy ? qsTr("관리형 세션에서만 사용할 수 있습니다.")
                : card.policy.inhibited && card.savedMinutes > 0 ? qsTr("화면 켜 두기 중에는 잠시 멈춥니다.")
                : !card.policy.available ? qsTr("잠금 도구 또는 유휴 감지를 사용할 수 없습니다.")
                : card.policy.watching ? qsTr("자동 잠금 대기 중")
                : card.savedMinutes > 0 ? qsTr("자동 잠금 일시 중지") : qsTr("자동 잠금 사용 가능")
        }
        ToolChoice {
            objectName: "autoLockMinutes"
            theme: card.theme
            label: qsTr("잠금까지 기다리는 시간")
            model: card.durations
            currentIndex: Math.max(0, card.durations.findIndex(row => row.id === card.selectedMinutes))
            enabled: !!card.policy && !card.policy.busy && !card.saving && card.theme.settingsWritable === true
            onActivated: { card.selectedMinutes = currentValue; card.saveMessage = ""; }
        }
        TouchButton {
            objectName: "autoLockApply"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("자동 잠금 설정 저장")
            enabled: !!card.policy && !card.policy.busy && !card.saving && card.theme.settingsWritable === true
                && card.selectedMinutes !== card.savedMinutes && (card.selectedMinutes === 0 || card.policy.available)
            onClicked: card.apply()
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("이 설정은 화면만 잠급니다. 절전하거나 화면을 끄지 않습니다.")
        }
        ToolLabel {
            theme: card.theme
            visible: card.saving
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
        TouchButton {
            objectName: "autoLockRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("잠금 도구 다시 확인")
            enabled: !!card.policy && card.policy.canProbe && !card.policy.busy
            onClicked: card.policy.refresh()
        }
    }
}
