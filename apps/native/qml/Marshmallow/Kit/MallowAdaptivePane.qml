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
    readonly property var paneGeometry: Geometry.geometry(width, breakpoint, navigationWidth,
        minimumNavigationWidth, minimumDetailWidth, paneGap, mirroredLayout)
    readonly property bool compact: paneGeometry.compact
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    objectName: "mallowAdaptivePane"
    property alias navigation: navigationSlot.data
    property alias detail: detailSlot.data

    MallowPageMotion {
        id: navMotion
        objectName: "adaptiveNavigationMotion"
        theme: pane.theme
        animate: pane.compact && pane.presentationActive
        active: !pane.compact || !pane.detailSelected
    }
    MallowPageMotion {
        id: detailMotion
        objectName: "adaptiveDetailMotion"
        theme: pane.theme
        animate: pane.compact && pane.presentationActive
        active: !pane.compact || pane.detailSelected
    }

    // Both slots retain their objects when hidden. Rotating or resizing a
    // window must not rebuild a text editor or discard an uncommitted draft.
    Item {
        anchors.fill: parent
        clip: pane.compact
        Item {
            id: navigationSlot
            objectName: "mallowNavigationSlot"
            visible: !pane.compact || !pane.detailSelected || navMotion.running
            enabled: !pane.compact || !pane.detailSelected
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
            visible: !pane.compact || pane.detailSelected || detailMotion.running
            enabled: !pane.compact || pane.detailSelected
            Accessible.ignored: !enabled
            z: enabled ? 1 : 0
            x: pane.paneGeometry.detailX
            width: pane.paneGeometry.detailWidth
            height: parent.height
            opacity: detailMotion.opacity
            scale: detailMotion.scale
            transformOrigin: Item.Top
            transform: Translate { x: pane.mirroredLayout ? -detailMotion.x : detailMotion.x; y: detailMotion.y }
        }
    }
}
