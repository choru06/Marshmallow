// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "shell" as Shell
import "shell/GlyphCache.js" as GlyphCache

// C30: tinted glyphs share one read per file and one data URL per tone,
// instead of a blocking file read for every glyph on every sheet open.
Item {
    id: root
    width: 400
    height: 200
    QtObject { id: dark; property color ink: "#f0e6ea"; property bool isDark: true }
    Component {
        id: glyphs
        Row {
            Repeater {
                model: 12
                Shell.ShellGlyph {
                    required property int index
                    width: 24; height: 24
                    theme: dark
                    tone: index % 2 ? "#ff0000" : dark.ink
                    source: Qt.resolvedUrl("shell/icons/" + ["bell", "moon", "wifi"][index % 3] + ".svg")
                }
            }
        }
    }
    TestCase {
        name: "GlyphCache"
        when: windowShown
        function test_each_file_is_read_once_for_every_glyph() {
            for (const name of ["bell", "moon", "wifi"])
                TestFileStore.files[Quickshell.shellPath("icons/" + name + ".svg")] = '<svg fill="#212121"/>';
            const before = GlyphCache.reads;
            const first = createTemporaryObject(glyphs, root);
            verify(first !== null);
            compare(GlyphCache.reads - before, 3, "three distinct icons, twelve glyphs");
            const glyph = first.children[1];
            verify(String(glyph.tinted).startsWith("data:image/svg+xml"), "the glyph is tinted");
            verify(decodeURIComponent(glyph.tinted).indexOf("#ff0000") > 0);
            // Opening the same sheet again reads nothing.
            createTemporaryObject(glyphs, root);
            compare(GlyphCache.reads - before, 3);
            TestFileStore.reset();
        }
    }
}
