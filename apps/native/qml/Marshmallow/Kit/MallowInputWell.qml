import QtQuick

// A recessed sugar well. The semantic outline is immediate; only the
// decorative lip fades. Never animate text contrast or the input geometry.
Rectangle {
    id: well
    objectName: "mallowInputWell"
    required property var theme
    property bool focused: false
    property bool interactive: true
    readonly property bool finishAllowed: interactive && theme.materialEffectsAllowed === true
    readonly property bool animateFinish: finishAllowed && theme.motionSpatial === true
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
        visible: well.finishAllowed && width >= 8 && height >= 8 && opacity > 0
        opacity: well.finishAllowed && !well.focused ? 1 : 0
        Behavior on opacity {
            enabled: well.animateFinish
            NumberAnimation { duration: well.theme.releaseMs || 0; easing.type: Easing.OutCubic }
        }
        readonly property real edge: Math.min(0.15, 4 / Math.max(1, height))
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.rgba(0, 0, 0, 0.12 * (well.theme.textureStrength || 0) / 100) }
            GradientStop { position: lip.edge; color: "transparent" }
            GradientStop { position: 1 - lip.edge; color: "transparent" }
            GradientStop { position: 1; color: Qt.rgba(1, 1, 1, 0.16 * (well.theme.glossStrength || 0) / 100) }
        }
    }
}
