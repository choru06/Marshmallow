pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Window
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
    // Bundled monochrome glyphs are painted in the requested tone.
    property color tone: theme.ink
    readonly property bool tintIcon: monochrome
    readonly property var bundled: /\/icons\/([a-z-]+\.svg)$/.exec(String(source))
    readonly property string file: tintIcon && bundled ? bundled[1] : ""
    // The file this glyph has read into the shared cache, if it had to.
    property string readFile: ""
    readonly property string tintRgb: GlyphCache.rgbTone(tone.r,tone.g,tone.b)
    readonly property string tinted: file && tintRgb ? (readFile, GlyphCache.url(file, tintRgb)) : ""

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
        objectName: "shellGlyphImage"
        anchors.fill: parent
        source: glyph.tinted || glyph.source
        opacity: glyph.tinted ? glyph.tone.a : 1
        sourceSize: Qt.size(Math.max(1, Math.round(width * Math.max(1, Screen.devicePixelRatio || 1))),
                            Math.max(1, Math.round(height * Math.max(1, Screen.devicePixelRatio || 1))))
        smooth: true
        fillMode: Image.PreserveAspectFit
    }
}
