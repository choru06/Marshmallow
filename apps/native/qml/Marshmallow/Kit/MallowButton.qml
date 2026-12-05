import QtQuick
import QtQuick.Controls
import "../../../../../companion-shell/motion.js" as Motion

Button {
    id: control
    required property var theme
    property bool primary: false
    readonly property color restingInk: primary && enabled ? theme.onAccent : theme.ink
    readonly property color pressedInk: primary ? (theme.onPressedStrong || theme.onAccent) : (theme.onPressed || theme.ink)
    readonly property bool motionSpatial: theme.motionSpatial === undefined
        ? !theme.reducedMotion : theme.motionSpatial
    readonly property real pressedScale: theme.pressedScale === undefined ? 0.97 : theme.pressedScale
    readonly property real pressDepth: theme.pressDepth === undefined ? 0 : theme.pressDepth
    property bool snappingMotion: false
    property real pressProgress: down && motionSpatial ? 1 : 0
    readonly property var response: Motion.pressResponsePose(theme.pressResponse,
        motionSpatial ? 1 - pressedScale : 0, motionSpatial ? pressProgress : 0, 0)
    readonly property real paintedScaleX: response.scaleX
    readonly property real paintedScaleY: response.scaleY
    readonly property real paintedRotation: response.rotation
    readonly property real paintedScale: paintedScaleY
    readonly property real paintedY: motionSpatial
        ? Math.max(-6, Math.min(6, pressDepth * pressProgress + response.lift)) : 0
    onThemeChanged: {
        snappingMotion = true;
        pressProgress = Qt.binding(() => control.down && control.motionSpatial ? 1 : 0);
        snappingMotion = false;
    }
    Behavior on pressProgress {
        enabled: control.motionSpatial && !control.snappingMotion
        NumberAnimation {
            duration: control.down ? control.theme.pressMs : control.theme.releaseMs
            easing.bezierCurve: (control.down ? control.theme.pressCurve : control.theme.releaseCurve)
                || [1/3, 1, 2/3, 1, 1, 1]
        }
    }
    implicitWidth: Math.max(theme.target, contentItem.implicitWidth + 24)
    implicitHeight: Math.max(theme.target, contentItem.implicitHeight + 16)
    padding: 12
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    font.pixelSize: theme.body
    contentItem: Text {
        textFormat: Text.PlainText
        text: control.text
        font: control.font
        color: control.down && control.enabled ? control.pressedInk : control.restingInk
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        opacity: control.enabled ? 1 : 0.75
        transform: Translate { y: control.paintedY }
    }
    background: MallowMaterialSurface {
        id: paintedBackground
        theme: control.theme
        material: control.theme.controlMaterial || "milk"
        effectOpacity: control.theme.controlFxOpacity || 0
        // Do not alter semantic accent/hover/focus/disabled backgrounds.
        preserveContentColor: control.primary || !control.enabled || control.down || control.hovered || control.checked || control.visualFocus
        decorative: false
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        color: control.down && control.enabled
              ? (control.primary ? (control.theme.pressedStrong || control.theme.accent) : (control.theme.pressed || control.theme.tint))
              : control.primary && control.enabled ? control.theme.accent
              : control.hovered || control.checked ? control.theme.tint : (control.theme.controlSurface || control.theme.card)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.primary ? control.theme.onAccent : control.theme.accent
        // Only paint moves; the real input area never changes.
        transform: [
            Translate { y: control.paintedY },
            Scale { origin.x: paintedBackground.width / 2; origin.y: paintedBackground.height / 2
                    xScale: control.paintedScaleX; yScale: control.paintedScaleY },
            Rotation { origin.x: paintedBackground.width / 2; origin.y: paintedBackground.height / 2
                       angle: control.paintedRotation }
        ]
    }
}
