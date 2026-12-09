// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design

// Asks before a destructive action in the same place, without a dialog. The
// normal action row sinks and shrinks while a short message with "취소" and a
// strong confirm button rises over it, on one clock. Keyboard focus lands on
// "취소", Esc backs out, and focus returns to the button that asked.
//
//     InlineConfirmBar {
//         id: reset
//         theme: page.theme
//         message: "모양을 처음으로 되돌립니다. 메모와 할 일은 그대로입니다."
//         confirmText: "초기화"
//         onConfirmed: page.theme.resetLook()
//         TouchButton { theme: page.theme; text: "초기화"; onClicked: reset.ask(this) }
//     }
Item {
    id: bar
    required property var theme
    // The normal action row.
    default property alias actions: actionRow.data
    // What happens and what it affects, in one or two short sentences.
    property string message: ""
    // 1-2 words naming the action itself ("초기화", "로그아웃"), not "확인".
    property string confirmText: "확인"
    property string cancelText: "취소"
    property string confirmSymbol: ""
    property bool confirming: false
    // Backs out by itself after this long; 0 waits for an answer.
    property int timeoutMs: 0
    property int spacing: Design.spacing[1]
    readonly property bool hasActions: actionRow.children.length > 0
    readonly property alias cancelButton: cancel
    readonly property alias confirmButton: confirm
    signal confirmed()
    signal canceled()

    property var opener: null
    // Optional stable control to receive focus if the original action has
    // disappeared or become disabled. Never use it to steal unrelated focus.
    property Item focusFallback: null
    property bool ready: false
    property int confirmationEpoch: 0
    readonly property bool available: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    onAvailableChanged: if (ready && !available && confirming) cancelConfirmation(false)
    // The displayed wording is part of the approval contract. A changed
    // message or action label requires a new explicit request, even if the
    // caller forgot to invalidate its own target snapshot.
    onMessageChanged: invalidateWording()
    onConfirmTextChanged: invalidateWording()
    function invalidateWording() {
        if (ready && confirming) cancelConfirmation(false);
    }
    Component.onCompleted: {
        ready = true;
        if (confirming) syncConfirmation();
    }
    function syncConfirmation() {
        if (!ready) return;
        if (!confirming) { deadline.stop(); opener = null; return; }
        if (!available) { cancelConfirmation(false); return; }
        confirmationEpoch = confirmationEpoch === 2147483647 ? 0 : confirmationEpoch + 1;
        if (!cancel.activeFocus && !confirm.activeFocus) {
            const keyboard = !!opener && opener.visualFocus === true;
            cancel.forceActiveFocus(keyboard ? Qt.TabFocusReason : Qt.OtherFocusReason);
        }
        if (timeoutMs > 0) deadline.restart();
    }
    readonly property alias transition: exchange
    readonly property real reveal: exchange.progress
    readonly property real effectProgress: exchange.effect
    readonly property real shown: reveal
    readonly property real hiddenScale: 0.95
    readonly property real slide: Math.max(Design.travel, Math.min(24, 2 * motion.travel))

    // `from` is the control that asked; it gets the focus back afterwards.
    function ask(from) {
        // A second activation is not a new confirmation or a longer deadline.
        if (!ready || !available || confirming) return false;
        const window = bar.Window.window;
        opener = from || (window ? window.activeFocusItem : null);
        confirming = true;
        return true;
    }
    function close(restoreFocus) {
        const wasAvailable = available;
        const hadFocus = cancel.activeFocus || confirm.activeFocus;
        const origin = opener;
        confirming = false;
        opener = null;
        deadline.stop();
        if (!wasAvailable || !(restoreFocus || hadFocus)) return;
        const target = origin && origin.visible && origin.enabled ? origin : focusFallback;
        if (target && target.visible && target.enabled)
            target.forceActiveFocus(Qt.TabFocusReason);
    }
    function cancelConfirmation(restoreFocus) {
        if (!confirming) return false;
        close(restoreFocus !== false);
        canceled();
        return true;
    }
    function accept() {
        if (!confirming || !available) return false;
        close(true);
        confirmed();
        return true;
    }
    onConfirmingChanged: syncConfirmation()
    Timer { id: deadline; interval: Math.max(1, bar.timeoutMs); onTriggered: bar.cancelConfirmation() }

    Keys.onEscapePressed: event => {
        if (confirming) cancelConfirmation();
        else event.accepted = false;
    }

    Layout.fillWidth: true
    implicitWidth: Math.max(actionRow.implicitWidth, confirmColumn.implicitWidth + 2 * Design.spacing[2])
    implicitHeight: actionRow.implicitHeight + (confirmBar.implicitHeight - actionRow.implicitHeight) * shown
    clip: exchange.clipping

    MotionStyle { id: motion; theme: bar.theme; channel: "controls" }
    ConfirmationMotion {
        id: exchange
        objectName: "inlineConfirmationTransition"
        style: motion
        shown: bar.confirming
        presentationActive: bar.available
    }

    RowLayout {
        id: actionRow
        objectName: "confirmActions"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: bar.spacing
        visible: exchange.normalVisible
        Accessible.ignored: bar.confirming
        enabled: !bar.confirming
        opacity: motion.fade ? 1 - exchange.effect : 1
        transform: [
            Scale {
                origin.x: actionRow.width / 2
                origin.y: actionRow.height
                xScale: motion.spatial ? 1 - bar.reveal * (1 - bar.hiddenScale) : 1
                yScale: xScale
            },
            Translate { y: motion.spatial ? bar.reveal * bar.slide : 0 }
        ]
    }

    Rectangle {
        id: confirmBar
        objectName: "confirmBar"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        implicitHeight: confirmColumn.implicitHeight + 2 * Design.spacing[2]
        height: implicitHeight
        visible: exchange.confirmationVisible
        enabled: bar.confirming
        Accessible.ignored: !bar.confirming
        radius: Math.max(0, Math.min(typeof bar.theme.surfaceRoundness === "number" ? bar.theme.surfaceRoundness : bar.theme.radius,
                                     width / 2, height / 2))
        color: bar.theme.card
        opacity: motion.fade ? exchange.effect : 1
        Accessible.role: Accessible.AlertMessage
        Accessible.name: bar.message
        transform: [
            Scale {
                origin.x: confirmBar.width / 2
                origin.y: confirmBar.height
                xScale: motion.spatial ? 1 - (1 - bar.reveal) * (1 - bar.hiddenScale) : 1
                yScale: xScale
            },
            Translate { y: motion.spatial ? (1 - bar.reveal) * Math.max(bar.slide, confirmBar.height * 0.6) : 0 }
        ]
        ColumnLayout {
            id: confirmColumn
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: Design.spacing[2]
            spacing: Design.spacing[1]
            Text {
                objectName: "confirmMessage"
                Layout.fillWidth: true
                visible: text !== ""
                text: bar.message
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: bar.theme.ink
                font.family: bar.theme.fontFamily
                font.variableAxes: bar.theme.fontAxes(Font.Normal)
                font.pixelSize: bar.theme.typeScale.control
                Accessible.ignored: true
            }
            GridLayout {
                id: actionGrid
                objectName: "confirmationActionGrid"
                Layout.fillWidth: true
                columnSpacing: Design.spacing[1]
                rowSpacing: Design.spacing[1]
                columns: width >= cancel.implicitWidth + confirm.implicitWidth + columnSpacing ? 2 : 1
                enabled: bar.confirming
                TouchButton {
                    id: cancel
                    objectName: "confirmCancel"
                    theme: bar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: implicitWidth
                    baseHeight: Design.touchTarget
                    curve: Design.touchTarget / 2
                    plain: true
                    text: bar.cancelText
                    property int pressedEpoch: -1
                    onPressed: pressedEpoch = bar.confirmationEpoch
                    onClicked: {
                        const valid = pressedEpoch < 0 || pressedEpoch === bar.confirmationEpoch;
                        pressedEpoch = -1;
                        if (valid) bar.cancelConfirmation();
                    }
                }
                TouchButton {
                    id: confirm
                    objectName: "confirmAccept"
                    theme: bar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: implicitWidth
                    baseHeight: Design.touchTarget
                    curve: Design.touchTarget / 2
                    strong: true
                    symbol: bar.confirmSymbol
                    text: bar.confirmText
                    property int pressedEpoch: -1
                    onPressed: pressedEpoch = bar.confirmationEpoch
                    onClicked: {
                        const valid = pressedEpoch < 0 || pressedEpoch === bar.confirmationEpoch;
                        pressedEpoch = -1;
                        if (valid) bar.accept();
                    }
                }
            }
        }
    }
}
