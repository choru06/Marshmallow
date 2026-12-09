import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "MallowKeys.js" as Activation

Button {
    id: control
    required property var theme
    property bool primary: false
    readonly property color restingInk: !enabled ? theme.muted : primary ? theme.onAccent : checked ? theme.accent : theme.ink
    readonly property color pressedInk: primary ? (theme.onPressedStrong || theme.onAccent) : (theme.onPressed || theme.ink)
    // Custom contentItem delegates must use the same semantic state colors.
    readonly property color contentInk: down && enabled ? pressedInk : restingInk
    readonly property color secondaryContentInk: enabled && (primary || down) ? contentInk : theme.muted
    MallowPressMotion {
        id: pressMotion
        theme: control.theme
        hostControl: control
        contactHandler: contactObserver
        pressed: control.down
        active: control.enabled && control.visible
            && control.Window.visibility !== Window.Hidden && control.Window.visibility !== Window.Minimized
        tactile: !control.primary && !control.checked && !control.visualFocus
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
    readonly property bool motionSpatial: pressMotion.spatial
    readonly property real paintedScaleX: pressMotion.scaleX
    readonly property real paintedScaleY: pressMotion.scaleY
    readonly property real paintedRotation: pressMotion.rotation
    readonly property real paintedScale: paintedScaleY
    readonly property real paintedY: pressMotion.y
    // Honor actual padding, including application-specific asymmetric values.
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + leftPadding + rightPadding)
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + topPadding + bottomPadding)
    padding: 12
    Layout.minimumWidth: theme.target
    Layout.minimumHeight: implicitHeight
    focusPolicy: Qt.StrongFocus
    Keys.onPressed: event => Activation.activate(control, event)
    Keys.onReleased: event => Activation.release(event)
    hoverEnabled: true
    font.pixelSize: theme.body
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.contentInk
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        // Use the contrast-checked muted token, not composited opacity.
        transform: Translate { y: control.paintedY }
    }
    background: MallowMaterialSurface {
        id: paintedBackground
        theme: control.theme
        surfaceRole: "control"
        material: control.theme.controlMaterial || "milk"
        effectOpacity: control.theme.controlFxOpacity || 0
        // Do not alter semantic accent/hover/focus/disabled backgrounds.
        preserveContentColor: control.primary || !control.enabled || control.down || control.hovered || control.checked || control.visualFocus
        decorative: false
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        color: !control.enabled ? (control.theme.controlSurface || control.theme.card)
              : control.down
              ? (control.primary ? (control.theme.pressedStrong || control.theme.accent) : (control.theme.pressed || control.theme.tint))
              : control.primary && control.enabled ? control.theme.accent
              : control.hovered || control.checked ? control.theme.tint : (control.theme.controlSurface || control.theme.card)
        // A checked button stays distinguishable from a transient hover.
        // Strong actions use an inset outline for hover without changing fill.
        border.width: control.visualFocus ? 2
            : control.checked || (control.enabled && control.primary && control.hovered && !control.down) ? 1 : 0
        border.color: !control.enabled ? control.theme.muted
            : control.down ? control.pressedInk
            : control.primary ? control.theme.onAccent : control.theme.accent
        // Only paint moves; the real input area never changes.
        transform: [
            Translate { y: control.paintedY },
            Scale { origin.x: paintedBackground.width / 2; origin.y: paintedBackground.height / 2
                    xScale: control.paintedScaleX; yScale: control.paintedScaleY },
            Rotation { origin.x: paintedBackground.width / 2; origin.y: paintedBackground.height / 2
                       angle: control.paintedRotation }
        ]
        MallowTactileRim {
            theme: control.theme
            motion: pressMotion
            corner: parent.radius
        }
    }
}
