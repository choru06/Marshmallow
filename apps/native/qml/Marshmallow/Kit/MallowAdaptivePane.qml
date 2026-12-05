import QtQuick

Item {
    id: pane
    required property var theme
    property real breakpoint: 720
    property real navigationWidth: 252
    property bool detailSelected: false
    readonly property bool compact: width < breakpoint
    property alias navigation: navigationSlot.data
    property alias detail: detailSlot.data

    MallowPageMotion {
        id: navMotion
        objectName: "adaptiveNavigationMotion"
        theme: pane.theme
        animate: pane.compact
        active: !pane.compact || !pane.detailSelected
    }
    MallowPageMotion {
        id: detailMotion
        objectName: "adaptiveDetailMotion"
        theme: pane.theme
        animate: pane.compact
        active: !pane.compact || pane.detailSelected
    }

    // Both slots retain their objects when hidden. Rotating or resizing a
    // window must not rebuild a text editor or discard an uncommitted draft.
    Item {
        anchors.fill: parent
        clip: pane.compact
        Item {
            id: navigationSlot
            visible: !pane.compact || !pane.detailSelected || navMotion.running
            enabled: !pane.compact || !pane.detailSelected
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            width: pane.compact ? parent.width : Math.min(pane.navigationWidth, parent.width)
            height: parent.height
            opacity: navMotion.opacity
            scale: navMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: navMotion.x; y: navMotion.y }
        }
        Item {
            id: detailSlot
            visible: !pane.compact || pane.detailSelected || detailMotion.running
            enabled: !pane.compact || pane.detailSelected
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            x: pane.compact ? 0 : navigationSlot.width + 12
            width: Math.max(0, parent.width - x)
            height: parent.height
            opacity: detailMotion.opacity
            scale: detailMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: detailMotion.x; y: detailMotion.y }
        }
    }
}
