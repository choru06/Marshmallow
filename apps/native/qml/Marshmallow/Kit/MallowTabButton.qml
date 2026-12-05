import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "MallowKeys.js" as Activation

TabButton {
    id: control
    required property var theme
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + leftPadding + rightPadding)
    padding: 8
    Layout.minimumWidth: theme.target
    Layout.minimumHeight: theme.target
    focusPolicy: Qt.StrongFocus
    Keys.onPressed: event => Activation.activate(control, event)
    Keys.onReleased: event => Activation.release(event)
    font.pixelSize: theme.body
    MallowPressMotion {
        id: pressMotion
        theme: control.theme
        pressed: control.down
    }
    readonly property real paintedScaleX: pressMotion.scaleX
    readonly property real paintedScaleY: pressMotion.scaleY
    readonly property real paintedRotation: pressMotion.rotation
    readonly property real paintedY: pressMotion.y
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.down && control.enabled ? (control.checked ? (control.theme.onPressedStrong || control.theme.onAccent) : (control.theme.onPressed || control.theme.ink))
            : control.checked ? control.theme.onAccent : control.theme.ink
        transform: Translate { y: pressMotion.y }
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        id: face
        color: control.down && control.enabled ? (control.checked ? (control.theme.pressedStrong || control.theme.accent) : (control.theme.pressed || control.theme.tint))
            : control.checked ? control.theme.accent : control.hovered ? control.theme.tint : control.theme.card
        transform: [
            Translate { y: pressMotion.y },
            Scale { origin.x: face.width / 2; origin.y: face.height / 2
                    xScale: pressMotion.scaleX; yScale: pressMotion.scaleY },
            Rotation { origin.x: face.width / 2; origin.y: face.height / 2; angle: pressMotion.rotation }
        ]
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.down && control.enabled ? (control.checked ? (control.theme.onPressedStrong || control.theme.onAccent) : (control.theme.onPressed || control.theme.ink))
            : control.checked ? control.theme.onAccent : control.theme.accent
    }
}
