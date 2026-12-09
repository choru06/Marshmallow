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
    QtObject { id: light; property color ink: "#493b40"; property bool isDark: false }
    Component {
        id: lightGlyph
        Shell.ShellGlyph {
            width: 24; height: 24
            theme: light
            source: Qt.resolvedUrl("shell/icons/light-fixture.svg")
        }
    }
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
        function test_light_theme_ink_and_current_color_are_tinted() {
            const name = "light-fixture.svg";
            TestFileStore.files[Quickshell.shellPath("icons/" + name)] =
                '<svg fill="#212121" stroke="currentColor"/>';
            const glyph = createTemporaryObject(lightGlyph, root);
            verify(glyph !== null);
            const svg = decodeURIComponent(glyph.tinted);
            verify(svg.indexOf("#493b40") >= 0);
            verify(svg.indexOf("#212121") < 0);
            verify(svg.indexOf("currentColor") < 0);
            compare((svg.match(/#493b40/g) || []).length, 2);
            TestFileStore.reset();
        }
        function test_translucent_tone_reuses_rgb_url_and_preserves_artwork_fallback() {
            // Use a shipped asset: the FileView double supplies tinted bytes,
            // but Image loads the real URL when monochrome is disabled.
            TestFileStore.files[Quickshell.shellPath("icons/camera.svg")] =
                '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><rect width="24" height="24" fill="#212121"/></svg>';
            const glyph = createTemporaryObject(lightGlyph,root,{
                source: Qt.resolvedUrl("shell/icons/camera.svg"),
                tone: Qt.rgba(1,0.5,0,0.25)
            });
            const rendered = findChild(glyph,"shellGlyphImage");
            verify(rendered !== null);
            const url = glyph.tinted;
            verify(url !== "");
            verify(decodeURIComponent(url).includes("#ff8000"));
            fuzzyCompare(rendered.opacity,glyph.tone.a,0.001);
            for (const alpha of [0,0.1,0.5,1]) {
                glyph.tone=Qt.rgba(1,0.5,0,alpha);
                compare(glyph.tinted,url);
                fuzzyCompare(rendered.opacity,glyph.tone.a,0.001);
            }
            glyph.tone=Qt.rgba(0,1,0,0.4);
            verify(glyph.tinted !== url);
            verify(decodeURIComponent(glyph.tinted).includes("#00ff00"));
            glyph.monochrome=false;
            compare(glyph.tinted,"");
            compare(rendered.opacity,1);
            tryCompare(rendered, "status", Image.Ready);
            TestFileStore.reset();
        }
        function test_tone_cache_stays_bounded_during_live_colour_edits() {
            const file = "fixture-tone.svg";
            GlyphCache.store(file, '<svg fill="#212121"/>');
            const original = GlyphCache.url(file, "#000000");
            for (let i = 1; i <= GlyphCache.toneLimit * 4; ++i)
                GlyphCache.url(file, "#" + i.toString(16).padStart(6, "0"));
            verify(GlyphCache.tinted.size <= GlyphCache.toneLimit);
            compare(GlyphCache.url(file, "#000000"), original, "eviction preserves the rendered result");
        }
        function test_recently_used_tone_survives_eviction() {
            const file = "fixture-lru.svg";
            GlyphCache.store(file, '<svg fill="#212121" stroke="currentColor"/>');
            const hot = GlyphCache.url(file, "#ff0000");
            for (let i = 0; i < GlyphCache.toneLimit; ++i) {
                GlyphCache.url(file, "#ff0000");
                GlyphCache.url(file, "#" + i.toString(16).padStart(6, "0"));
            }
            verify(GlyphCache.tinted.has(file + "|#ff0000"));
            verify(!GlyphCache.tinted.has(file + "|#000000"));
            compare(GlyphCache.url(file, "#ff0000"), hot);
            compare(GlyphCache.tinted.size, GlyphCache.toneLimit);
        }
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
