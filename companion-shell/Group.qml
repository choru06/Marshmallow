import QtQuick
import QtQuick.Layouts

// Rows that belong together share one quiet card and are separated by a hairline.
MaterialSurface {
    id: group
    surfaceRole: "panel"
    default property alias rows: column.data
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight
    radius: Math.min(typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : 16, 24)
    decorative: false
    color: theme.card
    ColumnLayout {
        id: column
        anchors.fill: parent
        spacing: 0
    }
}
