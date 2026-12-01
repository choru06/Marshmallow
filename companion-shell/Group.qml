import QtQuick
import QtQuick.Layouts

// Rows that belong together share one quiet card and are separated by a hairline.
Rectangle {
    id: group
    required property var theme
    default property alias rows: column.data
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight
    radius: 16
    color: theme.card
    ColumnLayout {
        id: column
        anchors.fill: parent
        spacing: 0
    }
}
