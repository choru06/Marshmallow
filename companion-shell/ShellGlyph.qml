pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

Item {
    id: glyph
    required property var theme
    required property url source
    property bool monochrome: true
    readonly property bool tintIcon: monochrome && theme.isDark === true
    readonly property var bundled: /\/icons\/([a-z-]+\.svg)$/.exec(String(source))

    // Recolour only our monochrome SVGs. Qt's software renderer can display
    // SVG data URLs without a scene-graph shader or a desktop icon-theme change.
    FileView {
        id: original
        path: glyph.tintIcon && glyph.bundled ? Quickshell.shellPath("icons/" + glyph.bundled[1]) : ""
        blockLoading: true
        preload: false
        printErrors: false
    }
    Image {
        anchors.fill: parent
        source: {
            if (!glyph.tintIcon || !original.path) return glyph.source;
            const svg = original.text();
            return svg ? "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svg.replace(/#212121/gi, String(glyph.theme.ink))) : glyph.source;
        }
        sourceSize: Qt.size(width, height)
        fillMode: Image.PreserveAspectFit
    }
}
