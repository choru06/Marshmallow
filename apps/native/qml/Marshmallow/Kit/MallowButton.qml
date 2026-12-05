import QtQuick
import QtQuick.Controls

Button {
    id: control
    required property var theme
    property bool primary: false
    readonly property bool motionSpatial: theme.motionSpatial === undefined
        ? !theme.reducedMotion : theme.motionSpatial
    readonly property real pressedScale: theme.pressedScale === undefined ? 0.97 : theme.pressedScale
    readonly property real pressDepth: theme.pressDepth === undefined ? 0 : theme.pressDepth
    property bool snappingMotion: false
    property real pressProgress: down && motionSpatial ? 1 : 0
    readonly property real paintedScale: motionSpatial
        ? Math.max(0.84, Math.min(1.06, 1 + (pressedScale - 1) * pressProgress)) : 1
    readonly property real paintedY: motionSpatial
        ? Math.max(-2, Math.min(6, pressDepth * pressProgress)) : 0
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
        color: control.primary && control.enabled ? control.theme.onAccent : control.theme.ink
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        opacity: control.enabled ? 1 : 0.75
        scale: control.paintedScale
        transform: Translate { y: control.paintedY }
    }
    background: MallowMaterialSurface {
        theme: control.theme
        material: control.theme.controlMaterial || "milk"
        effectOpacity: control.theme.controlFxOpacity || 0
        // Do not alter semantic accent/hover/focus/disabled backgrounds.
        preserveContentColor: control.primary || !control.enabled || control.down || control.hovered || control.checked || control.visualFocus
        decorative: false
        radius: Math.min(control.theme.radius, width / 2, height / 2)
        color: control.primary && control.enabled ? control.theme.accent
              : control.down || control.hovered || control.checked ? control.theme.tint : (control.theme.controlSurface || control.theme.card)
        border.width: control.visualFocus ? 2 : 0
        border.color: control.primary ? control.theme.onAccent : control.theme.accent
        // Only paint moves; the real input area never changes.
        scale: control.paintedScale
        transform: Translate { y: control.paintedY }
    }
}
