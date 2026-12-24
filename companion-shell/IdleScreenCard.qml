// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "standalone/IdleScreenLogic.js" as Logic

// Idle dim and screen-off times for 전원 연결 and 배터리 (essentials row 09).
// Each choice is saved at once: a reversible display preference, unlike the
// auto-lock security policy beside it, whose time is only shown in the order.
Group {
    id: card
    // standalone/IdleScreenState.qml, or null outside the Marshmallow compositor.
    property var policy: null
    property string unavailableReason: qsTr("마시멜로 컴포지터 세션에서만 사용할 수 있습니다. 다른 세션은 그 환경의 절전 설정을 따릅니다.")
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool saving: theme.optionsSaving === true
    readonly property bool canEdit: presentationActive && !!policy && !saving && pendingKey === ""
        && theme.settingsWritable === true
    readonly property bool offSupported: !!policy && policy.outputPowerAvailable === true
    readonly property int lockMinutes: policy ? policy.lockMinutes : 0
    readonly property var choices: Logic.choices.map(minutes => ({id: minutes, label: Logic.label(minutes)}))
    readonly property string currentSource: policy ? policy.profile.source : "ac"
    property string pendingKey: ""
    property int pendingValue: 0
    property string saveMessage: ""

    function stored(from, stage) {
        // Read the property itself so the binding follows the saved value.
        const value = theme[Logic.keys[from][stage]];
        return Logic.valid(value) ? value : Logic.defaults[from][stage];
    }
    function choose(from, stage, value) {
        if (!canEdit || !Logic.keys[from] || !Logic.valid(value)) return false;
        const key = Logic.keys[from][stage];
        if (!key) return false;
        if (theme[key] === value) return true;
        pendingKey = key;
        pendingValue = value;
        saveMessage = "";
        const accepted = theme.setOption(key, value);
        if (!accepted) settle(false);
        else if (!saving) settle(true);
        return accepted;
    }
    function settle(accepted) {
        if (pendingKey === "") return;
        const ok = accepted && theme[pendingKey] === pendingValue;
        pendingKey = "";
        saveMessage = ok || !presentationActive ? "" : qsTr("저장하지 못했습니다. 현재 저장된 설정을 확인하세요.");
    }
    Connections {
        target: card.theme
        function onOptionsSaved(snapshot) {
            if (card.pendingKey === "") return;
            if (snapshot && snapshot[card.pendingKey] === card.pendingValue) card.settle(true);
            else if (!card.saving) card.settle(false);
        }
        function onOptionsSaveFailed() { card.settle(false); }
    }
    onPresentationActiveChanged: if (!presentationActive) saveMessage = ""

    component SourceSection: ColumnLayout {
        id: section
        // Inline components do not see the card's ids.
        required property var owner
        required property string source
        required property string title
        readonly property int dim: section.owner.stored(source, "dim")
        readonly property int off: section.owner.stored(source, "off")
        readonly property var plan: Logic.schedule(dim, off, section.owner.lockMinutes, section.owner.offSupported)
        Layout.fillWidth: true
        spacing: 8
        ToolLabel {
            theme: section.owner.theme
            heading: true
            text: section.owner.policy && section.owner.currentSource === section.source
                ? qsTr("%1 · 지금 사용 중").arg(section.title) : section.title
        }
        ToolChoice {
            objectName: "idleDim_" + section.source
            theme: section.owner.theme
            label: qsTr("%1일 때 화면 어둡게").arg(section.title)
            model: section.owner.choices
            currentIndex: Math.max(0, section.owner.choices.findIndex(row => row.id === section.dim))
            enabled: section.owner.canEdit
            onActivated: if (enabled && visible) section.owner.choose(section.source, "dim", currentValue)
        }
        ToolChoice {
            objectName: "idleOff_" + section.source
            theme: section.owner.theme
            visible: section.owner.offSupported
            label: qsTr("%1일 때 화면 끄기").arg(section.title)
            model: section.owner.choices
            currentIndex: Math.max(0, section.owner.choices.findIndex(row => row.id === section.off))
            enabled: section.owner.canEdit
            onActivated: if (enabled && visible) section.owner.choose(section.source, "off", currentValue)
        }
        ToolLabel {
            objectName: "idleOrder_" + section.source
            theme: section.owner.theme
            text: Logic.summary(section.plan)
        }
        Repeater {
            model: Logic.notes(section.plan)
            ToolLabel {
                required property string modelData
                theme: section.owner.theme
                text: modelData
            }
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 12
        ToolLabel {
            theme: card.theme
            heading: true
            text: qsTr("사용하지 않을 때 화면")
        }
        ToolLabel {
            objectName: "idleScreenStatus"
            theme: card.theme
            text: !card.policy ? card.unavailableReason
                : !card.policy.available ? qsTr("유휴 감지를 사용할 수 없어 화면을 어둡게 하거나 끄지 않습니다.")
                : card.policy.inhibited ? qsTr("화면 켜 두기 중에는 어둡게 하거나 끄지 않습니다.")
                : card.policy.screenOff ? qsTr("화면이 꺼져 있습니다.")
                : card.policy.veiled ? qsTr("화면을 어둡게 했습니다. 아무 입력이나 하면 돌아옵니다.")
                : qsTr("지금 기준: %1").arg(card.policy.summary)
        }
        SourceSection {
            owner: card
            visible: !!card.policy
            source: "ac"
            title: qsTr("전원 연결")
        }
        SourceSection {
            owner: card
            visible: !!card.policy
            source: "battery"
            title: qsTr("배터리")
        }
        ToolLabel {
            objectName: "idleOffReason"
            theme: card.theme
            visible: !!card.policy && !card.offSupported
            text: qsTr("이 화면 구성에서는 화면 끄기를 쓸 수 없습니다. 컴포지터가 디스플레이 전원 제어를 제공하지 않아 어둡게만 합니다.")
        }
        ToolLabel {
            theme: card.theme
            visible: !!card.policy
            text: qsTr("영상 재생처럼 화면을 켜 두라고 요청한 앱이 있으면 기다립니다. 발표할 때는 ‘화면 켜 두기’를 켜세요. 고른 시간이 지나면 저절로 풀립니다.")
        }
        ToolLabel {
            theme: card.theme
            visible: card.pendingKey !== ""
            text: qsTr("설정을 저장하는 중…")
        }
        ToolLabel {
            objectName: "idleScreenSaveMessage"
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
}
