import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Color and radius sketch, not the real Marshmallow material renderer.
Rectangle {
    id: swatch
    required property string caption
    required property var theme
    required property var baseTheme
    implicitWidth: 156
    implicitHeight: content.implicitHeight + 24
    radius: baseTheme.radius
    color: theme.colorMode === "custom" ? theme.customTint : baseTheme.tint
    border.color: baseTheme.accent
    ColumnLayout {
        id: content
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        anchors.margins: 12
        spacing: 8
        Label {
            Layout.fillWidth: true
            text: swatch.caption
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            color: swatch.baseTheme.ink
            background: Rectangle { color: swatch.baseTheme.view; radius: Math.min(6, swatch.baseTheme.radius) }
            padding: 5
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 40
            radius: Math.min(20, (swatch.theme.surfaceRoundness || 24) / 2)
            color: swatch.theme.colorMode === "custom" || swatch.theme.colorMode === "accent"
                   ? swatch.theme.customAccent : swatch.baseTheme.accent
        }
        Label {
            Layout.fillWidth: true
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            text: swatch.theme.material ? swatch.theme.material + " · "
                  + swatch.theme.surfaceRoundness + "px · 광택 " + swatch.theme.glossStrength + "%" : "색상·모서리 견본"
            color: swatch.baseTheme.ink
            background: Rectangle { color: swatch.baseTheme.view; radius: Math.min(6, swatch.baseTheme.radius) }
            padding: 5
        }
    }
}
