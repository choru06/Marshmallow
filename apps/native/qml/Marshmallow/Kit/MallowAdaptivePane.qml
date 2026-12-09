import QtQuick
import "MallowPaneGeometry.js" as Geometry

Item {
    id: pane
    required property var theme
    property real breakpoint: 720
    property real navigationWidth: 252
    property real minimumNavigationWidth: 200
    property real minimumDetailWidth: 320
    property real paneGap: 12
    property bool mirroredLayout: LayoutMirroring.enabled
    property bool detailSelected: false
    // Keep the navigation slot and the editor alive in an explicit detail-only view.
    property bool detailOnly: false
    readonly property bool navigationShown: !detailOnly && (!compact || !detailSelected)
    readonly property bool detailShown: detailOnly || !compact || detailSelected
    readonly property var paneGeometry: Geometry.geometry(width, breakpoint, navigationWidth,
        minimumNavigationWidth, minimumDetailWidth, paneGap, mirroredLayout)
    readonly property bool compact: paneGeometry.compact
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    objectName: "mallowAdaptivePane"
    property alias navigation: navigationSlot.data
    property alias detail: detailSlot.data

    // Logical page changes can carry velocity. A change of coordinate
    // system (compact/wide, mirror, focus mode) cannot: an old translation
    // would be reinterpreted on the other side of a new pane.
    property bool structureReady: false
    property bool structureSettling: false
    function settleStructure() {
        if (!structureReady) return;
        structureSettling = true;
        navMotion.settle();
        detailMotion.settle();
        structureTurn.restart();
    }
    function finishStructure() {
        if (!structureSettling) return;
        // Read the final shown bindings after this turn's layout changes.
        navMotion.settle();
        detailMotion.settle();
        structureSettling = false;
    }
    onCompactChanged: settleStructure()
    onMirroredLayoutChanged: settleStructure()
    onDetailOnlyChanged: settleStructure()
    onPresentationActiveChanged: if (!presentationActive) settleStructure()
    Component.onCompleted: { structureReady = true; }
    Timer {
        id: structureTurn
        interval: 0
        onTriggered: pane.finishStructure()
    }

    MallowPageMotion {
        id: navMotion
        objectName: "adaptiveNavigationMotion"
        theme: pane.theme
        animate: pane.compact && !pane.structureSettling
        presentationActive: pane.presentationActive
        active: pane.navigationShown
    }
    MallowPageMotion {
        id: detailMotion
        objectName: "adaptiveDetailMotion"
        theme: pane.theme
        animate: pane.compact && !pane.structureSettling
        presentationActive: pane.presentationActive
        active: pane.detailShown
    }

    // Both slots retain their objects when hidden. Rotating or resizing a
    // window must not rebuild a text editor or discard an uncommitted draft.
    Item {
        anchors.fill: parent
        clip: pane.compact
        Item {
            id: navigationSlot
            objectName: "mallowNavigationSlot"
            visible: !pane.detailOnly && (pane.navigationShown || navMotion.running)
            enabled: pane.navigationShown
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            x: pane.paneGeometry.navX
            width: pane.paneGeometry.navWidth
            height: parent.height
            opacity: navMotion.opacity
            scale: navMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: pane.mirroredLayout ? -navMotion.x : navMotion.x; y: navMotion.y }
        }
        Item {
            id: detailSlot
            objectName: "mallowDetailSlot"
            visible: pane.detailShown || detailMotion.running
            enabled: pane.detailShown
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            x: pane.detailOnly ? 0 : pane.paneGeometry.detailX
            width: pane.detailOnly ? pane.width : pane.paneGeometry.detailWidth
            height: parent.height
            opacity: detailMotion.opacity
            scale: detailMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: pane.mirroredLayout ? -detailMotion.x : detailMotion.x; y: detailMotion.y }
        }
    }
}
