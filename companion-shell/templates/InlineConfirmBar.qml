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
    property bool snappingMotion: false
    property real reveal: confirming ? 1 : 0
    // Effects are independently monotone; a spatial spring may reverse.
    property real effectProgress: confirming ? 1 : 0
    readonly property real shown: Math.max(0, Math.min(1, reveal))
    readonly property real hiddenScale: 0.95
    readonly property real slide: Math.max(Design.travel, Math.min(24, 2 * motion.travel))

    // `from` is the control that asked; it gets the focus back afterwards.
    function ask(from) {
        const window = bar.Window.window;
        opener = from || (window ? window.activeFocusItem : null);
        const keyboard = !!opener && opener.visualFocus === true;
        confirming = true;
        if (timeoutMs > 0) deadline.restart();
        cancel.forceActiveFocus(keyboard ? Qt.TabFocusReason : Qt.OtherFocusReason);
    }
    function close(restoreFocus) {
        const hadFocus = cancel.activeFocus || confirm.activeFocus;
        const origin = opener;
        confirming = false;
        opener = null;
        deadline.stop();
        if ((restoreFocus || hadFocus) && origin && origin.visible && origin.enabled)
            origin.forceActiveFocus(Qt.TabFocusReason);
    }
    function cancelConfirmation() {
        if (!confirming) return;
        close(true);
        canceled();
    }
    function accept() {
        if (!confirming) return;
        close(true);
        confirmed();
    }
    onConfirmingChanged: {
        // Opened by binding instead of ask(): still land on the safe button.
        if (confirming && !cancel.activeFocus && !confirm.activeFocus)
            cancel.forceActiveFocus(Qt.OtherFocusReason);
        if (!confirming) deadline.stop();
        else if (timeoutMs > 0) deadline.restart();
    }
    Timer { id: deadline; interval: Math.max(1, bar.timeoutMs); onTriggered: bar.cancelConfirmation() }

    Keys.onEscapePressed: event => {
        if (confirming) cancelConfirmation();
        else event.accepted = false;
    }

    Layout.fillWidth: true
    implicitWidth: Math.max(actionRow.implicitWidth, confirmColumn.implicitWidth + 2 * Design.spacing[2])
    implicitHeight: actionRow.implicitHeight + (confirmBar.implicitHeight - actionRow.implicitHeight) * shown
    clip: (reveal > 0 && reveal < 1) || (motion.fade && effectProgress > 0 && effectProgress < 1)

    MotionStyle {
        id: motion
        theme: bar.theme
        channel: "controls"
        onSignatureChanged: {
            if (!confirmBar) return;
            bar.snappingMotion = true;
            bar.reveal = Qt.binding(() => bar.confirming ? 1 : 0);
            bar.effectProgress = Qt.binding(() => bar.confirming ? 1 : 0);
            bar.snappingMotion = false;
        }
    }
    Behavior on effectProgress {
        enabled: !bar.snappingMotion && motion.fade && motion.duration("fade") > 0
        NumberAnimation {
            duration: motion.duration("fade")
            easing.bezierCurve: motion.fadeCurve(bar.confirming)
        }
    }
    Behavior on reveal {
        enabled: !bar.snappingMotion && motion.spatial && motion.duration(bar.confirming ? "enter" : "exit") > 0
        NumberAnimation {
            duration: motion.duration(bar.confirming ? "enter" : "exit")
            easing.type: motion.easing(bar.confirming ? "enter" : "exit")
            easing.bezierCurve: motion.bezierCurve(bar.confirming ? "enter" : "exit")
        }
    }

    RowLayout {
        id: actionRow
        objectName: "confirmActions"
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        spacing: bar.spacing
        visible: !bar.confirming || bar.reveal < 1 || (motion.fade && bar.effectProgress < 1)
        enabled: !bar.confirming
        opacity: motion.fade ? 1 - Math.max(0, Math.min(1, bar.effectProgress)) : 1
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
        visible: bar.confirming || bar.reveal > 0 || (motion.fade && bar.effectProgress > 0)
        radius: Math.max(0, Math.min(typeof bar.theme.surfaceRoundness === "number" ? bar.theme.surfaceRoundness : bar.theme.radius,
                                     width / 2, height / 2))
        color: bar.theme.card
        opacity: motion.fade ? Math.max(0, Math.min(1, bar.effectProgress)) : 1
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
            RowLayout {
                Layout.fillWidth: true
                spacing: Design.spacing[1]
                enabled: bar.confirming
                TouchButton {
                    id: cancel
                    objectName: "confirmCancel"
                    theme: bar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: Design.touchTarget
                    curve: Design.touchTarget / 2
                    plain: true
                    text: bar.cancelText
                    onClicked: bar.cancelConfirmation()
                }
                TouchButton {
                    id: confirm
                    objectName: "confirmAccept"
                    theme: bar.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: Design.touchTarget
                    curve: Design.touchTarget / 2
                    strong: true
                    symbol: bar.confirmSymbol
                    text: bar.confirmText
                    onClicked: bar.accept()
                }
            }
        }
    }
}
