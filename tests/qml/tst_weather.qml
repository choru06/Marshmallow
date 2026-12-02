// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather" as Weather
import "../../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather/WeatherLogic.js" as Logic

Item {
    id: root
    width: 820
    height: 900
    Shell.Config { id: config }
    QtObject {
        id: network
        property var requests: []
        function get(url, callback) {
            const request = {url: url, callback: callback, aborted: false};
            requests = requests.concat([request]);
            return {abort: function () { request.aborted = true; }};
        }
        function respond(index, payload, status) { requests[index].callback(status === undefined ? 200 : status, JSON.stringify(payload)); }
    }
    Weather.WeatherProvider {
        id: weather
        enabled: config.weatherEnabled
        latitude: config.weatherLatitude
        longitude: config.weatherLongitude
        locationName: config.weatherLocationName
        units: config.weatherUnits
        transport: network
    }
    Shell.FocusScrollView {
        id: scroll
        width: 780
        height: 860
        Shell.WeatherSettings { id: settings; width: scroll.availableWidth; theme: config; weather: weather }
    }
    SignalSpy { id: lockSettings; target: settings; signalName: "openLockScreenSettings" }
    SignalSpy { id: wallpaperSettings; target: settings; signalName: "openWallpaperSettings" }
    TestCase {
        name: "WeatherExperience"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")
        function forecast(code, temperature) {
            return {current_units: {temperature_2m: "°C", apparent_temperature: "°C", precipitation: "mm", snowfall: "cm", wind_speed_10m: "km/h"},
                current: {time: Math.floor(Date.now() / 1000) - 900, temperature_2m: temperature === undefined ? 4 : temperature,
                    apparent_temperature: 1, is_day: 1, weather_code: code === undefined ? 61 : code,
                    precipitation: 0.3, snowfall: 0, wind_speed_10m: 12}};
        }
        function location(name) { return {id: 1835848, name: name || "서울", admin1: "서울특별시", country: "대한민국", latitude: 37.566, longitude: 126.978}; }
        function selectSaved() {
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "서울", weatherLatitude: 37.566, weatherLongitude: 126.978, animationsEnabled: false}));
            wait(30);
        }
        function init() {
            weather.abortForecast();
            weather.abortSearch();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false}));
            config.settingsMessage = "";
            weather.data = null;
            weather.results = [];
            weather.searchError = "";
            weather.error = "";
            weather.loadedLocation = "";
            store.writeCount = 0;
            network.requests = [];
            lockSettings.clear();
            wallpaperSettings.clear();
            scroll.width = 780;
            scroll.height = 860;
            findChild(settings, "weatherLocationSearch").text = "";
            // Scene try-out controls are a second level (preview only).
            settings.sceneTryOpen = true;
            wait(30);
        }
        function activate(name) {
            const button = findChild(settings, name);
            verify(button !== null && button.enabled, name + " available");
            button.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return button;
        }
        function test_no_weather_request_without_an_explicit_saved_location() {
            compare(network.requests.length, 0);
            compare(findChild(settings, "weatherReadingRow").visible, false, "no empty temperature placeholder without a location");
            compare(findChild(settings, "weatherConfigure").strong, true, "choosing a location is the one primary action");
            verify(!weather.refresh());
            weather.search("서울");
            compare(network.requests.length, 1);
            verify(network.requests[0].url.startsWith("https://geocoding-api.open-meteo.com/"));
            network.respond(0, {results: [location()]});
            compare(weather.results.length, 1);
            compare(network.requests.length, 1, "search results do not choose a location");
            activate("weatherLocation_1835848");
            compare(config.weatherEnabled, false);
            compare(network.requests.length, 1, "unsaved permission does not request weather");
            store.failSave();
            compare(config.weatherEnabled, false);
            // The sheet footer shows settingsMessage; the page no longer repeats it.
            verify(config.settingsMessage.includes("저장하지 못했습니다"));
            compare(findChild(settings, "weatherSettingsStatus"), null);
            activate("weatherLocation_1835848");
            store.finishSave();
            wait(30);
            compare(network.requests.length, 2);
            verify(network.requests[1].url.startsWith("https://api.open-meteo.com/"));
        }
        function test_current_values_are_celsius_and_units_only_change_the_display() {
            selectSaved();
            compare(network.requests.length, 1);
            verify(network.requests[0].url.includes("timeformat=unixtime"));
            network.respond(0, forecast(73, 0));
            verify(weather.dataValid);
            compare(weather.data.sourceUnits, "celsius");
            compare(weather.data.snowfallUnits, "cm");
            compare(weather.data.windUnits, "kmh");
            compare(Logic.resolveScene("live", weather.data), "snow");
            compare(findChild(settings, "weatherTemperature").text, "0°C");
            compare(findChild(settings, "weatherReadingRow").visible, true);
            compare(findChild(settings, "weatherAttribution").text, "Open-Meteo");
            config.weatherUnits = "fahrenheit";
            compare(findChild(settings, "weatherTemperature").text, "32°F");
            compare(weather.data.temperature, 0);
            compare(network.requests.length, 1, "unit choice does not make another request");
            verify(!weather.stale);
        }
        function test_failed_refresh_keeps_old_data_and_marks_it_stale() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            weather.refresh();
            network.respond(1, {error: true}, 503);
            compare(weather.data.temperature, 12);
            verify(weather.stale);
            verify(weather.error !== "");
            verify(findChild(settings, "weatherStatus").text.startsWith("이전 날씨"));
            weather.refresh();
            network.respond(2, forecast(3, 10));
            verify(!weather.stale);
            compare(weather.data.temperature, 10);
        }
        function test_location_change_and_disabled_weather_abort_and_ignore_old_replies() {
            selectSaved();
            config.setOptions({weatherLatitude: 35.18, weatherLongitude: 129.07, weatherLocationName: "부산"});
            store.finishSave();
            wait(30);
            verify(network.requests[0].aborted);
            compare(network.requests.length, 2);
            network.respond(0, forecast(0, 30));
            compare(weather.data, null);
            network.respond(1, forecast(61, 5));
            compare(weather.data.temperature, 5);
            weather.refresh();
            config.weatherEnabled = false;
            verify(network.requests[2].aborted);
            compare(weather.data, null);
            network.respond(2, forecast(0, 35));
            compare(weather.data, null);
            verify(!weather.loading);
        }
        function test_search_races_timeouts_and_invalid_results_are_bounded() {
            verify(!weather.search("서"));
            compare(network.requests.length, 0);
            weather.search("서울");
            weather.search("부산");
            verify(network.requests[0].aborted);
            network.respond(0, {results: [location("오래된 검색")]});
            compare(weather.results.length, 0);
            network.respond(1, {results: [Object.assign(location("부산"), {id: 2}), {name: "잘못된 좌표", latitude: 999, longitude: 0}]});
            compare(weather.results.length, 1);
            compare(weather.results[0].name, "부산");
            weather.search("도쿄");
            const timeout = findChild(weather, "weatherSearchTimeout");
            compare(timeout.interval, 15000);
            timeout.triggered();
            verify(network.requests[2].aborted);
            verify(!weather.searching);
            verify(weather.searchError.includes("늦습니다"));
            network.respond(2, {results: [location("늦은 검색")]});
            compare(weather.results.length, 0);
        }
        function test_weather_timeout_and_invalid_temperature_do_not_become_zero() {
            selectSaved();
            const malformed = forecast();
            malformed.current.temperature_2m = null;
            network.respond(0, malformed);
            compare(weather.data, null);
            verify(weather.error !== "");
            weather.refresh();
            const timeout = findChild(weather, "weatherRequestTimeout");
            compare(timeout.interval, 15000);
            timeout.triggered();
            verify(network.requests[1].aborted);
            verify(!weather.loading);
            network.respond(1, forecast(0, 20));
            compare(weather.data, null);
        }
        function test_wmo_mapping_and_unit_validation_cover_rain_snow_sun_and_storm() {
            for (const code of [0, 1]) compare(Logic.sceneForCode(code), "clear");
            for (const code of [51, 57, 63, 67, 82]) compare(Logic.sceneForCode(code), "rain");
            for (const code of [71, 73, 75, 77, 85, 86]) compare(Logic.sceneForCode(code), "snow");
            for (const code of [95, 96, 97, 99]) compare(Logic.sceneForCode(code), "storm");
            compare(Logic.sceneForCode(48), "fog");
            compare(Logic.resolveScene("rain", {code: 0}), "rain");
            compare(Logic.resolveScene("live", null), "clear");
            compare(Logic.temperature(null, "fahrenheit"), null);
            compare(Logic.temperature(-40, "fahrenheit"), -40);
            const payload = forecast();
            payload.current_units.temperature_2m = "°F";
            compare(Logic.parseCurrent(payload, Date.now()), null);
            for (const code of [4, 10, 49, 62, 98])
                compare(Logic.parseCurrent(forecast(code), Date.now()), null, "unsupported WMO code " + code + " is rejected");
            verify(Logic.parseCurrent(forecast(97), Date.now()) !== null, "official heavy thunderstorm code is supported");
        }
        function test_manual_scene_is_not_fake_weather_and_small_targets_remain_reachable() {
            selectSaved();
            network.respond(0, forecast(0, 20));
            activate("weatherMode_snow");
            compare(config.editingOptions.weatherSceneMode, "snow");
            compare(weather.data.code, 0);
            compare(findChild(settings, "weatherScenePreview").scene, "snow");
            store.finishSave();
            config.reducedMotion = true;
            verify(findChild(settings, "weatherScenePreview").reducedMotion);
            scroll.width = 300;
            scroll.height = 320;
            wait(40);
            for (const name of ["weatherLocationSearch", "weatherSearch", "weatherEnabledToggle", "weatherMode_live", "weatherMode_snow", "weatherConfigure"]) {
                const item = findChild(settings, name);
                const point = item.mapToItem(settings, 0, 0);
                verify(item.width >= 48 && item.height >= 48, name + " touch target");
                verify(point.x >= 0 && point.x + item.width <= settings.width + 1, name + " fits in 300px");
            }
            const target = findChild(settings, "weatherConfigure");
            target.forceActiveFocus(Qt.TabFocusReason);
            wait(30);
            const point = target.mapToItem(scroll, 0, 0);
            verify(point.y >= 0 && point.y + target.height <= scroll.height, "last action stays reachable");
        }
        function test_scene_tryout_is_a_second_level_and_labelled_preview_only() {
            settings.sceneTryOpen = false;
            wait(30);
            verify(!findChild(settings, "weatherSceneChoices").visible);
            activate("weatherSceneTryToggle");
            verify(findChild(settings, "weatherSceneChoices").visible);
            activate("weatherMode_rain");
            compare(config.editingOptions.weatherSceneMode, "rain");
            store.finishSave();
        }
        function test_native_settings_and_attribution_have_explicit_touch_actions() {
            activate("weatherOpenLockScreen");
            compare(lockSettings.count, 1);
            activate("weatherOpenWallpaper");
            compare(wallpaperSettings.count, 1);
            compare(network.requests.length, 0, "opening native settings does not enable network weather");
            const provider = findChild(settings, "weatherProviderLink");
            verify(provider.width >= 48 && provider.height >= 48);
            verify(provider.text.includes("Open-Meteo"));
        }
    }
}
