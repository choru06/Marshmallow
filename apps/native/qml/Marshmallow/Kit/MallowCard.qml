import QtQuick

MallowMaterialSurface {
    readonly property color cardTone: theme.card
    surfaceRole: "widget"
    material: theme.cardMaterial || "milk"
    glassEdge: true
    // Frosted pastel card; fully opaque when transparency is reduced or contrast is high.
    color: theme.reduceTransparency === true || theme.highContrast === true
        ? cardTone : Qt.rgba(cardTone.r, cardTone.g, cardTone.b, 0.84)
    effectOpacity: theme.cardFxOpacity || 0
    border.width: theme.highContrast || material !== "milk" ? 1 : 0
    border.color: theme.accent
    radius: Math.min(theme.radius, width / 2, height / 2)
}
