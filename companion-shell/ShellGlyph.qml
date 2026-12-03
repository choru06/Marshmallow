pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "GlyphCache.js" as GlyphCache

Item {
    id: glyph
    required property var theme
    required property url source
    property bool monochrome: true
    // The owning control supplies the spoken name; icons are decorative.
    Accessible.ignored: true
    // Bundled glyphs are drawn in #212121. Any other tone is painted in.
    property color tone: theme.ink
    readonly property bool tintIcon: monochrome && (theme.isDark === true || !Qt.colorEqual(tone, theme.ink))
    readonly property var bundled: /\/icons\/([a-z-]+\.svg)$/.exec(String(source))
    readonly property string file: tintIcon && bundled ? bundled[1] : ""
    // The file this glyph has read into the shared cache, if it had to.
    property string readFile: ""
    readonly property string tinted: file ? (readFile, GlyphCache.url(file, String(tone))) : ""

    // Recolour only our monochrome SVGs. Qt's software renderer can display
    // SVG data URLs without a scene-graph shader or a desktop icon-theme change.
    // Only a glyph whose file is not cached yet reads it, once for the shell.
    function readFileOnce() {
        if (!file || readFile === file || GlyphCache.has(file)) return;
        const reader = fileReader.createObject(null, {path: Quickshell.shellPath("icons/" + file)});
        if (reader) {
            GlyphCache.store(file, reader.text());
            reader.destroy();
        }
        readFile = file;
    }
    onFileChanged: readFileOnce()
    Component.onCompleted: readFileOnce()
    Component {
        id: fileReader
        FileView { blockLoading: true; preload: false; printErrors: false }
    }
    Image {
        anchors.fill: parent
        source: glyph.tinted || glyph.source
        sourceSize: Qt.size(width, height)
        fillMode: Image.PreserveAspectFit
    }
}
