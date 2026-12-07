import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: panel
    required property var theme
    required property var rows
    required property real total
    required property var formatBytes
    readonly property var segments: rows.slice(0, 8)
    readonly property real remaining: Math.max(0, total-segments.reduce((s, r) => s+r.allocated, 0))
    readonly property var shades: [theme.accent, theme.ink, theme.muted, theme.tint]
    spacing: 4
    MallowLabel {
        theme: panel.theme
        text: qsTr("할당량 비중 · 상위 8개와 기타")
        Layout.fillWidth: true
    }
    Rectangle {
        id: bar
        Layout.fillWidth: true
        Layout.preferredHeight: 28
        color: panel.theme.view
        radius: 6
        clip: true
        Accessible.role: Accessible.StaticText
        Accessible.name: qsTr("상위 항목과 기타의 할당량 비중: %1").arg(panel.segments.map(r => r.name + " " + (panel.total > 0 ? r.allocated / panel.total * 100 : 0).toFixed(1) + "%").join(", "))
        Row {
            anchors.fill: parent
            Repeater {
                model: panel.total > 0 ? panel.segments : []
                Rectangle {
                    required property var modelData
                    required property int index
                    width: bar.width * modelData.allocated / panel.total
                    height: bar.height
                    color: panel.shades[index % panel.shades.length]
                    opacity: index >= 4 ? 0.65 : 1
                    Text {
                        anchors.centerIn: parent
                        visible: parent.width >= 24
                        text: String(parent.index + 1)
                        color: parent.index % panel.shades.length === 0 ? panel.theme.onAccent : parent.index % panel.shades.length === 1 ? panel.theme.window : panel.theme.ink
                        font.pixelSize: panel.theme.caption
                        font.bold: true
                    }
                }
            }
            Rectangle {
                width: panel.total > 0 ? bar.width * panel.remaining / panel.total : 0
                height: bar.height
                color: panel.theme.card
                border.color: panel.theme.tint
            }
        }
    }
    MallowLabel {
        theme: panel.theme
        Layout.fillWidth: true
        text: panel.total > 0 ? qsTr("기타 %1 · %2%").arg(panel.formatBytes(panel.remaining)).arg((panel.remaining/panel.total*100).toFixed(1))
            : qsTr("할당량이 0이거나 아직 결과가 없습니다.")
    }
}
