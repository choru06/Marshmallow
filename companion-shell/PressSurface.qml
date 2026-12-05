import QtQuick
import "motion.js" as Motion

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
    property real curve: theme.radius
    readonly property color foreground: strong ? theme.paper : selected && !visualPressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper
    surfaceRole: "control"
    decorative: false
    preserveContentColor: theme.highContrast === true || strong || keyboardFocus || visualPressed || baseColor.a === 0
    property bool snappingMotion: false
    readonly property color targetColor: strong ? (visualPressed ? theme.pressedStrong || theme.berry : theme.berry) : keyboardFocus || visualPressed ? theme.pressed
        : selected ? theme.tint : hovered ? theme.hover : baseColor
    MotionStyle {
        id: motion
        theme: surface.theme
        channel: "controls"
        onSignatureChanged: {
            if (!pull) return;
            surface.stopRipple();
            surface.snappingMotion = true;
            surface.pressure = Qt.binding(() => surface.targetPressure);
            surface.hoverPresence = Qt.binding(() => surface.targetHoverPresence);
            surface.color = Qt.binding(() => surface.targetColor);
            surface.snappingMotion = false;
        }
    }

    readonly property bool animatePress: motion.spatial
    readonly property bool rippleEnabled: animatePress && motion.resolved.pressRipple > 0
    property real ripplePhase: 1
    readonly property bool rippleRunning: rippleMotion.running
    readonly property var ripplePose: Motion.rippleGeometry(width, height, radius, pull.contactPosition.x,
        pull.contactPosition.y, ripplePhase, motion.resolved.pressRipple)
    function stopRipple() { if (rippleMotion) rippleMotion.stop(); ripplePhase = 1; }
    function startRipple() {
        if (!rippleEnabled || pull.suppressed || !visible || !enabled) return;
        rippleMotion.stop();
        ripplePhase = 0;
        rippleMotion.restart();
    }
    onVisualPressedChanged: if (visualPressed) startRipple()
    onRippleEnabledChanged: if (!rippleEnabled) stopRipple()
    onVisibleChanged: if (!visible) stopRipple()
    onEnabledChanged: if (!enabled) stopRipple()
    NumberAnimation {
        id: rippleMotion
        target: surface
        property: "ripplePhase"
        from: 0
        to: 1
        duration: Math.max(1, motion.duration("release"))
        easing.type: Easing.Linear
    }
    readonly property real targetPressure: animatePress && visualPressed ? 1 : 0
    readonly property real targetHoverPresence: animatePress && hovered && !visualPressed ? 1 : 0
    property real pressure: targetPressure
    property real hoverPresence: targetHoverPresence
    readonly property real effectivePressure: !animatePress || pull.suppressed ? 0 : pressure
    readonly property string responseMode: ["squish", "lift", "tilt"].includes(theme.pressResponse) ? theme.pressResponse : "classic"
    // A response chooses the shape; the motion recipe supplies its timing and
    // amount. Keeping one deformation prevents stacking two squash effects.
    readonly property real responseAmount: animatePress && !pull.suppressed
        ? Math.min(1.5, motion.stretch / 0.035) : 0
    readonly property real responsePressure: Math.max(0, Math.min(1, effectivePressure))
    readonly property real responseHover: Math.max(0, Math.min(1, hoverPresence))
    readonly property real responseScaleX: responseMode === "squish"
        ? 1 + responseAmount * (0.035 * responsePressure + 0.006 * responseHover)
        : responseMode === "lift" ? 1 + responseAmount * (0.012 * responseHover - 0.014 * responsePressure)
        : responseMode === "classic" && animatePress ? 1 + effectivePressure * motion.stretch * 0.30 : 1
    readonly property real responseScaleY: responseMode === "squish"
        ? 1 + responseAmount * (-0.065 * responsePressure + 0.006 * responseHover)
        : responseMode === "classic" && animatePress ? 1 - effectivePressure * motion.stretch : responseScaleX
    readonly property real responseRotation: responseMode === "tilt"
        ? responseAmount * (0.7 * responseHover - 1.5 * responsePressure) : 0
    readonly property real responseLift: responseMode === "lift"
        ? -responseAmount * (2 * responseHover + 0.9 * responsePressure) : 0
    readonly property real pressDepth: animatePress ? effectivePressure * motion.pressDepth : 0
    readonly property real offsetScale: 6 / Math.max(6, Math.hypot(pull.offset.x, pressDepth + pull.offset.y + responseLift))
    readonly property real contentOffsetX: animatePress ? pull.offset.x * offsetScale : 0
    readonly property real contentOffset: animatePress ? (pressDepth + pull.offset.y + responseLift) * offsetScale : 0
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
    // Press and hover change colour quickly on the way in and ease back out.
    Behavior on color {
        enabled: motion.enabled && !surface.snappingMotion
        ColorAnimation { id: colorAnimation; duration: motion.duration(surface.visualPressed ? "press" : "fade") }
    }
    PointerPull {
        id: pull
        objectName: "pressPointerPull"
        control: surface.parent
        theme: surface.theme
        pressed: surface.pressed
        onSuppressedChanged: if (suppressed) surface.stopRipple()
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
        id: pressureBehavior
        enabled: surface.animatePress && !surface.snappingMotion
        NumberAnimation {
            id: pressureAnimation
            duration: motion.duration(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.type: motion.easing(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.bezierCurve: motion.bezierCurve(pressureBehavior.targetValue > 0 ? "press" : "release")
            easing.overshoot: motion.overshoot
        }
    }
    Behavior on hoverPresence {
        enabled: surface.animatePress && !surface.snappingMotion
        NumberAnimation {
            duration: motion.duration(surface.hovered ? "press" : "release")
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
