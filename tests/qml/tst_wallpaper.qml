// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui" as Native
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather" as Weather
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather/WallpaperMedia.js" as Media

TestCase {
    id: test
    name: "NativeWallpaperPresentation"
    when: windowShown
    width: 720
    height: 720
    visible: true
    QtObject {
        id: network
        property var requests: []
        function get(url, callback) {
            const request = {url: url, callback: callback, aborted: false};
            requests = requests.concat([request]);
            return {abort: function () { request.aborted = true; }};
        }
        function respond(index, payload) { requests[index].callback(200, JSON.stringify(payload)); }
    }
    Component { id: viewComponent; Native.WallpaperView { width: 640; height: 400; weatherTransport: network } }
    Component { id: settingsComponent; Native.WallpaperSettings { width: 360; height: 360; weatherTransport: network } }
    Component { id: animationComponent; Weather.AnimatedWallpaper { width: 240; height: 160 } }
    SignalSpy { id: frames; signalName: "currentFrameChanged" }

    function init() { failOnWarning(/.*/); network.requests = []; }
    function view(options) {
        const object = createTemporaryObject(viewComponent, test, {configuration: options || {}});
        verify(object !== null);
        return object;
    }
    function forecast(code, isDay) {
        return {current_units: {temperature_2m: "°C", apparent_temperature: "°C", precipitation: "mm", snowfall: "cm", wind_speed_10m: "km/h"},
            current: {time: Math.floor(Date.now() / 1000), temperature_2m: 0, apparent_temperature: -2,
                is_day: isDay ? 1 : 0, weather_code: code, precipitation: 0.3, snowfall: 0.2, wind_speed_10m: 10}};
    }
    function focusAndActivate(object, viewport) {
        verify(object !== null && object.enabled && object.visible);
        object.forceActiveFocus(Qt.TabFocusReason);
        tryVerify(() => {
            const point = object.mapToItem(viewport, 0, 0);
            return point.y >= 0 && point.y + object.height <= viewport.height;
        });
        wait(30);
        keyClick(Qt.Key_Space);
    }
    function test_local_source_contract() {
        for (const input of ["https://example.org/a.gif", "http://example.org/a.mp4", "ftp://host/a.gif",
                "file://remotehost/tmp/a.gif", "qrc:/a.gif", "data:image/gif;base64,R0lG", "relative.gif",
                "//host/a.mp4", "file:///tmp/a.gif?download=1", "file:///tmp/a.gif#fragment", "file:///tmp/%00.gif",
                "/tmp/a\\b.gif", "file:///tmp/%ZZ.gif"]) {
            const result = Media.inspectSource(input);
            compare(result.source, "", input);
            verify(result.error !== "", input);
        }
        compare(Media.inspectSource("/tmp/눈 #1?.GIF").source, "file:///tmp/%EB%88%88%20%231%3F.GIF");
        compare(Media.inspectSource("file://localhost/tmp/space%20name.webm").source, "file:///tmp/space%20name.webm");
        compare(Media.inspectSource("file:///tmp/space%20name.webm").kind, "video");
        compare(Media.inspectSource("/tmp/not-video.txt").error, "format");
        compare(Media.inspectSource("").error, "");
    }
    function test_defaults_keep_artwork_and_no_network() {
        const object = view();
        compare(object.mode, "artwork");
        verify(!object.weather.enabled);
        verify(!object.weatherReady);
        verify(!findChild(object, "nativeWallpaperScene").clockRunning);
        compare(object.animatedWallpaper.videoComponent, null);
        tryCompare(findChild(object, "wallpaperArtwork"), "status", Image.Ready);
        verify(findChild(object, "wallpaperArtwork").source.toString().endsWith("Strawberry-Landscape.svg"));
        object.width = 320; object.height = 560;
        verify(findChild(object, "wallpaperArtwork").source.toString().endsWith("Strawberry-Portrait.svg"));
        object.configuration = {Mode: "unsupported", Palette: "unknown"};
        compare(object.mode, "artwork");
        compare(object.scenePalette.id, "Strawberry");
        wait(30);
        compare(network.requests.length, 0);
    }
    function test_manual_weather_and_motion_do_not_use_network() {
        const object = view({Mode: "weather", WeatherSource: "manual", ManualScene: "snow", ManualDay: false,
            WeatherEnabled: true, LocationName: "서울", Latitude: 37.56, Longitude: 126.97, Intensity: 0.8});
        const scene = findChild(object, "nativeWallpaperScene");
        verify(object.weatherReady);
        compare(scene.scene, "snow");
        compare(scene.isDay, false);
        compare(scene.amount, 0.8);
        verify(scene.clockRunning);
        object.systemReducedMotion = true;
        verify(!scene.clockRunning);
        object.systemReducedMotion = false;
        object.presentationActive = false;
        verify(!scene.clockRunning);
        object.presentationActive = true;
        object.configuration = {Mode: "weather", ManualScene: "rain", Animated: false};
        verify(!scene.clockRunning);
        compare(scene.scene, "rain");
        wait(30);
        compare(network.requests.length, 0);
    }
    function test_live_weather_requires_consent_location_and_visibility() {
        const object = view({Mode: "weather", WeatherSource: "live"});
        wait(30);
        compare(network.requests.length, 0);
        object.configuration = {Mode: "weather", WeatherSource: "live", WeatherEnabled: true};
        wait(30);
        compare(network.requests.length, 0);
        object.configuration = {Mode: "weather", WeatherSource: "live", WeatherEnabled: true,
            LocationName: "서울", Latitude: 37.56, Longitude: 126.97};
        tryVerify(() => network.requests.length === 1);
        verify(!object.weatherReady, "artwork remains while the first forecast loads");
        network.respond(0, forecast(73, false));
        verify(object.weatherReady);
        const scene = findChild(object, "nativeWallpaperScene");
        compare(scene.scene, "snow");
        compare(scene.isDay, false);
        object.weather.refresh();
        compare(network.requests.length, 2);
        object.presentationActive = false;
        verify(network.requests[1].aborted);
        verify(!object.weather.enabled);
        verify(!scene.clockRunning);
        network.respond(1, forecast(0, true));
        compare(object.weather.data, null);
        object.presentationActive = true;
        tryVerify(() => network.requests.length === 3);
        network.respond(2, forecast(61, true));
        compare(scene.scene, "rain");
        object.configuration = {Mode: "artwork"};
        verify(!object.weather.enabled);
        compare(object.weather.data, null);
    }
    function shellFile(name) { return Qt.resolvedUrl("../fixtures/shell-settings/" + name + "/marshmallow-touch.json"); }
    function test_weather_scene_follows_the_shell_settings_file_read_only() {
        const object = view({Mode: "weather", WeatherSource: "manual", ManualScene: "rain", Intensity: 0.8});
        const scene = findChild(object, "nativeWallpaperScene");
        const shell = findChild(object, "wallpaperShellSettings");
        verify(!shell.watching, "no settings file unless the host passes one");
        compare(scene.scene, "rain");
        object.shellSettingsUrl = shellFile("follow");
        tryCompare(scene, "scene", "snow");
        compare(scene.amount, 0.3);
        verify(!scene.clockRunning, "the shell's weather motion switch is off");
        compare(Object.keys(shell.values).sort().join(","),
                "animationsEnabled,reducedMotion,weatherAnimations,weatherIntensity,weatherSceneMode",
                "only scene choices are kept; memo and location are dropped");
        verify(!object.weather.enabled, "the shell's location never enables wallpaper requests");
        object.configuration = {Mode: "weather", WeatherSource: "manual", ManualScene: "rain", Intensity: 0.8, FollowShell: false};
        compare(scene.scene, "rain");
        compare(scene.amount, 0.8);
        verify(scene.clockRunning);
        verify(!shell.watching, "opting out stops the watcher");
        object.configuration = {Mode: "artwork"};
        verify(!shell.watching, "only the weather mode watches the file");
        wait(30);
        compare(network.requests.length, 0);
    }
    function test_shell_live_choice_needs_the_wallpapers_own_consent_and_location() {
        const object = view({Mode: "weather", WeatherSource: "manual", ManualScene: "fog", Intensity: 0.5});
        const scene = findChild(object, "nativeWallpaperScene");
        object.shellSettingsUrl = shellFile("live");
        tryVerify(() => object.shellValues.weatherSceneMode === "live");
        compare(scene.scene, "fog", "without its own location the wallpaper keeps its own scene");
        compare(scene.amount, 0.9);
        verify(scene.reducedMotion, "the shell's reduced motion only ever adds stillness");
        wait(30);
        compare(network.requests.length, 0);
        object.configuration = {Mode: "weather", WeatherSource: "manual", ManualScene: "fog", WeatherEnabled: true,
            LocationName: "서울", Latitude: 37.56, Longitude: 126.97};
        tryVerify(() => network.requests.length === 1);
        network.respond(0, forecast(61, true));
        compare(scene.scene, "rain");
    }
    function test_missing_newer_or_invalid_shell_values_fall_back_to_the_plugin() {
        const object = view({Mode: "weather", WeatherSource: "manual", ManualScene: "clear", Intensity: 0.4, Animated: false});
        const scene = findChild(object, "nativeWallpaperScene");
        const shell = findChild(object, "wallpaperShellSettings");
        for (const name of ["missing", "newer", "invalid"]) {
            object.shellSettingsUrl = shellFile("follow");
            tryCompare(scene, "scene", "snow");
            object.shellSettingsUrl = shellFile(name);
            tryCompare(scene, "scene", "clear", 5000, name);
            compare(Object.keys(shell.values).length, 0, name);
            compare(scene.amount, 0.4, name);
            verify(!scene.clockRunning, name);
        }
        compare(shell.parse("x".repeat(shell.maxBytes + 1)), ({}));
        compare(Object.keys(shell.parse("{not json")).length, 0);
        compare(shell.parse('{"weatherIntensity": 55}').weatherIntensity, 55, "an unversioned file still contributes valid keys");
    }
    function luminance(color) {
        function linear(value) { return value <= 0.04045 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4); }
        return 0.2126 * linear(color.r) + 0.7152 * linear(color.g) + 0.0722 * linear(color.b);
    }
    function test_clock_tint_handles_light_and_dark_text_over_extreme_frames() {
        const object = view({Mode: "animation"});
        for (const palette of ["Strawberry", "Cream", "Lavender", "Mint"]) {
            object.configuration = {Mode: "animation", Palette: palette};
            for (const text of ["#eff0f1", "#232629"]) {
                object.clockColor = text;
                const worst = object.lightClock ? 1 : 0;
                const shade = object.scrimColor;
                const amount = object.scrimOpacity;
                const background = Qt.rgba(shade.r * amount + worst * (1 - amount), shade.g * amount + worst * (1 - amount), shade.b * amount + worst * (1 - amount), 1);
                const first = luminance(object.clockColor); const second = luminance(background);
                const ratio = (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
                verify(ratio >= 4.5, palette + " " + text + " contrast " + ratio);
            }
            object.configuration = {Mode: "weather", Palette: palette, ProtectClock: false, ReducedMotion: true};
            compare(object.scrimOpacity, 0);
            const scene = findChild(object, "nativeWallpaperScene");
            verify(!scene.clockRunning);
            compare(scene.paper.toString(), object.scenePalette.view.toLowerCase());
        }
    }
    function test_gif_pauses_for_hidden_and_reduced_motion_without_loading_video() {
        const object = createTemporaryObject(animationComponent, test, {source: Qt.resolvedUrl("../fixtures/wallpaper-motion.gif").toString()});
        verify(object !== null);
        tryCompare(object, "ready", true);
        const gif = findChild(object, "wallpaperGif");
        compare(gif.frameCount, 2);
        frames.target = gif; frames.clear();
        tryVerify(() => frames.count > 1, 1500);
        compare(object.videoComponent, null);
        object.reducedMotion = true;
        compare(gif.paused, true);
        const held = gif.currentFrame;
        wait(250);
        compare(gif.currentFrame, held);
        object.reducedMotion = false;
        object.visible = false;
        compare(gif.paused, true);
        object.visible = true;
        object.active = false;
        compare(gif.paused, true);
        object.active = true;
        object.animated = false;
        compare(gif.paused, true);
        gif.playing = false;
        object.animated = true;
        compare(gif.playing, true, "resume also restarts a GIF that exhausted its own loop count");
        object.source = "https://example.org/remote.gif";
        compare(object.errorCode, "local-only");
        compare(gif.source.toString(), "");
        compare(object.videoComponent, null);
        frames.target = null;
    }
    function test_missing_optional_video_component_has_artwork_fallback() {
        const object = view({Mode: "animation"});
        object.animatedWallpaper.videoComponent = Qt.createComponent(Qt.resolvedUrl("unavailable-optional-video.qml"));
        object.configuration = {Mode: "animation", AnimationSource: "/tmp/local-video.webm"};
        tryCompare(object.animatedWallpaper, "errorCode", "video-unavailable");
        verify(!object.animatedWallpaper.ready);
        compare(findChild(object, "wallpaperVideoLoader").item, null);
        tryCompare(findChild(object, "wallpaperArtwork"), "status", Image.Ready);
    }
    function test_native_settings_search_is_explicit_and_keyboard_reveals_bottom_controls() {
        const settings = createTemporaryObject(settingsComponent, test);
        verify(settings !== null);
        compare(settings.cfg_Mode, "artwork");
        compare(settings.cfg_WeatherEnabled, false);
        settings.cfg_Mode = "weather";
        settings.cfg_WeatherSource = "live";
        const consent = findChild(settings, "wallpaperWeatherConsent");
        const search = findChild(settings, "wallpaperLocationSearch");
        const button = findChild(settings, "wallpaperSearchButton");
        verify(!search.enabled);
        focusAndActivate(consent, settings);
        verify(settings.cfg_WeatherEnabled);
        search.text = "서울";
        wait(30);
        compare(network.requests.length, 0, "typing does not send requests");
        focusAndActivate(button, settings);
        compare(network.requests.length, 1);
        network.respond(0, {results: [{id: 1, name: "서울", admin1: "서울특별시", country: "대한민국", latitude: 37.56, longitude: 126.97}]});
        const result = findChild(settings, "wallpaperLocation_1");
        verify(result.height >= 48, "location results keep a 48px touch target");
        focusAndActivate(result, settings);
        verify(settings.locationValid);
        compare(settings.cfg_Latitude, 37.56);
        compare(network.requests.length, 1, "native configuration preview never requests a forecast");
        const reduced = findChild(settings, "wallpaperReducedMotion");
        focusAndActivate(reduced, settings);
        verify(settings.cfg_ReducedMotion);
        const point = reduced.mapToItem(settings, 0, 0);
        verify(point.y >= 0 && point.y + reduced.height <= settings.height, "bottom checkbox fully visible after keyboard focus");
        verify(!settings.previewActive, "the preview is now outside the scroll viewport");
        verify(!findChild(settings, "wallpaperScenePreview").clockRunning, "an offscreen preview stops animating");
        verify(reduced.height >= 48 && consent.height >= 48 && button.height >= 48);
        focusAndActivate(findChild(settings, "wallpaperForgetLocation"), settings);
        verify(!settings.locationValid);
        compare(settings.cfg_Latitude, 91);
        compare(settings.cfg_Longitude, 181);
    }
    function test_native_config_wrapper_exposes_kconfig_properties() {
        const component = Qt.createComponent(Qt.resolvedUrl("../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/config.qml"));
        compare(component.status, Component.Ready, component.errorString());
        const settings = createTemporaryObject(component, test, {width: 400, height: 400});
        verify(settings !== null);
        compare(settings.cfg_Mode, "artwork");
        compare(settings.cfg_Palette, "Strawberry");
        compare(settings.cfg_WeatherEnabled, false);
        compare(settings.cfg_LocationName, "");
        settings.cfg_AnimationSource = "https://example.org/remote.mp4";
        settings.cfg_Mode = "animation";
        compare(findChild(settings, "wallpaperAnimationPreview").errorCode, "local-only");
        verify(findChild(settings, "wallpaperAnimationStatus").text.length > 20);
    }
}
