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
        property bool deferWrite: false
        property bool savingSettings: false
        property var beforeWrite: null
        function setOptions(patch) {
            if (!settingsWritable) return false;
            writes++;
            if (deferWrite) {
                beforeWrite = editingOptions;
                savingSettings = true;
            }
            editingOptions = Object.assign({}, editingOptions, patch);
            return true;
        }
        function finishWrite(ok) {
            if (!ok) editingOptions = beforeWrite;
            beforeWrite = null;
            savingSettings = false;
        }
    }
    QtObject {
        id: localTheme
        property bool animationsEnabled: true
        property bool motionEnabled: true
        property bool reducedMotion: false
        property real motionStrength: 1
        property real motionDistance: 12
        property real travel: 12
        property real speed: 1
        property bool fades: true
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property bool weatherAnimations: true
        property string weatherSceneMode: "clear"
        property int weatherIntensity: 60
        property color paper: "#fff8f8"
        property color card: "#fff0f0"
        property color tint: "#f5d1d8"
        property color berry: "#934358"
        property color ink: "#493239"
        property color secondary: "#7b5d66"
        property color wallpaper: "#f5c6cd"
        property bool isDark: false
    }
    QtObject {
        id: observation
        property bool dataValid: false
        property var data: null
    }
    Component {
        id: weatherWallpaper
        Native.NativeWallpaper { width: 320; height: 200; theme: localTheme; weather: observation; mode: "weather" }
    }
    Component {
        id: settingsComponent
        Native.NativeWallpaperSettings { width: 320; theme: fixture }
    }
    Component {
        id: artworkComponent
        Native.NativeWallpaper { width: 640; height: 360; theme: localTheme; mode: "theme"; mediaPath: "" }
    }
    TestCase {
        name: "StandaloneWallpaperPath"
        when: windowShown
        property var settings: null
        function init() {
            fixture.isDark = false;
            fixture.editingOptions = ({wallpaperMode: "media", wallpaperMediaPath: ""});
            fixture.settingsWritable = true;
            fixture.deferWrite = false;
            fixture.savingSettings = false;
            fixture.beforeWrite = null;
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
        function test_native_weather_lighting_respects_observation_and_ambient_policy() {
            localTheme.motionOverrides = ({});
            localTheme.reducedMotion = false;
            observation.dataValid = false;
            observation.data = null;
            const wallpaper = createTemporaryObject(weatherWallpaper, root);
            verify(wallpaper !== null);
            wait(0);
            wallpaper.localMinute = 360;
            compare(wallpaper.daylight, 0.5);
            compare(wallpaper.lightLabel, "새벽빛");
            const scene = findChild(wallpaper, "nativeWallpaperWeather");
            verify(scene !== null);
            compare(scene.light, 0.5);
            observation.data = {isDay:false,code:0};
            observation.dataValid = true;
            compare(wallpaper.daylight, 0);
            compare(scene.light, 0);
            observation.data = {isDay:true,code:0};
            compare(scene.light, 1);
            observation.dataValid = false;
            wallpaper.localMinute = 1140;
            compare(wallpaper.lightLabel, "노을빛");
            compare(scene.light, 0.5);
            tryCompare(scene, "clockRunning", true);
            localTheme.motionOverrides = ({ambientEnabled:false});
            compare(scene.clockRunning, false);
            compare(scene.light, 0.5);
            localTheme.motionOverrides = ({});
            tryCompare(scene, "clockRunning", true);
            wallpaper.presentationActive = false;
            compare(scene.clockRunning, false);
            compare(findChild(wallpaper, "nativeWallpaperLightClock").running, false);
            wallpaper.mode = "theme";
            compare(scene.clockRunning, false);
        }
        function test_theme_dessert_follows_palette_geometry_and_mode() {
            localTheme.reducedMotion = true;
            const wallpaper = createTemporaryObject(artworkComponent, root);
            verify(wallpaper !== null);
            const dessert = findChild(wallpaper, "nativeWallpaperDessert");
            verify(dessert !== null);
            tryVerify(() => dessert.item !== null);
            const puff = findChild(dessert.item, "wallpaperLargePuff");
            verify(puff !== null);
            const light = puff.lightColor.toString();
            const savedPaper = localTheme.paper;
            const savedCard = localTheme.card;
            const savedInk = localTheme.ink;
            localTheme.isDark = true;
            localTheme.paper = "#39282d";
            localTheme.card = "#493239";
            localTheme.ink = "#fff6ee";
            tryVerify(() => puff.lightColor.toString() !== light);
            compare(puff.faceColor, localTheme.ink);
            wallpaper.width = 360;
            wallpaper.height = 640;
            verify(dessert.x >= wallpaper.width / 2);
            verify(dessert.y >= wallpaper.height / 2);
            verify(dessert.x + dessert.width <= wallpaper.width);
            verify(dessert.y + dessert.height <= wallpaper.height);
            verify(!wallpaper.driftRunning);
            wallpaper.mode = "media";
            tryCompare(dessert, "item", null);
            verify(findChild(wallpaper, "nativeWallpaperTheme").visible);
            wallpaper.mode = "weather";
            compare(findChild(wallpaper, "nativeWallpaperTheme").visible, false);
            compare(dessert.item, null);
            wallpaper.mode = "theme";
            tryVerify(() => dessert.item !== null);
            wallpaper.width = 0;
            tryCompare(dessert, "item", null);
            localTheme.paper = savedPaper;
            localTheme.card = savedCard;
            localTheme.ink = savedInk;
            localTheme.isDark = false;
            localTheme.reducedMotion = false;
        }
        function test_choose_scene_moves_mascot_and_rolls_back_failed_write() {
            fixture.editingOptions = ({wallpaperMode: "theme"});
            const preview = settings.previewItem;
            const puff = part("nativeWallpaperDessert");
            compare(preview.scene, "hills");
            const ribbon = part("wallpaperScene_ribbon");
            for (const width of [280, 640]) {
                settings.width = width;
                waitForRendering(settings);
                verify(ribbon.width >= 48 && ribbon.height >= 48);
                verify(ribbon.x >= 0 && ribbon.x + ribbon.width <= settings.width);
            }
            ribbon.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(fixture.writes, 1);
            compare(preview.scene, "ribbon");
            tryVerify(() => !!findChild(preview, "wallpaperRibbon")?.visible);
            tryVerify(() => findChild(preview, "wallpaperHills") === null);
            const placement = part("wallpaperMascotChooser");
            placement.chosen("left");
            tryVerify(() => puff.x + puff.width <= preview.width / 2);
            placement.chosen("hidden");
            tryCompare(puff, "item", null);
            const solid = part("wallpaperScene_solid");
            fixture.deferWrite = true;
            mouseClick(solid);
            compare(preview.scene, "solid");
            compare(findChild(preview, "wallpaperArtLoader").item, null);
            tryVerify(() => findChild(preview, "wallpaperRibbon") === null);
            verify(!part("wallpaperDriftChooser").visible);
            fixture.finishWrite(false);
            tryCompare(preview, "scene", "ribbon");
            verify(ribbon.checked);
            fixture.settingsWritable = false;
            verify(!ribbon.enabled);
            verify(!placement.enabled);
            verify(!part("wallpaperDriftChooser").enabled);
        }
        function test_only_active_illustrated_desktop_runs_the_ambient_clock() {
            localTheme.reducedMotion = false;
            localTheme.motionOverrides = ({});
            const wallpaper = createTemporaryObject(artworkComponent, root);
            const clock = findChild(wallpaper, "wallpaperDriftClock");
            verify(clock !== null);
            verify(clock.running);
            verify(clock.interval >= 80);
            wallpaper.scene = "solid";
            verify(!clock.running);
            compare(findChild(wallpaper, "wallpaperArtLoader").item, null);
            tryVerify(() => findChild(wallpaper, "wallpaperHills") === null);
            wallpaper.scene = "ribbon";
            verify(clock.running);
            wallpaper.driftEnabled = false;
            verify(!clock.running);
            wallpaper.driftEnabled = true;
            wallpaper.presentationActive = false;
            verify(!clock.running);
            wallpaper.presentationActive = true;
            verify(clock.running);
            localTheme.reducedMotion = true;
            verify(!clock.running);
            localTheme.reducedMotion = false;
            wallpaper.mode = "media";
            verify(!clock.running);
            verify(findChild(wallpaper, "wallpaperHills") !== null);
            wallpaper.mode = "weather";
            compare(findChild(wallpaper, "wallpaperArtLoader").item, null);
            tryVerify(() => findChild(wallpaper, "wallpaperHills") === null);
            tryVerify(() => findChild(wallpaper, "wallpaperRibbon") === null);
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
        function test_failed_write_keeps_the_draft_until_retry_succeeds() {
            fixture.deferWrite = true;
            const uri = Qt.resolvedUrl("shell/icons/battery.svg").toString();
            edit(uri);
            verify(settings.usePath());
            verify(settings.submitting);
            verify(settings.draftDirty);
            verify(part("wallpaperMediaPath").readOnly);
            verify(!settings.usePath());
            fixture.finishWrite(false);
            tryCompare(settings, "submitting", false);
            compare(part("wallpaperMediaPath").text, uri);
            verify(settings.draftDirty);
            verify(part("wallpaperPathProblem").text.includes("저장하지 못했습니다"));
            verify(part("wallpaperApplyPath").enabled);
            verify(settings.usePath());
            fixture.finishWrite(true);
            tryCompare(settings, "submitting", false);
            verify(!settings.draftDirty);
            compare(fixture.writes, 2);
            verify(fixture.editingOptions.wallpaperMediaPath.endsWith("/shell/icons/battery.svg"));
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
