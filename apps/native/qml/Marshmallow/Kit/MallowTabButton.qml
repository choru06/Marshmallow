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
    Layout.minimumHeight: implicitHeight
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Keys.onPressed: event => Activation.activate(control, event)
    Keys.onReleased: event => Activation.release(event)
    font.pixelSize: theme.body
    readonly property color contentInk: !enabled ? theme.muted
        : down ? (checked ? (theme.onPressedStrong || theme.onAccent) : (theme.onPressed || theme.ink))
        : checked ? theme.onAccent : theme.ink
    MallowPressMotion {
        id: pressMotion
        theme: control.theme
        pressed: control.down
        active: control.enabled && control.visible
            && control.Window.visibility !== Window.Hidden && control.Window.visibility !== Window.Minimized
        tactile: !control.checked && !control.visualFocus
        hovered: control.hovered
    }
    readonly property real paintedScaleX: pressMotion.scaleX
    readonly property real paintedScaleY: pressMotion.scaleY
    readonly property real paintedRotation: pressMotion.rotation
    readonly property real paintedY: pressMotion.y
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.contentInk
        transform: Translate { y: pressMotion.y }
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: Rectangle {
        id: face
        color: !control.enabled ? (control.checked ? control.theme.tint : control.theme.card)
            : control.down ? (control.checked ? (control.theme.pressedStrong || control.theme.accent) : (control.theme.pressed || control.theme.tint))
            : control.checked ? control.theme.accent : control.hovered ? control.theme.tint : control.theme.card
        transform: [
            Translate { y: pressMotion.y },
            Scale { origin.x: face.width / 2; origin.y: face.height / 2
                    xScale: pressMotion.scaleX; yScale: pressMotion.scaleY },
            Rotation { origin.x: face.width / 2; origin.y: face.height / 2; angle: pressMotion.rotation }
        ]
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        // Preserve the selected marker even when the tab cannot be activated.
        border.width: control.visualFocus ? 2 : !control.enabled && control.checked ? 1 : 0
        border.color: !control.enabled ? control.theme.muted : control.down ? control.contentInk
            : control.checked ? control.theme.onAccent : control.theme.accent
        MallowTactileRim {
            theme: control.theme
            motion: pressMotion
            corner: parent.radius
        }
    }
}
