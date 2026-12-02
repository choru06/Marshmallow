import QtQuick
import QtQuick.Layouts

// Rows that belong together share one quiet card and are separated by a hairline.
Rectangle {
    id: group
    required property var theme
    default property alias rows: column.data
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight
    radius: theme.radius
    color: theme.card
    ColumnLayout {
        id: column
        anchors.fill: parent
        spacing: 0
    }
}
