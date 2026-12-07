import QtQuick

Item {
    id: pane
    required property var theme
    property real breakpoint: 720
    property real navigationWidth: 252
    property bool detailSelected: false
    // Explicit detail-only mode keeps both slots instantiated.
    property bool detailOnly: false
    readonly property bool navigationShown: !detailOnly && (!compact || !detailSelected)
    readonly property bool detailShown: detailOnly || !compact || detailSelected
    readonly property bool compact: width < breakpoint
    property alias navigation: navigationSlot.data
    property alias detail: detailSlot.data

    MallowPageMotion {
        id: navMotion
        objectName: "adaptiveNavigationMotion"
        theme: pane.theme
        animate: pane.compact
        active: pane.navigationShown
    }
    MallowPageMotion {
        id: detailMotion
        objectName: "adaptiveDetailMotion"
        theme: pane.theme
        animate: pane.compact
        active: pane.detailShown
    }

    // Both slots retain their objects when hidden. Rotating or resizing a
    // window must not rebuild a text editor or discard an uncommitted draft.
    Item {
        anchors.fill: parent
        clip: pane.compact
        Item {
            id: navigationSlot
            visible: !pane.detailOnly && (pane.navigationShown || navMotion.running)
            enabled: pane.navigationShown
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
            visible: pane.detailShown || detailMotion.running
            enabled: pane.detailShown
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            x: pane.compact || pane.detailOnly ? 0 : navigationSlot.width + 12
            width: Math.max(0, parent.width - x)
            height: parent.height
            opacity: detailMotion.opacity
            scale: detailMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: detailMotion.x; y: detailMotion.y }
        }
    }
}
