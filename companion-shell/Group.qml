import QtQuick
import "ThemeCatalog.js" as Catalog
import QtQuick.Layouts

// Rows that belong together share one quiet card and are separated by a hairline.
MaterialSurface {
    id: group
    surfaceRole: "panel"
    default property alias rows: column.data
    Layout.fillWidth: true
    implicitHeight: column.implicitHeight
    radius: Math.max(0, Math.min(Catalog.roleRadius(theme, "panel", theme.surfaceRoundness ?? theme.radius),
                                 width / 2, height / 2))
    decorative: false
    color: theme.card
    ColumnLayout {
        id: column
        // Direct rows share the actual edge, including size limits and caller overrides.
        readonly property alias groupRadius: group.radius
        anchors.fill: parent
        spacing: 0
    }
}
