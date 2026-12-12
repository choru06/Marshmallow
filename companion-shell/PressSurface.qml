import QtQuick
import "ThemeCatalog.js" as Catalog
import "motion.js" as Motion
import "PointerPullLogic.js" as PullLogic

MaterialSurface {
    id: surface
    property bool pressed: false
    readonly property bool pullActive: pull.activeMotion
    readonly property bool visualPressed: pressed || pull.tracking
    property bool hovered: false
    property bool selected: false
    property bool keyboardFocus: false
    property bool filled: true
    property bool strong: false
    // Only surfaces that float above the page cast a shadow. Controls inside a sheet stay flat.
    property bool raised: false
    property real curve: Catalog.controlRadius(theme)
    readonly property color foreground: strong ? theme.paper : selected && !visualPressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper
    surfaceRole: "control"
    decorative: false
    preserveContentColor: theme.highContrast === true || strong || keyboardFocus || visualPressed || baseColor.a === 0
    property bool snappingMotion: false
    readonly property bool paintActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool decorativeFeedbackAllowed: paintActive
        && theme.highContrast !== true && theme.reduceTransparency !== true
        && (theme.effectiveGraphicsQuality || theme.graphicsQuality) !== "simple"
    // Stop the actual property writers, not just the visible output. A hidden
    // or disabled face cannot resume a half-finished release on its return.
    function snapPresentation() {
        if (!pull) return;
        stopRipple();
        snappingMotion = true;
        pressure = Qt.binding(() => surface.paintActive ? surface.targetPressure : 0);
        hoverPhase = Qt.binding(() => surface.animatePress ? surface.targetHoverPresence : 0);
        color = Qt.binding(() => surface.targetColor);
        snappingMotion = false;
    }
    onPaintActiveChanged: if (!paintActive) snapPresentation()
    readonly property color targetColor: strong ? (visualPressed ? theme.pressedStrong || theme.berry : theme.berry) : keyboardFocus || visualPressed ? theme.pressed
        : selected ? theme.tint : hovered ? theme.hover : baseColor
    readonly property alias motion: pull.controlMotion
    readonly property alias motionSignature: pull.motionSignature
    onMotionSignatureChanged: snapPresentation()

    readonly property bool animatePress: motion.spatial && paintActive
    onAnimatePressChanged: if (!animatePress) snapPresentation()
    readonly property real rippleStrength: motion.resolved?.pressRipple ?? 0
    readonly property bool rippleEnabled: animatePress && decorativeFeedbackAllowed && rippleStrength > 0
    property real ripplePhase: 1
    readonly property bool rippleRunning: rippleMotion.running
    // The contact/contour envelope does not depend on animation phase. Qt
    // reuses it for the entire ripple unless geometry or contact changes.
    readonly property var rippleEnvelope: rippleStrength > 0
        ? Motion.rippleEnvelope(width, height, radius, pull.contactPosition.x, pull.contactPosition.y) : null
    readonly property var ripplePose: rippleEnvelope
        ? Motion.rippleFromEnvelope(rippleEnvelope, ripplePhase, rippleStrength)
        : ({x: 0, y: 0, radius: 0, opacity: 0})
    function stopRipple() { if (rippleMotion) rippleMotion.stop(); ripplePhase = 1; }
    function startRipple() {
        if (!rippleEnabled || pull.suppressed || !visible || !enabled) return;
        rippleMotion.stop();
        ripplePhase = 0;
        rippleMotion.restart();
    }
    onVisualPressedChanged: if (visualPressed) startRipple()
    onRippleEnabledChanged: if (!rippleEnabled) stopRipple()
    NumberAnimation {
        id: rippleMotion
        target: surface
        property: "ripplePhase"
        from: 0
        to: 1
        duration: Math.max(1, motion.times.release)
        easing.type: Easing.Linear
    }
    readonly property real targetPressure: animatePress && visualPressed ? 1 : 0
    readonly property real targetHoverPresence: animatePress && hovered && !visualPressed ? 1 : 0
    property real pressure: targetPressure
    property real hoverPhase: targetHoverPresence
    readonly property real hoverPresence: animatePress ? hoverPhase : 0
    readonly property real effectivePressure: !animatePress || pull.suppressed ? 0 : pressure
    readonly property string responseMode: ["squish", "lift", "tilt"].includes(theme.pressResponse) ? theme.pressResponse : "classic"
    // A response chooses the shape; the motion recipe supplies its timing and
    // amount. Keeping one deformation prevents stacking two squash effects.
    readonly property real responseAmount: animatePress && !pull.suppressed
        ? Math.min(1.5, motion.stretch / 0.035) : 0
    readonly property real responsePressure: Math.max(0, Math.min(1, effectivePressure))
    readonly property real responseHover: Math.max(0, Math.min(1, hoverPresence))
    readonly property var responsePose: Motion.pressResponsePose(responseMode,
        animatePress && !pull.suppressed ? motion.stretch : 0, effectivePressure, responseHover)
    readonly property real responseScaleX: responsePose.scaleX
    readonly property real responseScaleY: responsePose.scaleY
    readonly property real responseRotation: responsePose.rotation
    readonly property real responseLift: responsePose.lift
    readonly property real pressDepth: animatePress ? effectivePressure * motion.pressDepth : 0
    readonly property real offsetScale: 6 / Math.max(6, Math.hypot(pull.offset.x, pressDepth + pull.offset.y + responseLift))
    readonly property real contentOffsetX: animatePress ? pull.offset.x * offsetScale : 0
    readonly property real contentOffset: animatePress ? (pressDepth + pull.offset.y + responseLift) * offsetScale : 0
    // The same pressure clock that squashes the face also changes its lighting.
    // A lifted edge catches light; a compressed edge becomes a soft inner lip.
    // Keep semantic fills, plain controls, reduced motion and low-power modes exact.
    // A cancelled pointer suppresses that contact, not later mouse hover.
    // After motion is re-enabled a fresh hover must work without a click.
    readonly property bool tactileRimAllowed: animatePress && decorativeFeedbackAllowed
        && (!pull.suppressed || (hovered && !visualPressed))
        && width >= 8 && height >= 8 && !strong && !selected && !keyboardFocus
        && baseColor.a === 1 && color.a === 1
    readonly property real rimPress: tactileRimAllowed ? responsePressure : 0
    readonly property real rimLift: tactileRimAllowed
        ? Math.max(responseHover, Math.max(0, Math.min(1, -effectivePressure * 2))) * (1 - rimPress) : 0
    readonly property real rimGloss: effectiveGloss
    readonly property real rimTexture: effectiveTexture
    // Reuse the normalized contact frozen by PointerPull. The release uses
    // the same location until the shared pressure reaches rest. Keyboard and
    // synthetic presses use its centred fallback.
    readonly property var rimPose: PullLogic.contactRimPose(pull.contactPosition.x,
        pull.contactPosition.y, rimPress, rimLift, rimGloss, rimTexture)
    function rimTone(lightWeight, shadeWeight) {
        const light = theme.isDark ? theme.ink : theme.paper;
        const shade = theme.isDark ? theme.paper : theme.ink;
        const a = lightWeight + shadeWeight;
        if (a <= 0) return "transparent";
        return Qt.rgba((light.r * lightWeight + shade.r * shadeWeight) / a,
                       (light.g * lightWeight + shade.g * shadeWeight) / a,
                       (light.b * lightWeight + shade.b * shadeWeight) / a,
                       Math.min(1, a));
    }
    radius: Math.max(0, Math.min(curve, width / 2, height / 2))
    border.width: theme.highContrast ? 2 : 0
    border.color: theme.stroke || theme.berry
    antialiasing: true
    color: targetColor
    // Only the painted surface deforms. The parent owns the fixed input plane;
    // callers use the translation outputs to keep their text aligned.
    transform: [
        Translate { x: surface.contentOffsetX; y: surface.contentOffset },
        Scale {
            origin.x: surface.width / 2; origin.y: surface.height / 2
            xScale: surface.responseScaleX; yScale: surface.responseScaleY
        },
        Rotation {
            origin.x: surface.width / 2; origin.y: surface.height / 2
            angle: surface.responseRotation
        }
    ]
    // Keep all three Behavior animations anonymous so Qt can defer their
    // construction until the corresponding value actually changes.
    Behavior on color {
        enabled: motion.enabled && surface.paintActive && !surface.snappingMotion
        ColorAnimation { duration: surface.visualPressed ? motion.times.press : motion.times.fade }
    }
    PointerPull {
        id: pull
        objectName: "pressPointerPull"
        control: surface.parent
        theme: surface.theme
        pressed: surface.pressed
        onSuppressedChanged: if (suppressed) surface.stopRipple()
    }
    // Quiet craft edge: a 1px ink hairline plus a 1px top specular rim, drawn as
    // children so border.width, colour and the tactile-rim contract stay intact.
    // Strong, selected and fully transparent (plain) faces keep their own look.
    readonly property bool quietEdge: !strong && !selected && baseColor.a > 0 && width >= 8 && height >= 8
    Rectangle {
        objectName: "pressHairline"
        anchors.fill: parent
        radius: surface.radius
        color: "transparent"
        antialiasing: true
        enabled: false
        Accessible.ignored: true
        visible: surface.quietEdge && surface.theme.highContrast !== true
        border.width: 1
        border.color: Qt.rgba(surface.theme.ink.r, surface.theme.ink.g, surface.theme.ink.b,
                              surface.hovered || surface.visualPressed ? 0.18 : 0.10)
    }
    Rectangle {
        objectName: "pressSpecularRim"
        anchors.top: parent.top
        anchors.topMargin: 1
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.leftMargin: Math.max(2, surface.radius * 0.7)
        anchors.rightMargin: anchors.leftMargin
        height: 1
        enabled: false
        Accessible.ignored: true
        visible: surface.quietEdge && surface.theme.highContrast !== true
                 && surface.theme.reduceTransparency !== true && width > 4
        color: surface.theme.isDark ? Qt.rgba(1, 1, 1, 0.14) : Qt.rgba(1, 1, 1, 0.68)
    }
    // A native rounded gradient, not a Canvas, layer capture or separate
    // animation. Only the outer six logical pixels change; the label's
    // background remains the existing state colour. It follows the painted
    // face through the same transform, never the fixed input plane.
    Rectangle {
        id: tactileRim
        objectName: "pressTactileRim"
        anchors.fill: parent
        anchors.margins: 1
        radius: Math.max(0, surface.radius - 1)
        antialiasing: true
        enabled: false
        Accessible.ignored: true
        visible: (surface.rimPress > 0.005 || surface.rimLift > 0.005)
                 && (surface.rimGloss > 0 || surface.rimTexture > 0)
        readonly property real edgeFraction: Math.min(0.16, 6 / Math.max(1, height))
        // Instantiate the colour stops synchronously on the first painted
        // frame. Most buttons never receive a contact while on screen.
        gradient: verticalGradient.item
    }
    Loader {
        id: verticalGradient
        active: tactileRim.visible
        sourceComponent: Gradient {
            GradientStop {
                position: 0
                color: surface.rimTone(surface.rimPose.topLight, surface.rimPose.topShade)
            }
            GradientStop { position: tactileRim.edgeFraction; color: "transparent" }
            GradientStop { position: 1 - tactileRim.edgeFraction; color: "transparent" }
            GradientStop {
                position: 1
                color: surface.rimTone(surface.rimPose.bottomLight, surface.rimPose.bottomShade)
            }
        }
    }
    // Cross-axis diffuse rim: same rounded boundary, transparent centre.
    // The second gradient is invisible at rest and for centred contacts.
    // No layer capture, Canvas repaint, pointer handler or animation.
    Rectangle {
        id: sideRim
        objectName: "pressContactRim"
        anchors.fill: tactileRim
        radius: tactileRim.radius
        antialiasing: true
        enabled: false
        Accessible.ignored: true
        visible: tactileRim.visible && Math.max(surface.rimPose.leftLight,
            surface.rimPose.leftShade, surface.rimPose.rightLight, surface.rimPose.rightShade) > 0.002
        readonly property real edgeFraction: Math.min(0.16, 6 / Math.max(1, width))
        gradient: horizontalGradient.item
    }
    Loader {
        id: horizontalGradient
        active: sideRim.visible
        sourceComponent: Gradient {
            orientation: Gradient.Horizontal
            GradientStop {
                position: 0
                color: surface.rimTone(surface.rimPose.leftLight, surface.rimPose.leftShade)
            }
            GradientStop { position: sideRim.edgeFraction; color: "transparent" }
            GradientStop { position: 1 - sideRim.edgeFraction; color: "transparent" }
            GradientStop {
                position: 1
                color: surface.rimTone(surface.rimPose.rightLight, surface.rimPose.rightShade)
            }
        }
    }
    Rectangle {
        objectName: "pressRippleRing"
        visible: surface.rippleEnabled && surface.rippleRunning && surface.ripplePose.radius > 0
        x: surface.ripplePose.x - width / 2
        y: surface.ripplePose.y - height / 2
        width: 2 * surface.ripplePose.radius
        height: width
        radius: width / 2
        color: "transparent"
        border.width: Math.min(2, width / 2)
        border.color: surface.theme.pressRippleColor || surface.foreground
        opacity: surface.ripplePose.opacity
    }
    Behavior on pressure {
        enabled: surface.animatePress && !surface.snappingMotion
        NumberAnimation {
            duration: surface.targetPressure > 0 ? motion.times.press : motion.times.release
            easing.type: motion.easing(surface.targetPressure > 0 ? "press" : "release")
            easing.bezierCurve: motion.bezierCurve(surface.targetPressure > 0 ? "press" : "release")
            easing.overshoot: motion.overshoot
        }
    }
    Behavior on hoverPhase {
        enabled: surface.animatePress && !surface.snappingMotion
        NumberAnimation {
            duration: surface.hovered ? motion.times.press : motion.times.release
            easing.type: motion.easing(surface.hovered ? "press" : "release")
            easing.bezierCurve: motion.bezierCurve(surface.hovered ? "press" : "release")
        }
    }
    Loader {
        anchors.fill: parent
        active: surface.raised
        z: -1
        sourceComponent: SurfaceShadow {
            theme: surface.theme
            dark: surface.theme.isDark === true
            cornerRadius: surface.radius
            depth: surface.animatePress ? 0.55 - 0.30 * surface.effectivePressure : surface.visualPressed ? 0.25 : 0.55
        }
    }
    Rectangle {
        objectName: "pressFocusRing"
        visible: surface.keyboardFocus
        anchors.fill: parent
        // An inset contrasting ring stays visible on an emphasized action even
        // when its parent clips at the button edge. Quiet controls use an outer ring.
        anchors.margins: surface.strong ? 3 : -3
        radius: surface.strong ? Math.max(0, surface.radius - 3) : surface.radius + 3
        color: "transparent"
        border.width: surface.theme.highContrast ? 3 : 2
        border.color: surface.strong ? surface.theme.paper : surface.theme.berry
    }
}
