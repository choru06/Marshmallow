import QtQuick

MallowMaterialSurface {
    surfaceRole: "widget"
    material: theme.cardMaterial || "milk"
    color: theme.card
    effectOpacity: theme.cardFxOpacity || 0
    border.width: theme.highContrast || material !== "milk" ? 1 : 0
    border.color: theme.accent
}
