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
    DisclosureMotion {
        id: pose
        style: motion
        shown: details.open
        presentationActive: details.visible && details.enabled
            && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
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
        readonly property real progress: pose.progress
        Layout.fillWidth: true
        implicitHeight: caption.implicitHeight * progress
        visible: pose.paintVisible
        enabled: details.open
        Accessible.ignored: !details.open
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
            opacity: pose.paintOpacity
            transformOrigin: Item.Top
            scale: pose.paintScale
            transform: Translate { y: pose.paintY }
        }
    }
}
