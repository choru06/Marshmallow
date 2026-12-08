// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "PolicySaveIntent.js" as Intent

ColumnLayout {
    id: card
    required property var theme
    property var policy: null
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool saved: theme.autoPowerMode === true
    readonly property bool saving: theme.optionsSaving === true
    property bool submitted: false
    property bool requestedValue: false
    property string saveMessage: ""
    Layout.fillWidth: true
    spacing: 6
    readonly property bool canApply: presentationActive && !!policy && !policy.busy && !saving && !submitted
        && theme.settingsWritable===true && (saved || policy.available)
    readonly property var actionIntent: ({policy:policy,saved:saved,target:!saved,allowed:canApply})
    // optionsSaving can become false before the commit/failure signal.
    // Only the actual acknowledgement proves an asynchronous write.
    Connections {
        target: card.theme
        function onOptionsSaved(snapshot) {
            if (!card.submitted) return;
            if (snapshot && snapshot.autoPowerMode === card.requestedValue) card.settle(true);
            else if (!card.saving) card.settle(false);
        }
        function onOptionsSaveFailed() { card.settle(false); }
    }
    onSavedChanged: if (!submitted) saveMessage=""
    onPolicyChanged: { submitted=false; saveMessage=""; }
    onPresentationActiveChanged: if (!presentationActive) { submitted=false; saveMessage=""; }
    function settle(accepted) {
        if (!submitted) return;
        saveMessage=presentationActive ? (Intent.saveOutcome(accepted,saved,requestedValue)
            ? qsTr("자동 전원 모드 설정을 저장했습니다.")
            : qsTr("저장하지 못했습니다. 현재 저장된 설정을 확인하세요.")) : "";
        submitted=false;
    }
    function toggle() {
        if (!canApply) return false;
        requestedValue=!saved;
        submitted=true;
        saveMessage="";
        const accepted=theme.setOption("autoPowerMode",requestedValue);
        if (!accepted) settle(false);
        else if (!saving) settle(true);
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
        text: card.submitted ? qsTr("저장 중…") : card.saved ? qsTr("자동 전원 모드 끄기") : qsTr("자동 전원 모드 켜기")
        enabled: card.canApply || (card.presentationActive && card.submitted)
        property var heldIntent: null
        property bool invalidated: false
        readonly property var liveIntent: card.actionIntent
        onLiveIntentChanged: if (heldIntent && !Intent.sameIntent(heldIntent,liveIntent)) invalidated = true
        onPressed: { heldIntent=liveIntent; invalidated=!liveIntent.allowed; }
        onCanceled: { heldIntent=null; invalidated=false; }
        onClicked: {
            const valid=!invalidated && (!heldIntent || Intent.sameIntent(heldIntent,liveIntent));
            heldIntent=null; invalidated=false;
            if (valid && liveIntent.allowed) card.toggle();
        }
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
