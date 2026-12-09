pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

// A coordinate map, not a second board: no processes, timer, private text,
// media or widget delegates are instantiated for this preview.
ColumnLayout {
    id: map
    required property var theme
    required property var report
    Layout.fillWidth: true
    spacing: 8

    Rectangle {
        id: frame
        objectName: "widgetLayoutMap"
        Layout.fillWidth: true
        Layout.preferredHeight: 176
        color: map.theme.card
        radius: Math.max(4,Math.min(18,map.theme.radius))
        border.width: 1
        border.color: map.theme.stroke
        Accessible.ignored: true
        readonly property real factor: map.report && map.report.width > 0 && map.report.height > 0
            ? Math.max(0,Math.min((width-16)/map.report.width,(height-16)/map.report.height)) : 0
        Item {
            id: area
            anchors.centerIn: parent
            width: map.report ? map.report.width * frame.factor : 0
            height: map.report ? map.report.height * frame.factor : 0
            clip: true
            Rectangle {
                anchors.fill: parent
                color: map.theme.paper
                border.width: 1
                border.color: map.theme.stroke
            }
            Repeater {
                model: map.report ? map.report.cards : []
                Rectangle {
                    required property var modelData
                    required property int index
                    objectName: "widgetMap_" + modelData.id
                    x: modelData.x * frame.factor
                    y: modelData.y * frame.factor
                    width: modelData.width * frame.factor
                    height: modelData.height * frame.factor
                    radius: Math.min(5,height/4)
                    color: map.theme.tint
                    border.color: map.theme.berry
                    border.width: 1
                    Text {
                        anchors.centerIn: parent
                        visible: parent.width >= 16 && parent.height >= 14
                        text: parent.index + 1
                        textFormat: Text.PlainText
                        font.family: map.theme.fontFamily
                        font.pixelSize: 11
                        color: map.theme.ink
                    }
                }
            }
        }
    }
    Text {
        objectName: "widgetLayoutMapLegend"
        Layout.fillWidth: true
        text: map.report && map.report.cards.length
            ? map.report.cards.map((card,index) => (index+1) + ". " + map.theme.widgetName(card.id)).join(" · ")
            : "표시된 카드 없음"
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: map.theme.fontFamily
        font.pixelSize: map.theme.typeScale.caption+1
        color: map.theme.secondary
    }
}
