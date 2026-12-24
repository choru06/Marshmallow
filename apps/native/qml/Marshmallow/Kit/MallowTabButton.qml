import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../../../../companion-shell/ThemeCatalog.js" as Catalog
import "../../../../../companion-shell/mallow-kit/SemanticKeys.js" as Activation

TabButton {
    id: control
    required property var theme
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + topPadding + bottomPadding)
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + leftPadding + rightPadding)
    readonly property var owningBar: TabBar.tabBar
    // A layout may still explicitly override width. For the shared TabBar,
    // preserve every natural label and let Qt own overflow scrolling.
    width: owningBar && owningBar.widthPlan && TabBar.index >= 0
        && TabBar.index < owningBar.widthPlan.widths.length
        ? owningBar.widthPlan.widths[TabBar.index] : implicitWidth
    padding: 8
    Layout.minimumWidth: theme.target
    Layout.minimumHeight: implicitHeight
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    Keys.onPressed: event => Activation.buttonPress(event, control.enabled, () => control.click())
    Keys.onReleased: event => Activation.buttonRelease(event)
    font.pixelSize: theme.body
    readonly property color contentInk: !enabled ? theme.muted
        : down ? (checked ? (theme.onPressedStrong || theme.onAccent) : (theme.onPressed || theme.ink))
        : checked ? theme.onAccent : theme.ink
    MallowPressMotion {
        id: pressMotion
        theme: control.theme
        hostControl: control
        contactHandler: contactObserver
        pressed: control.down
        active: control.enabled && control.visible
            && control.Window.visibility !== Window.Hidden && control.Window.visibility !== Window.Minimized
        tactile: !control.checked && !control.visualFocus
        hovered: control.hovered
    }
    // Observe only a passive grab; Qt retains click and keyboard ownership.
    PointHandler {
        id: contactObserver
        target: null
        enabled: pressMotion.rimAllowed
        acceptedButtons: Qt.LeftButton
        onGrabChanged: (transition, point) => {
            if (transition === PointerDevice.GrabPassive) {
                const local = control.mapFromItem(null, point.scenePosition.x, point.scenePosition.y)
                pressMotion.recordContact(local.x, local.y)
            } else if (transition === PointerDevice.CancelGrabPassive) pressMotion.resetContact()
        }
        onCanceled: pressMotion.resetContact()
    }
    readonly property real paintedScaleX: pressMotion.scaleX
    readonly property real paintedScaleY: pressMotion.scaleY
    readonly property real paintedRotation: pressMotion.rotation
    readonly property real paintedY: pressMotion.y
    // A committed choice has a shape as well as an accent colour. The
    // shallow seal follows the existing pressure clock; it never delays
    // checked state or moves the tab's input rectangle.
    function sealPose(width, height, padding, pressure, spatial) {
        const w = Number.isFinite(width) ? Math.max(0, width) : 0;
        const h = Number.isFinite(height) ? Math.max(0, height) : 0;
        const p = Number.isFinite(padding) ? Math.max(0, padding) : 0;
        const depth = spatial && Number.isFinite(pressure) ? Math.max(0, Math.min(1, pressure)) : 0;
        const thickness = Math.min(3, Math.max(0, p - 4), h / 4);
        const span = Math.min(Math.max(0, w - 16), 24 + 6 * depth);
        return {width: span, height: thickness, x: (w - span) / 2,
                y: Math.max(0, h - 4 - thickness)};
    }
    readonly property var selectionSeal: sealPose(width, height, bottomPadding,
        pressMotion.progress, pressMotion.spatial && enabled && !theme.highContrast)
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.contentInk
        transform: Translate { y: pressMotion.y }
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    background: MallowMaterialSurface {
        id: face
        theme: control.theme
        surfaceRole: "control"
        material: control.theme.controlMaterial || "milk"
        effectOpacity: control.theme.controlFxOpacity || 0
        // A tab belongs to the control material role, not the card role.
        // Selection, focus, hover and press are semantic marks, not ornament.
        decorative: false
        preserveContentColor: !control.enabled || control.checked || control.down || control.hovered || control.visualFocus
        color: !control.enabled ? (control.checked ? control.theme.tint : control.theme.card)
            : control.down ? (control.checked ? (control.theme.pressedStrong || control.theme.accent) : (control.theme.pressed || control.theme.tint))
            : control.checked ? control.theme.accent : control.hovered ? control.theme.tint
            : (control.theme.controlSurface || control.theme.card)
        transform: [
            Translate { y: pressMotion.y },
            Scale { origin.x: face.width / 2; origin.y: face.height / 2
                    xScale: pressMotion.scaleX; yScale: pressMotion.scaleY },
            Rotation { origin.x: face.width / 2; origin.y: face.height / 2; angle: pressMotion.rotation }
        ]
        radius: Catalog.controlFaceRadius(control.theme, width, height)
        // Preserve the selected marker even when the tab cannot be activated.
        border.width: control.visualFocus || (!control.enabled && control.checked)
            ? Catalog.controlStroke(control.theme.spacing, control.visualFocus) : 0
        border.color: !control.enabled ? control.theme.muted : control.down ? control.contentInk
            : control.checked ? control.theme.onAccent : control.theme.accent
        MallowTactileRim {
            theme: control.theme
            motion: pressMotion
            corner: parent.radius
        }
        // Raised-glass top rim on the active tab.
        Rectangle {
            objectName: "mallowTabSpecular"
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(0, parent.width - 2 * Math.max(2, parent.radius * 0.7))
            height: 1
            color: control.theme.dark === true ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.5)
            visible: control.checked && control.enabled && !control.down
                && control.theme.reduceTransparency !== true && control.theme.highContrast !== true
            enabled: false
            Accessible.ignored: true
        }
        Rectangle {
            objectName: "mallowTabSeal"
            x: control.selectionSeal.x
            y: control.selectionSeal.y
            width: control.selectionSeal.width
            height: control.selectionSeal.height
            radius: height / 2
            // Same contrast-checked foreground as the label. A disabled
            // selected tab remains distinguishable from other disabled tabs.
            color: control.contentInk
            // The filled active tab already marks selection; the bar stays in
            // the tree (state contract) but is not painted.
            opacity: 0
            visible: control.checked && width >= 4 && height >= 2
            enabled: false
            Accessible.ignored: true
        }
    }
}
