import QtQuick
import "../../../../../companion-shell/ThemeCatalog.js" as Catalog

// A recessed sugar well. The semantic outline is immediate; only the
// decorative lip fades. Never animate text contrast or the input geometry.
Rectangle {
    id: well
    objectName: "mallowInputWell"
    required property var theme
    property bool focused: false
    property bool interactive: true
    readonly property real gloss: finishAmount(Catalog.opticalStrength(theme,"control","glossStrength",0))
    readonly property real texture: finishAmount(Catalog.opticalStrength(theme,"control","textureStrength",0))
    function finishAmount(value) {
        return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) / 100 : 0;
    }
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // There is no painted lip when the inner rectangle cannot fit. Do not
    // spend an animation on a hidden edge or resume an old phase on resize.
    readonly property bool finishAllowed: presentationActive && interactive
        && Number.isFinite(width) && width >= 12 && Number.isFinite(height) && height >= 12
        && theme.materialEffectsAllowed === true && (gloss > 0 || texture > 0)
    readonly property bool animateFinish: finishAllowed && theme.motionSpatial === true
    // Colour, radius and nonzero finish strengths are not clock inputs.
    // A live recipe change, even on the same theme object, retires the writer.
    readonly property string finishPolicy: JSON.stringify([
        finishAllowed, animateFinish, theme.pressMs, theme.releaseMs])
    function edgePose(width, height, depth) {
        const w = Number.isFinite(width) ? Math.max(0, width) : 0;
        const h = Number.isFinite(height) ? Math.max(0, height) : 0;
        const p = Number.isFinite(depth) ? Math.max(0, Math.min(1, depth)) : 0;
        if (w < 8 || h < 8 || p <= 0.002)
            return {visible: false, vertical: 0, horizontal: 0, opacity: 0};
        // Both axes share one physical depth (logical px), with a stronger
        // top/bottom edge under the house light. The middle stays untouched.
        const extent = 2 + 2 * p;
        return {visible: true, vertical: Math.min(0.15, extent / h),
            horizontal: Math.min(0.12, extent / w), opacity: p};
    }
    readonly property real lipTarget: finishAllowed && !focused ? 1 : 0
    property real lipDepth: 0
    property bool ready: false
    readonly property bool finishRunning: finishClock.running
    // One explicit effects clock. The semantic focus outline never waits.
    // Stop the writer itself on a policy change, rather than just disabling
    // future Behavior animations. The recessed edge recovers only while visible.
    function syncLip(immediate) {
        if (!ready) return;
        finishClock.stop();
        // Policy notifications can precede the derived lipTarget binding.
        // Settle against current inputs so restoring interactivity is immediate.
        const target = finishAllowed && !focused ? 1 : 0;
        const time = target > lipDepth ? theme.releaseMs : theme.pressMs;
        if (immediate || !animateFinish || !Number.isFinite(time) || time <= 0
                || Math.abs(lipDepth - target) < 0.0001) {
            lipDepth = target;
            return;
        }
        finishClock.duration = time;
        finishClock.to = target;
        finishClock.start();
    }
    Component.onCompleted: { ready = true; syncLip(true); }
    onLipTargetChanged: syncLip(false)
    onFinishPolicyChanged: syncLip(true)
    NumberAnimation {
        id: finishClock
        target: well; property: "lipDepth"
        easing.type: Easing.OutCubic
    }
    color: theme.view
    radius: Catalog.controlFaceRadius(theme, width, height)
    readonly property real outlineWidth: Catalog.controlStroke(theme.spacing, focused || theme.highContrast)
    border.width: outlineWidth
    border.color: focused && enabled ? theme.accent : theme.highContrast || !enabled ? theme.muted : theme.tint

    Rectangle {
        id: lip
        objectName: "inputWellLip"
        anchors.fill: parent
        anchors.margins: Catalog.controlStroke(well.theme.spacing, true)
        radius: Math.max(0, well.radius - anchors.margins)
        enabled: false
        Accessible.ignored: true
        readonly property var pose: well.edgePose(width, height, well.lipDepth)
        visible: well.finishAllowed && pose.visible
        opacity: pose.opacity
        // The light compresses towards the rim as the well flattens, not
        // across the text. At rest this is the original four-pixel lip.
        readonly property real edge: pose.vertical
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.12 * well.texture) }
            GradientStop { position: lip.edge; color: "transparent" }
            GradientStop { position: 1 - lip.edge; color: "transparent" }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.16 * well.gloss) }
        }
        // A subtle return on both side walls makes the depression read as a
        // rounded well rather than two stripes. No layer, mask or own clock.
        Rectangle {
            id: side
            objectName: "inputWellSideLip"
            anchors.fill: parent
            radius: lip.radius
            enabled: false
            Accessible.ignored: true
            visible: lip.visible
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.055 * well.texture) }
                GradientStop { position: lip.pose.horizontal; color: "transparent" }
                GradientStop { position: 1 - lip.pose.horizontal; color: "transparent" }
                GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.075 * well.gloss) }
            }
        }
    }
}
