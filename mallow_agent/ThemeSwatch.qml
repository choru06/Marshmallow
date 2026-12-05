import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Color and radius sketch, not the real Marshmallow material renderer.
Rectangle {
    id: swatch
    required property string caption
    required property var theme
    implicitWidth: 156
    implicitHeight: content.implicitHeight + 24
    radius: 20
    color: theme.colorMode === "custom" ? theme.customTint : "#f1dce5"
    border.color: "#b98ea3"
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
            color: "#30242b"
            background: Rectangle { color: "#fff9fc"; radius: 6 }
            padding: 5
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 40
            radius: Math.min(20, (swatch.theme.surfaceRoundness || 24) / 2)
            color: swatch.theme.colorMode === "custom" || swatch.theme.colorMode === "accent"
                   ? swatch.theme.customAccent : "#a65c7c"
        }
        Label {
            Layout.fillWidth: true
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            horizontalAlignment: Text.AlignHCenter
            text: swatch.theme.material ? swatch.theme.material + " · "
                  + swatch.theme.surfaceRoundness + "px · 광택 " + swatch.theme.glossStrength + "%" : "색상·모서리 견본"
            color: "#30242b"
            background: Rectangle { color: "#fff9fc"; radius: 6 }
            padding: 5
        }
    }
}
