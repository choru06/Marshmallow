// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "PolicySaveIntent.js" as Intent

Group {
    id: card
    property var policy: null
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property var durations: [{id:0,label:qsTr("사용 안 함")},{id:5,label:qsTr("5분")},
        {id:10,label:qsTr("10분")},{id:15,label:qsTr("15분")},{id:30,label:qsTr("30분")}]
    readonly property int savedMinutes: typeof theme.autoLockMinutes === "number" ? theme.autoLockMinutes : 0
    readonly property bool saving: theme.optionsSaving === true
    property int selectedMinutes: savedMinutes
    property bool submitted: false
    property int submittedMinutes: 0
    property string saveMessage: ""
    readonly property bool canApply: presentationActive && !!policy && !saving && !submitted && !policy.busy
        && selectedMinutes !== savedMinutes && durations.some(row=>row.id===selectedMinutes)
        && (selectedMinutes===0 || policy.available) && theme.settingsWritable===true
    readonly property var actionIntent: ({policy:policy,saved:savedMinutes,target:selectedMinutes,allowed:canApply})
    function settle(accepted) {
        if (!submitted) return;
        const ok=Intent.saveOutcome(accepted,savedMinutes,submittedMinutes);
        saveMessage=presentationActive ? (ok ? qsTr("자동 잠금 설정을 저장했습니다.")
            : qsTr("저장하지 못했습니다. 현재 저장된 설정을 확인하세요.")) : "";
        submitted=false;
    }
    // optionsSaving can become false before the commit/failure signal.
    // Only the actual acknowledgement proves an asynchronous write.
    Connections {
        target: card.theme
        function onOptionsSaved(snapshot) {
            if (!card.submitted) return;
            if (snapshot && snapshot.autoLockMinutes === card.submittedMinutes) card.settle(true);
            else if (!card.saving) card.settle(false);
        }
        function onOptionsSaveFailed() { card.settle(false); }
    }
    onSavedMinutesChanged: {
        selectedMinutes=savedMinutes;
        if (!submitted) saveMessage="";
    }
    onPolicyChanged: { selectedMinutes=savedMinutes; saveMessage=""; submitted=false; }
    onPresentationActiveChanged: if (!presentationActive) {
        selectedMinutes=savedMinutes;
        saveMessage="";
        submitted=false;
    }
    function apply() {
        if (!canApply) return false;
        submittedMinutes=selectedMinutes;
        submitted=true;
        saveMessage="";
        const accepted=theme.setOption("autoLockMinutes",submittedMinutes);
        if (!accepted) settle(false);
        else if (!saving) settle(true);
        return accepted;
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
            enabled: card.presentationActive && !!card.policy && !card.policy.busy && !card.saving && !card.submitted && card.theme.settingsWritable === true
            onActivated: if (enabled && visible) { card.selectedMinutes = currentValue; card.saveMessage = ""; }
        }
        ToolLabel {
            objectName: "autoLockDraft"
            theme: card.theme
            visible: !card.submitted && card.selectedMinutes !== card.savedMinutes
            text: qsTr("아직 저장하지 않음 · %1").arg(card.selectedMinutes===0 ? qsTr("사용 안 함") : qsTr("%1분").arg(card.selectedMinutes))
        }
        TouchButton {
            objectName: "autoLockApply"
            theme: card.theme
            Layout.fillWidth: true
            text: card.submitted ? qsTr("저장 중…") : qsTr("자동 잠금 설정 저장")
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
                if (valid && liveIntent.allowed) card.apply();
            }
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("이 설정은 화면만 잠급니다. 절전하거나 화면을 끄지 않습니다.")
        }
        ToolLabel {
            theme: card.theme
            visible: card.submitted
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
            enabled: card.presentationActive && !!card.policy && card.policy.canProbe && !card.policy.busy
            onClicked: if (enabled && visible && card.presentationActive) card.policy.refresh()
        }
    }
}
