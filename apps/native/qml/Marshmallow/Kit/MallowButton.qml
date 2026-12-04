import QtQuick
import QtQuick.Controls

Button {
    id: control
    required property var theme
    property bool primary: false
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + 24)
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + 16)
    padding: 12
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    font.pixelSize: theme.body
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.primary && control.enabled ? control.theme.onAccent : control.theme.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        opacity: control.enabled ? 1 : 0.75
    }
    background: Rectangle {
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        color: control.primary && control.enabled ? control.theme.accent
              : control.down || control.hovered || control.checked ? control.theme.tint : control.theme.card
        border.width: control.visualFocus ? 2 : 0
        border.color: control.primary ? control.theme.onAccent : control.theme.accent
        // Only paint moves; the real input area never changes.
        scale: control.down && !control.theme.reducedMotion ? 0.97 : 1
        Behavior on scale {
            enabled: !control.theme.reducedMotion
            NumberAnimation {
                duration: control.down ? control.theme.pressMs : control.theme.releaseMs
                easing.type: Easing.OutCubic
            }
        }
    }
}
