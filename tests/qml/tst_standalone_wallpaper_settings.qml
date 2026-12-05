// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell/standalone" as Native

Item {
    id: root
    width: 680
    height: 700
    EverydayTheme {
        id: fixture
        property var editingOptions: ({wallpaperMode: "media", wallpaperMediaPath: ""})
        property bool settingsWritable: true
        property bool animationsEnabled: false
        property int writes: 0
        function setOptions(patch) {
            if (!settingsWritable) return false;
            writes++;
            editingOptions = Object.assign({}, editingOptions, patch);
            return true;
        }
    }
    Component {
        id: settingsComponent
        Native.NativeWallpaperSettings { width: 320; theme: fixture }
    }
    TestCase {
        name: "StandaloneWallpaperPath"
        when: windowShown
        property var settings: null
        function init() {
            fixture.editingOptions = ({wallpaperMode: "media", wallpaperMediaPath: ""});
            fixture.settingsWritable = true;
            fixture.writes = 0;
            settings = createTemporaryObject(settingsComponent, root);
            verify(settings !== null);
            waitForRendering(settings);
        }
        function part(name) {
            const object = findChild(settings, name);
            verify(object !== null, name);
            return object;
        }
        function edit(text) {
            const field = part("wallpaperMediaPath");
            field.forceActiveFocus(Qt.TabFocusReason);
            // Exercise the same draft handler as textEdited, without relying
            // on keyboard layout for slashes and unicode characters.
            settings.editPath(text);
            compare(field.text, text);
        }
        function test_blur_and_mode_change_do_not_commit_path() {
            edit("/tmp/not-yet-applied.png");
            part("wallpaperPickMedia").forceActiveFocus(Qt.TabFocusReason);
            compare(fixture.writes, 0);
            fixture.editingOptions = ({wallpaperMode: "theme", wallpaperMediaPath: ""});
            compare(fixture.writes, 0);
            verify(!settings.usePath(), "hidden photo mode must not commit a draft");
            fixture.editingOptions = ({wallpaperMode: "media", wallpaperMediaPath: ""});
            compare(part("wallpaperMediaPath").text, "/tmp/not-yet-applied.png");
            verify(part("wallpaperApplyPath").enabled);
            part("wallpaperResetPath").clicked();
            compare(part("wallpaperMediaPath").text, "");
            compare(fixture.writes, 0);
        }
        function test_invalid_conflicting_and_readonly_drafts_cannot_commit() {
            for (const path of ["https://example.org/a.png", "relative.png", "/tmp/notes.txt", "file://remote/a.png"]) {
                edit(path);
                verify(!part("wallpaperApplyPath").enabled);
                verify(!settings.usePath());
                verify(part("wallpaperPathProblem").text.length > 0);
            }
            edit("/tmp/new.png");
            fixture.editingOptions = ({wallpaperMode: "theme", wallpaperMediaPath: "/tmp/other.png"});
            verify(settings.pathConflict);
            compare(part("wallpaperMediaPath").text, "/tmp/new.png");
            verify(!settings.usePath());
            // Avoid loading a real file in this fixture: return to theme mode.
            fixture.editingOptions = ({wallpaperMode: "theme", wallpaperMediaPath: ""});
            settings.resetPath();
            fixture.editingOptions = ({wallpaperMode: "media", wallpaperMediaPath: ""});
            edit("/tmp/new.png");
            fixture.settingsWritable = false;
            verify(!settings.usePath());
            compare(fixture.writes, 0);
        }
        function test_explicit_apply_normalizes_and_submits_once() {
            edit("file://localhost/tmp/photo%20name.png");
            compare(settings.normalizedDraft, "/tmp/photo name.png");
            verify(part("wallpaperApplyPath").enabled);
            verify(part("wallpaperApplyPath").height >= 48);
            // Use a valid local SVG from the copied production shell instead.
            const uri = Qt.resolvedUrl("shell/icons/battery.svg").toString();
            edit(uri);
            part("wallpaperApplyPath").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(fixture.writes, 1);
            verify(fixture.editingOptions.wallpaperMediaPath.endsWith("/shell/icons/battery.svg"));
            verify(!settings.draftDirty);
            verify(!settings.usePath());
        }
    }
}
