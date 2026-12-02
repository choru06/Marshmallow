import QtQuick
import "design.js" as Design

MaterialSurface {
    id: surface
    property bool pressed: false
    property bool hovered: false
    property bool selected: false
    property bool keyboardFocus: false
    property bool filled: true
    property bool strong: false
    // Only surfaces that float above the page cast a shadow. Controls inside a sheet stay flat.
    property bool raised: false
    property real curve: theme.radius
    readonly property color foreground: strong ? theme.paper : selected && !pressed && !keyboardFocus ? theme.berry : theme.ink
    property color baseColor: filled ? theme.card : theme.paper
    surfaceRole: "control"
    decorative: false
    preserveContentColor: strong || keyboardFocus || pressed || baseColor.a === 0

    readonly property bool animatePress: theme.motionEnabled && theme.animationsEnabled !== false
        && theme.reducedMotion !== true && theme.motionStrength > 0 && theme.travel > 0
    // Only interaction changes animate these values. Changing a recipe, motion
    // strength or response style changes the derived shape without a tween.
    property real pressure: pressed ? 1 : 0
    property real hoverPresence: hovered && !pressed ? 1 : 0
    readonly property real effectivePressure: !animatePress || pull.suppressed ? 0 : pressure
    readonly property string responseMode: ["squish", "lift", "tilt"].includes(theme.pressResponse) ? theme.pressResponse : "classic"
    readonly property real responseAmount: animatePress && !pull.suppressed
        ? Math.min(1.5, theme.motionStrength) * Math.min(1, theme.travel / 12) : 0
    readonly property real responsePressure: Math.max(0, Math.min(1, effectivePressure))
    readonly property real responseHover: Math.max(0, Math.min(1, hoverPresence))
    readonly property real responseScaleX: responseMode === "squish"
        ? 1 + responseAmount * (0.035 * responsePressure + 0.006 * responseHover)
        : responseMode === "lift" ? 1 + responseAmount * (0.012 * responseHover - 0.014 * responsePressure) : 1
    readonly property real responseScaleY: responseMode === "squish"
        ? 1 + responseAmount * (-0.065 * responsePressure + 0.006 * responseHover) : responseScaleX
    readonly property real responseRotation: responseMode === "tilt"
        ? responseAmount * (0.7 * responseHover - 1.5 * responsePressure) : 0
    readonly property real responseLift: responseMode === "lift"
        ? -responseAmount * (2 * responseHover + 0.9 * responsePressure) : 0
    readonly property real pressDepth: animatePress ? effectivePressure * Math.min(3, theme.travel * theme.motionStrength / 8) : 0
    readonly property real offsetScale: 4 / Math.max(4, Math.hypot(pull.offset.x, pressDepth + pull.offset.y + responseLift))
    readonly property real contentOffsetX: animatePress ? pull.offset.x * offsetScale : 0
    readonly property real contentOffset: animatePress ? (pressDepth + pull.offset.y + responseLift) * offsetScale : 0
    radius: Math.max(0, Math.min(curve, width / 2, height / 2))
    antialiasing: true
    color: strong ? theme.berry : keyboardFocus || pressed ? theme.pressed : selected ? theme.tint : hovered ? theme.hover : baseColor
    // The parent owns the input target. These transforms affect only its
    // background; callers keep text aligned using the translation outputs.
    transform: [
        Scale {
            origin.x: surface.width / 2; origin.y: surface.height / 2
            xScale: surface.responseScaleX; yScale: surface.responseScaleY
        },
        Rotation {
            origin.x: surface.width / 2; origin.y: surface.height / 2
            angle: surface.responseRotation
        },
        Translate { x: surface.contentOffsetX; y: surface.contentOffset }
    ]
    // Press and hover change colour quickly on the way in and ease back out.
    Behavior on color {
        enabled: surface.theme.motionEnabled
        ColorAnimation { duration: surface.theme.duration(surface.pressed ? 60 : 160) }
    }
    PointerPull {
        id: pull
        control: surface.parent
        theme: surface.theme
        pressed: surface.pressed
    }
    Behavior on pressure {
        enabled: surface.animatePress
        NumberAnimation {
            duration: surface.theme.duration(surface.pressed ? Design.pressMs : Design.releaseMs)
            easing.type: surface.pressed ? Easing.OutCubic : Easing.OutBack
            easing.overshoot: Design.overshoot * surface.theme.motionStrength
        }
    }
    Behavior on hoverPresence {
        enabled: surface.animatePress
        NumberAnimation {
            duration: surface.theme.duration(surface.hovered ? 110 : Design.releaseMs)
            easing.type: Easing.OutCubic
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
            depth: surface.animatePress ? 0.55 - 0.30 * surface.effectivePressure : surface.pressed ? 0.25 : 0.55
        }
    }
    Rectangle {
        visible: surface.keyboardFocus
        anchors.fill: parent
        anchors.margins: -3
        radius: surface.radius + 3
        color: "transparent"
        border.width: 2
        border.color: surface.strong ? surface.theme.ink : surface.theme.berry
    }
}
