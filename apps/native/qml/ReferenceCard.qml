import QtQuick
import Marshmallow.Kit 1.0

Rectangle {
    id: card
    required property var theme
    required property var row
    required property Item canvas
    required property real zoom
    required property bool selected
    required property bool editable
    signal picked()
    signal moved(int worldX, int worldY)
    signal dragChanged(bool active)
    property real offsetX: 0
    property real offsetY: 0
    x: row.x * zoom + offsetX
    y: row.y * zoom + offsetY
    width: row.size * zoom
    height: width
    z: selected ? 1 : 0
    color: theme.card
    border.width: selected ? 2 : 1
    border.color: selected ? theme.accent : theme.tint
    radius: Math.min(8, width / 8)
    clip: true
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: row.name + (row.groupName ? " · " + row.groupName : "")
    Accessible.onPressAction: if (editable) picked()
    Keys.onReturnPressed: if (editable) picked()
    Keys.onSpacePressed: if (editable) picked()

    Image {
        anchors.fill: parent
        anchors.margins: 3
        anchors.bottomMargin: caption.visible ? caption.height + 3 : 3
        source: card.row.source
        fillMode: Image.PreserveAspectFit
        cache: false
    }
    Rectangle {
        id: caption
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: Math.min(parent.height, 24)
        color: card.theme.card
        visible: card.width >= 90
        Text {
            anchors.fill: parent
            anchors.margins: 3
            text: card.row.name + (card.row.groupName ? " · " + card.row.groupName : "")
            textFormat: Text.PlainText
            color: card.theme.ink
            font.pixelSize: card.theme.caption
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
    }
    MouseArea {
        anchors.fill: parent
        preventStealing: true
        enabled: card.editable
        property real startX: 0
        property real startY: 0
        onPressed: mouse => {
            const point = mapToItem(card.canvas, mouse.x, mouse.y)
            startX = point.x
            startY = point.y
            card.forceActiveFocus()
            card.picked()
            card.dragChanged(true)
        }
        onPositionChanged: mouse => {
            if (!pressed) return
            const point = mapToItem(card.canvas, mouse.x, mouse.y)
            card.offsetX = Math.max(-card.row.x * card.zoom, Math.min((4096-card.row.size-card.row.x)*card.zoom, point.x-startX))
            card.offsetY = Math.max(-card.row.y * card.zoom, Math.min((4096-card.row.size-card.row.y)*card.zoom, point.y-startY))
        }
        onReleased: {
            const nextX = Math.round(card.row.x + card.offsetX/card.zoom)
            const nextY = Math.round(card.row.y + card.offsetY/card.zoom)
            const changed = nextX !== card.row.x || nextY !== card.row.y
            card.offsetX = 0
            card.offsetY = 0
            card.dragChanged(false)
            if (changed) card.moved(nextX, nextY)
        }
        onCanceled: {
            card.offsetX = 0
            card.offsetY = 0
            card.dragChanged(false)
        }
    }
}
