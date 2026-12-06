// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design

// What a screen shows when it has nothing yet: the mascot, one line in 해요체
// and one button that fixes it. The mascot lands first, then the line and the
// button rise into place. Not for errors or destructive confirmations.
//
//     EmptyStateCard {
//         theme: page.theme
//         message: "아직 메모가 없어요"
//         actionText: "새 메모"
//         onAction: page.newMemo()
//     }
Item {
    id: empty
    required property var theme
    // One line, 해요체.
    property string message: ""
    // 1-3 words. Empty leaves the button out.
    property string actionText: ""
    property string actionSymbol: ""
    // "calm", "sleep" or "happy".
    property string mood: "calm"
    // false draws no card, for a screen that is already one surface.
    property bool framed: true
    property int padding: Design.spacing[4]
    property bool animateEntry: true
    readonly property alias actionButton: recover
    signal action()

    property real reveal: 1
    property real effectProgress: 1
    readonly property real shown: Math.max(0, Math.min(1, effectProgress))
    // The line and the button trail the mascot a little.
    readonly property real trailing: Math.max(0, Math.min(1.2, reveal * 1.35 - 0.35))
    readonly property real trailingEffect: Math.max(0, Math.min(1, effectProgress * 1.35 - 0.35))
    property bool motionReady: false
    readonly property real travel: Math.min(Design.travel, motion.travel)

    Layout.fillWidth: true
    implicitWidth: column.implicitWidth + 2 * padding
    implicitHeight: column.implicitHeight + 2 * padding
    Accessible.role: Accessible.Grouping
    Accessible.name: message

    MotionStyle {
        id: motion
        theme: empty.theme
        channel: "controls"
        onSignatureChanged: if (empty.motionReady) empty.settle()
    }
    function settle() {
        entry.stop();
        fadeEntry.stop();
        reveal = 1;
        effectProgress = 1;
    }
    function playEntry() {
        settle();
        if (!animateEntry || !visible) return;
        if (motion.spatial && motion.duration("enter") > 0) {
            reveal = 0;
            entry.restart();
        }
        if (motion.fade && motion.duration("fade") > 0) {
            effectProgress = 0;
            fadeEntry.restart();
        }
    }
    NumberAnimation {
        id: entry
        target: empty
        property: "reveal"
        from: 0
        to: 1
        duration: motion.duration("enter")
        easing.type: motion.easing("enter")
        easing.bezierCurve: motion.bezierCurve("enter")
    }
    NumberAnimation {
        id: fadeEntry
        target: empty
        property: "effectProgress"
        from: 0
        to: 1
        duration: motion.duration("fade")
        easing.bezierCurve: motion.fadeCurve(true)
    }
    Component.onCompleted: {
        motionReady = true;
        playEntry();
    }
    // Each time the screen becomes empty the guide arrives again.
    onVisibleChanged: if (motionReady) playEntry()

    MaterialSurface {
        anchors.fill: parent
        visible: empty.framed
        theme: empty.theme
        surfaceRole: "panel"
        decorative: false
        color: empty.theme.card
        radius: Math.max(0, Math.min(typeof empty.theme.surfaceRoundness === "number" ? empty.theme.surfaceRoundness : empty.theme.radius,
                                     width / 2, height / 2))
    }
    ColumnLayout {
        id: column
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: empty.padding
        spacing: Design.spacing[2]

        Mascot {
            objectName: "emptyMascot"
            theme: empty.theme
            mood: empty.mood
            presentationActive: empty.visible
            Layout.alignment: Qt.AlignHCenter
            opacity: motion.fade ? empty.shown : 1
            transform: [
                Scale {
                    origin.x: 38
                    origin.y: 60
                    xScale: motion.spatial ? 0.9 + 0.1 * empty.reveal : 1
                    yScale: xScale
                },
                Translate { y: motion.spatial ? -(1 - empty.reveal) * empty.travel : 0 }
            ]
        }
        Text {
            objectName: "emptyMessage"
            Layout.fillWidth: true
            visible: text !== ""
            text: empty.message
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            color: empty.theme.ink
            font.family: empty.theme.fontFamily
            font.variableAxes: empty.theme.fontAxes(Font.Normal)
            font.pixelSize: empty.theme.typeScale.body
            opacity: motion.fade ? empty.trailingEffect : 1
            transform: Translate { y: motion.spatial ? (1 - empty.trailing) * empty.travel : 0 }
            Accessible.ignored: true
        }
        TouchButton {
            id: recover
            objectName: "emptyAction"
            theme: empty.theme
            visible: empty.actionText !== ""
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Design.spacing[0]
            baseHeight: Design.touchTarget
            curve: Design.touchTarget / 2
            strong: true
            symbol: empty.actionSymbol
            text: empty.actionText
            opacity: !enabled ? 0.48 : motion.fade ? empty.trailingEffect : 1
            transform: [
                Scale {
                    origin.x: recover.width / 2
                    origin.y: recover.height / 2
                    xScale: motion.spatial ? 0.96 + 0.04 * empty.trailing : 1
                    yScale: xScale
                },
                Translate { y: motion.spatial ? (1 - empty.trailing) * empty.travel * 1.5 : 0 }
            ]
            onClicked: empty.action()
        }
    }
}
