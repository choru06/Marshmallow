// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design
import "../EmptyStateLogic.js" as Empty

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
    // A containing page can supply the single entry clock; only decorative
    // pixels consume this pose. The action never moves with that clock.
    property bool externalPose: false
    property real externalReveal: 1
    property real externalEffect: 1
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property var compact: Empty.layout(width, padding, actionText !== "" ? Design.touchTarget : 0)
    readonly property var pose: Empty.safePose(externalPose ? externalReveal : reveal,
        externalPose ? externalEffect : effectProgress, motion.spatial && presentationActive,
        motion.fade && presentationActive, travel, compact.padding,
        recover.visible ? column.spacing + recover.Layout.topMargin : compact.padding)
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
    // Natural width must not depend on a width-constrained child layout.
    implicitWidth: Math.max(76, message !== "" ? messageLabel.implicitWidth : 0,
        actionText !== "" ? recover.implicitWidth : 0) + 2 * padding
    implicitHeight: column.implicitHeight + 2 * compact.padding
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
        if (!animateEntry || externalPose || !presentationActive) return;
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
    onPresentationActiveChanged: if (motionReady) playEntry()
    onExternalPoseChanged: if (motionReady) settle()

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
        anchors.margins: empty.compact.padding
        spacing: Design.spacing[2]

        Mascot {
            id: illustration
            objectName: "emptyMascot"
            theme: empty.theme
            mood: empty.mood
            presentationActive: empty.presentationActive
            Layout.alignment: Qt.AlignHCenter
            Layout.minimumWidth: 0
            Layout.preferredWidth: empty.compact.mascotWidth
            Layout.maximumWidth: empty.compact.mascotWidth
            Layout.minimumHeight: 0
            Layout.preferredHeight: empty.compact.mascotHeight
            Layout.maximumHeight: empty.compact.mascotHeight
            opacity: empty.pose.mascotOpacity
            transform: [
                Scale {
                    origin.x: illustration.width / 2
                    origin.y: illustration.height
                    xScale: empty.pose.mascotScale
                    yScale: xScale
                },
                Translate { y: empty.pose.mascotY }
            ]
        }
        Text {
            id: messageLabel
            objectName: "emptyMessage"
            Layout.fillWidth: true
            visible: text !== ""
            text: empty.message
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            // The message must remain readable at large text scales;
            // the page's reading viewport handles vertical overflow.
            color: empty.theme.ink
            font.family: empty.theme.fontFamily
            font.variableAxes: empty.theme.fontAxes(Font.Normal)
            font.pixelSize: empty.theme.typeScale.body
            opacity: empty.pose.messageOpacity
            transform: Translate { y: empty.pose.messageY }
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
            animateAvailability: false
            symbol: empty.actionSymbol
            text: empty.actionText
            // Keep a visible, fixed 48px action while mascot and text arrive.
            Layout.maximumWidth: Math.max(Design.touchTarget, column.width)
            onClicked: if (empty.presentationActive && visible && enabled) empty.action()
        }
    }
}
