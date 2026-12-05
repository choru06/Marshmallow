import QtQuick
import QtQuick.Layouts

Item {
    id: pane
    required property var theme
    property real breakpoint: 720
    property real navigationWidth: 252
    property bool detailSelected: false
    readonly property bool compact: width < breakpoint
    property alias navigation: navigationSlot.data
    property alias detail: detailSlot.data

    // Both slots retain their objects when hidden. Rotating or resizing a
    // window must not rebuild a text editor or discard an uncommitted draft.
    RowLayout {
        anchors.fill: parent
        spacing: 12
        Item {
            id: navigationSlot
            visible: !pane.compact || !pane.detailSelected
            Layout.fillHeight: true
            Layout.fillWidth: pane.compact
            Layout.preferredWidth: pane.navigationWidth
        }
        Item {
            id: detailSlot
            visible: !pane.compact || pane.detailSelected
            Layout.fillHeight: true
            Layout.fillWidth: true
            Layout.minimumWidth: 0
        }
    }
}
