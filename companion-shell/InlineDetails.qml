// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// Shared, compact explanatory disclosure. Keep the header and its input
// plane fixed; the text owns a separate spatial and effects presentation.
ColumnLayout {
    id: details
    required property var theme
    required property string name
    required property string body
    property string about: ""
    property bool open: false
    readonly property alias transition: pose
    Layout.fillWidth: true
    spacing: 4
    MotionStyle { id: motion; theme: details.theme; channel: "controls" }
    MotionTransition {
        id: pose
        visible: false
        style: motion
        shown: details.open
        animateOnCompleted: false
        entryX: 0
        exitX: 0
        entryY: motion.spatial ? -Math.min(8, motion.travel) : 0
        exitY: entryY
        entryScale: motion.spatial ? 0.96 : 1
        exitScale: entryScale
    }
    TouchButton {
        objectName: details.name + "Toggle"
        theme: details.theme
        plain: true
        text: details.open ? "자세히 닫기" : "자세히"
        label: details.about + " " + text
        Accessible.description: details.body
        Accessible.checkable: true
        Accessible.checked: details.open
        onClicked: details.open = !details.open
    }
    Item {
        id: slot
        objectName: details.name + "Reveal"
        readonly property real progress: motion.spatial
            ? Math.max(0, Math.min(1, pose.reveal)) : details.open ? 1 : 0
        Layout.fillWidth: true
        implicitHeight: caption.implicitHeight * progress
        visible: details.open || (motion.spatial && pose.running && progress > 0)
        enabled: details.open
        clip: progress < 1
        Text {
            id: caption
            objectName: details.name
            width: slot.width
            text: details.body
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: details.theme.secondary
            font.family: details.theme.fontFamily
            font.variableAxes: details.theme.fontAxes(Font.Normal)
            font.pixelSize: details.theme.typeScale.caption + 1
            Accessible.ignored: !details.open
            opacity: pose.fadeAmount
            transformOrigin: Item.Top
            scale: motion.spatial ? pose.poseScale : 1
            transform: Translate { y: motion.spatial ? pose.poseY : 0 }
        }
    }
}
