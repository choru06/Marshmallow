import QtQuick

// A recessed sugar well. The semantic outline is immediate; only the
// decorative lip fades. Never animate text contrast or the input geometry.
Rectangle {
    id: well
    objectName: "mallowInputWell"
    required property var theme
    property bool focused: false
    property bool interactive: true
    readonly property real gloss: finishAmount(theme.glossStrength)
    readonly property real texture: finishAmount(theme.textureStrength)
    function finishAmount(value) {
        return Number.isFinite(value) ? Math.max(0, Math.min(100, value)) / 100 : 0;
    }
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool finishAllowed: presentationActive && interactive
        && theme.materialEffectsAllowed === true && (gloss > 0 || texture > 0)
    readonly property bool animateFinish: finishAllowed && theme.motionSpatial === true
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
        const target = lipTarget;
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
    onAnimateFinishChanged: if (!animateFinish) syncLip(true)
    onFinishAllowedChanged: if (!finishAllowed) syncLip(true)
    onThemeChanged: syncLip(true)
    NumberAnimation {
        id: finishClock
        target: well; property: "lipDepth"
        easing.type: Easing.OutCubic
    }
    color: theme.view
    radius: Math.min(theme.radius, width / 2, height / 2)
    readonly property int outlineWidth: focused || theme.highContrast ? 2 : 1
    border.width: outlineWidth
    border.color: focused && enabled ? theme.accent : theme.highContrast || !enabled ? theme.muted : theme.tint

    Rectangle {
        id: lip
        objectName: "inputWellLip"
        anchors.fill: parent
        anchors.margins: 2
        radius: Math.max(0, well.radius - 2)
        enabled: false
        Accessible.ignored: true
        visible: well.finishAllowed && width >= 8 && height >= 8 && opacity > 0.002
        opacity: Math.max(0, Math.min(1, well.lipDepth))
        // The light compresses towards the rim as the well flattens, not
        // across the text. At rest this is the original four-pixel lip.
        readonly property real edge: Math.min(0.15, (2 + 2 * opacity) / Math.max(1, height))
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.12 * well.texture) }
            GradientStop { position: lip.edge; color: "transparent" }
            GradientStop { position: 1 - lip.edge; color: "transparent" }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.16 * well.gloss) }
        }
    }
}
