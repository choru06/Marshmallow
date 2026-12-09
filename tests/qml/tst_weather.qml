// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/weather" as Weather
import "../../companion-shell/weather/WeatherLogic.js" as Logic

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
    Component { id: settingsFactory; Shell.WeatherSettings { width: 400 } }
    Component { id: widgetFactory; Shell.WeatherWidget { width: 180 } }
    QtObject {
        id: memoryCache
        property var saved: ({})
        property var saves: []
        function load(key) { return saved[key] || null; }
        function save(key, reading) { saves = saves.concat([key]); const next = {}; if (key) next[key] = reading; saved = next; }
    }
    Component {
        id: cachedProviderFactory
        Weather.WeatherProvider {
            enabled: true
            latitude: 37.566
            longitude: 126.978
            locationName: "서울"
            transport: network
            cache: memoryCache
        }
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
            findChild(weather, "weatherWakeRetry").stop();
            weather.wakeRetry = -1;
            findChild(settings, "weatherSettingsWidget").visible = true;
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
            const search = findChild(settings, "weatherLocationSearch");
            search.text = "서울";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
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
        function test_last_reading_is_shown_after_a_restart_until_a_new_one_arrives() {
            memoryCache.saved = {};
            memoryCache.saves = [];
            let provider = createTemporaryObject(cachedProviderFactory, root);
            wait(30);
            compare(provider.dataValid, false);
            compare(network.requests.length, 1);
            network.respond(0, forecast(61, 4));
            verify(provider.dataValid);
            compare(memoryCache.saves.length, 1);
            const key = provider.locationKey;
            verify(memoryCache.saved[key].temperature === 4);
            // A restart: the kept reading is shown at once while a new one is fetched.
            provider.destroy();
            wait(0);
            network.requests = [];
            provider = createTemporaryObject(cachedProviderFactory, root);
            wait(30);
            verify(provider.dataValid, "no empty 받는 중 after a restart");
            compare(provider.data.temperature, 4);
            compare(provider.stale, false, "a reading from minutes ago is current");
            compare(network.requests.length, 1, "and a fresh reading is still requested");
            provider.destroy();
            wait(0);
            // An hour-old reading is shown but marked old; a tampered one is ignored.
            const old = Object.assign({}, memoryCache.saved[key]);
            old.fetchedAt = Date.now() - 2 * 60 * 60 * 1000;
            old.updatedAt = old.fetchedAt;
            memoryCache.saved = ({[key]: old});
            network.requests = [];
            provider = createTemporaryObject(cachedProviderFactory, root);
            wait(30);
            verify(provider.dataValid);
            compare(provider.stale, true);
            provider.destroy();
            wait(0);
            memoryCache.saved = ({[key]: {temperature: "4", code: 61, isDay: true, updatedAt: Date.now(), fetchedAt: Date.now()}});
            network.requests = [];
            provider = createTemporaryObject(cachedProviderFactory, root);
            wait(30);
            compare(provider.dataValid, false, "a reading that does not validate is not shown");
            // Turning weather off forgets the kept reading.
            provider.enabled = false;
            compare(memoryCache.saves[memoryCache.saves.length - 1], "");
            compare(Object.keys(memoryCache.saved).length, 0);
            network.requests = [];
        }
        function test_config_keeps_the_reading_in_its_own_cache_file() {
            const file = findChild(config, "weatherCacheFile");
            verify(file.path.endsWith("/marshmallow-touch-weather.json"));
            verify(file.path !== config.settingsPath);
            compare(config.weatherCache.load("37.56600,126.97800:서울"), null);
            const reading = {temperature: 3, code: 0, isDay: true, updatedAt: Date.now(), fetchedAt: Date.now()};
            config.weatherCache.save("37.56600,126.97800:서울", reading);
            file.finishSave();
            compare(config.weatherCache.load("37.56600,126.97800:서울").temperature, 3);
            compare(config.weatherCache.load("0.00000,0.00000:다른 곳"), null, "only for the same place");
            compare(JSON.parse(store.persistedText || "{}").weatherCache, undefined, "never in the settings file");
            config.weatherCache.save("", null);
            file.finishSave();
            compare(config.weatherCache.load("37.56600,126.97800:서울"), null);
            file.persistedText = "";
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
            // Every measure follows the choice, not only temperature (P17).
            const texts = () => findChild(settings, "weatherSettingsWidget").children
                .filter(item => item.hasOwnProperty("columns")).map(grid => grid.children.map(child => child.text || "").join(" ")).join(" ");
            compare(Logic.windText(16.09344, "fahrenheit"), "10 mph");
            compare(Logic.windText(12, "celsius"), "12 km/h");
            compare(Logic.amountText(25.4, "mm", "fahrenheit"), "1.00 in");
            compare(Logic.amountText(2.54, "cm", "fahrenheit"), "1.00 in");
            compare(Logic.amountText(0.3, "mm", "celsius"), "0.3 mm");
            verify(texts().indexOf("mph") >= 0, texts());
            verify(texts().indexOf("km/h") < 0);
            config.weatherUnits = "celsius";
            verify(texts().indexOf("km/h") >= 0);
            // The forecast time says it is this device's clock (P36).
            verify(findChild(settings, "weatherStatus").text.indexOf("이 기기 시각") >= 0);
        }
        function test_closing_the_page_clears_an_old_search() {
            const page = createTemporaryObject(settingsFactory, root, {theme: config, weather: weather});
            weather.searchedQuery = "없는곳";
            weather.searchError = "찾은 지역이 없습니다.";
            weather.results = [{id: "1", name: "서울", label: "서울 · 대한민국", latitude: 37.566, longitude: 126.978}];
            page.destroy();
            wait(0);
            compare(weather.searchError, "");
            compare(weather.results.length, 0);
            compare(weather.searchedQuery, "");
        }
        function test_observation_and_automatic_retry_preserve_truth_and_focus() {
            selectSaved();
            const widget = findChild(settings, "weatherSettingsWidget");
            const glyph = findChild(widget, "weatherObservationGlyph");
            const temperature = findChild(widget, "weatherTemperature");
            const status = findChild(widget, "weatherStatus");
            const retry = findChild(widget, "weatherRetry");
            compare(glyph.text, "");
            network.respond(0, forecast(0, 12));
            compare(glyph.text, "☀");
            verify(weather.refresh());
            network.respond(1, {error:true}, 503);
            retry.forceActiveFocus(Qt.TabFocusReason);
            verify(retry.activeFocus);
            findChild(weather, "weatherOfflineRetry").stop();
            verify(weather.refresh());
            verify(weather.stale);
            verify(status.text.startsWith("이전 날씨"));
            verify(temperature.Accessible.name.startsWith("이전 날씨"));
            verify(retry.visible && retry.busy && retry.activeFocus);
            keyClick(Qt.Key_Space);
            compare(network.requests.length, 3);
            network.respond(2, forecast(61, 4));
            tryCompare(retry, "visible", false);
            tryCompare(findChild(widget, "weatherRefresh"), "activeFocus", true);
            compare(glyph.text, "☂");
            verify(!weather.stale);
            verify(!temperature.Accessible.name.startsWith("이전 날씨"));
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "부산",
                weatherLatitude: 35.18, weatherLongitude: 129.07, animationsEnabled: false}));
            compare(glyph.text, "");
            verify(!retry.visible, "a new location does not inherit a retry button");
        }
        function test_weather_readout_reflows_before_hiding_digits() {
            selectSaved();
            network.respond(0, forecast(71, -35));
            const widget = createTemporaryObject(widgetFactory, root, {theme:config, weather:weather});
            verify(widget !== null);
            const row = findChild(widget, "weatherReadingRow");
            const readout = findChild(widget, "weatherTemperature");
            const refresh = findChild(widget, "weatherRefresh");
            const glyph = findChild(widget, "weatherObservationGlyph");
            compare(readout.text, "-35°C");
            const originalSize = readout.font.pixelSize;
            config.textScale = 1.5;
            tryVerify(() => readout.font.pixelSize > originalSize);
            tryCompare(row, "columns", 2);
            verify(readout.contentWidth <= readout.width + 1);
            verify(!readout.truncated);
            verify(refresh.width >= 48 && refresh.height >= 48);
            const refreshIdentity = refresh;
            widget.width = 500;
            tryCompare(row, "columns", 3);
            compare(findChild(widget, "weatherRefresh"), refreshIdentity);
            compare(findChild(widget, "weatherObservationGlyph"), glyph);
            widget.width = 100;
            tryCompare(row, "columns", 1);
            verify(!readout.truncated);
            verify(readout.contentWidth <= readout.width + 1);
            verify(refresh.mapToItem(row, refresh.width, 0).x <= row.width + 1);
            verify(readout.Accessible.name.includes("35"));
        }
        function test_sugar_weather_art_is_observed_and_respects_graphics_preferences() {
            selectSaved();
            const glyph = findChild(settings, "weatherObservationGlyph");
            const loader = findChild(glyph, "weatherArtLoader");
            const fallback = findChild(glyph, "weatherGlyphFallback");
            verify(glyph && loader && fallback);
            compare(glyph.art, null);
            compare(loader.active, false);
            network.respond(0, forecast(0, 12));
            tryVerify(() => loader.item !== null);
            compare(glyph.art.kind, "sun");
            verify(loader.item.glazed);
            config.glossStrength = 0;
            verify(!loader.item.glazed);
            config.glossStrength = 60;
            config.reduceTransparency = true;
            verify(!loader.item.glazed);
            config.reduceTransparency = false;
            config.highContrast = true;
            verify(!loader.item.glazed);
            compare(loader.item.outline, config.ink);
            config.highContrast = false;
            config.graphicsQuality = "simple";
            tryVerify(() => fallback.visible && loader.item === null);
            compare(glyph.text, "☀");
            config.graphicsQuality = "balanced";
            tryVerify(() => loader.item !== null);
            verify(weather.refresh());
            network.respond(1, forecast(73, 4));
            compare(glyph.art.kind, "snow");
            compare(glyph.text, "❄");
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "부산",
                weatherLatitude: 35.18, weatherLongitude: 129.07, animationsEnabled: false}));
            compare(glyph.art, null);
            compare(loader.active, false);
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
        function test_refresh_before_deferred_configure_never_relabels_old_weather() {
            selectSaved();
            network.respond(0, forecast(71, 12));
            verify(weather.dataValid);
            compare(findChild(settings, "weatherTemperature").text, "12°C");
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "부산",
                weatherLatitude: 35.18, weatherLongitude: 129.07, animationsEnabled: false}));
            // No event-loop turn: configure() is still queued. The widget
            // must not display the old temperature under the new name.
            verify(!weather.dataValid);
            compare(findChild(settings, "weatherTemperature").text, "—");
            verify(weather.refresh());
            compare(network.requests.length, 2);
            compare(weather.data, null);
            network.respond(1, {error: true}, 503);
            verify(!weather.dataValid);
            compare(findChild(settings, "weatherTemperature").text, "—");
            wait(30);
            verify(!weather.dataValid);
            compare(network.requests.length, 2, "deferred configure respects the retry deadline");
            verify(weather.error !== "");
        }
        function test_visibility_refresh_replaces_inflight_request_for_new_location() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            verify(weather.refresh());
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "부산",
                weatherLatitude: 35.18, weatherLongitude: 129.07, animationsEnabled: false}));
            verify(weather.refreshIfDue(), "new location is due even if the old one is loading and recent");
            verify(network.requests[1].aborted);
            compare(network.requests.length, 3);
            network.respond(1, forecast(0, 30));
            verify(!weather.dataValid);
            wait(30);
            compare(network.requests.length, 3, "deferred configure does not duplicate the request");
            network.respond(2, forecast(61, 5));
            verify(weather.dataValid);
            compare(findChild(settings, "weatherTemperature").text, "5°C");
        }
        function test_location_round_trip_invalidates_old_request_before_configure() {
            selectSaved();
            const originalKey = weather.locationKey;
            // Leave the first Seoul request in flight. Change to Busan and
            // back without letting the deferred configuration run.
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "부산",
                weatherLatitude: 35.18, weatherLongitude: 129.07, animationsEnabled: false}));
            verify(network.requests[0].aborted);
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: "서울",
                weatherLatitude: 37.566, weatherLongitude: 126.978, animationsEnabled: false}));
            compare(weather.locationKey, originalKey);
            compare(network.requests.length, 1, "intermediate coordinates never send requests");
            network.respond(0, forecast(71, 30));
            verify(!weather.dataValid);
            verify(!weather.loading);
            wait(30);
            compare(network.requests.length, 2);
            network.respond(1, forecast(0, 7));
            verify(weather.dataValid);
            compare(weather.data.temperature, 7);
        }
        function test_immediate_location_refresh_loads_only_matching_cache() {
            memoryCache.saved = {};
            memoryCache.saves = [];
            const provider = createTemporaryObject(cachedProviderFactory, root);
            wait(30);
            network.respond(0, forecast(0, 30));
            const cached = Object.assign({}, provider.data, {temperature: 5});
            const targetKey = "35.18000,129.07000:부산";
            memoryCache.saved = ({[targetKey]: cached});
            provider.latitude = 35.18;
            provider.longitude = 129.07;
            provider.locationName = "부산";
            compare(provider.data, null);
            compare(provider.locationKey, targetKey);
            verify(provider.refresh());
            compare(provider.data.temperature, 5);
            wait(30);
            compare(network.requests.length, 2);
            network.respond(1, {error: true}, 503);
            compare(provider.data.temperature, 5, "only this city's last reading is retained");
            verify(provider.stale);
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
        function test_editing_search_cancels_request_and_ignores_late_response() {
            const search = findChild(settings, "weatherLocationSearch");
            search.text = "서울";
            compare(network.requests.length, 0, "typing never sends a request");
            activate("weatherSearch");
            compare(network.requests.length, 1);
            verify(weather.searching);
            search.text = "부산";
            verify(network.requests[0].aborted);
            verify(!weather.searching);
            compare(weather.searchedQuery, "");
            compare(network.requests.length, 1);
            network.respond(0, {results: [location()]});
            compare(weather.results.length, 0);
            compare(findChild(settings, "weatherLocation_1835848"), null);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(network.requests.length, 2);
            verify(network.requests[1].url.includes(encodeURIComponent("부산")));
            network.respond(1, {results: [Object.assign(location("부산"), {id: 2, latitude: 35.18, longitude: 129.07})]});
            compare(weather.results.length, 1);
            keyClick(Qt.Key_Down);
            const result = findChild(settings, "weatherLocation_2");
            tryCompare(result, "activeFocus", true);
            keyClick(Qt.Key_Return);
            compare(config.pendingOptions.weatherLocationName.split(" · ")[0], "부산");
            compare(config.weatherEnabled, false, "forecast consent waits for the save");
            store.finishSave();
            wait(30);
            compare(config.weatherEnabled, true);
            compare(network.requests.length, 3);
        }
        function test_changed_or_cleared_query_cannot_select_previous_results() {
            const search = findChild(settings, "weatherLocationSearch");
            search.text = "서울";
            activate("weatherSearch");
            network.respond(0, {results: [location()]});
            const old = weather.results[0];
            verify(findChild(settings, "weatherLocation_1835848").visible);
            search.text = " 서울 ";
            compare(weather.results.length, 1, "equivalent normalized query retains results");
            compare(network.requests.length, 1);
            search.text = "부산";
            compare(weather.results.length, 0);
            verify(!settings.chooseLocation(old));
            compare(config.pendingOptions, null);
            search.text = "서울";
            compare(weather.results.length, 0, "retyping a past query does not resurrect results");
            activate("weatherSearch");
            network.respond(1, {results: [location()]});
            search.text = "";
            compare(weather.results.length, 0);
            verify(!settings.chooseLocation(old));
            compare(network.requests.length, 2);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(network.requests.length, 2);
        }
        function test_editing_search_clears_only_search_error() {
            const search = findChild(settings, "weatherLocationSearch");
            selectSaved();
            network.respond(0, forecast(0, 12));
            search.text = "없는곳";
            activate("weatherSearch");
            network.respond(1, {results: []});
            verify(weather.searchError !== "");
            verify(findChild(settings, "weatherSearchStatus").visible);
            search.text = "서울";
            compare(weather.searchError, "");
            compare(findChild(settings, "weatherSearchStatus").visible, false);
            compare(weather.data.temperature, 12);
            compare(config.weatherLocationName, "서울");
            compare(network.requests.length, 2);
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
        function test_wall_deadlines_and_duplicate_callbacks_cannot_publish() {
            selectSaved();
            network.respond(0,forecast(0,12));
            network.respond(0,forecast(0,30));
            compare(weather.data.temperature,12);
            verify(weather.refresh());
            weather.forecastStartedAt=Date.now()-16000;
            network.respond(1,forecast(0,35));
            compare(weather.data.temperature,12);
            verify(weather.stale && !weather.loading && network.requests[1].aborted);
            verify(weather.refresh());
            weather.forecastStartedAt=Date.now()+3600000;
            verify(!weather.refreshIfDue());
            verify(network.requests[2].aborted);
            network.respond(2,forecast(0,40));
            compare(weather.data.temperature,12);
            verify(weather.refresh());
            network.respond(3,forecast(0,8));
            compare(weather.data.temperature,8);
            verify(!weather.stale);
            verify(weather.search("서울"));
            network.respond(4,{results:[location("서울")]});
            network.respond(4,{results:[location("중복")]});
            compare(weather.results[0].name,"서울");
            verify(weather.search("부산"));
            weather.searchStartedAt=Date.now()-16000;
            network.respond(5,{results:[location("늦은 검색")]});
            compare(weather.results.length,0);
            verify(!weather.searching && weather.searchError.includes("늦습니다"));
            verify(network.requests[5].aborted);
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
        function test_scene_controls_are_ordinary_and_say_what_follows_them() {
            compare(findChild(settings, "weatherSceneTryToggle"), null);
            verify(findChild(settings, "weatherSceneChoices").visible);
            verify(findChild(settings, "weatherAnimationsToggle").visible);
            activate("weatherMode_rain");
            compare(config.editingOptions.weatherSceneMode, "rain");
            store.finishSave();
            const folded = findChild(settings, "weatherSceneReach");
            verify(!folded.visible, "the explanation starts folded");
            activate("weatherSceneReachToggle");
            verify(folded.visible);
            const reach = folded.text;
            verify(reach.includes("바탕화면") && reach.includes("잠금화면") && reach.includes("현재 날씨"));
            verify(!reach.includes("미리보기 전용"));
        }
        function suspend(hours) {
            // A suspend stops Qt's monotonic timers but not the wall clock.
            const gap = hours * 60 * 60 * 1000;
            weather.lastTickAt -= gap;
            weather.lastSuccessAt -= gap;
            weather.data = Object.assign({}, weather.data, {fetchedAt: weather.data.fetchedAt - gap});
        }
        function test_wake_refreshes_the_due_reading_and_retries_while_the_network_returns() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            weather.tick();
            compare(network.requests.length, 1, "an ordinary minute is not due");
            suspend(2);
            verify(weather.stale);
            weather.tick();
            compare(network.requests.length, 2, "the first tick after waking refreshes");
            compare(findChild(settings, "weatherStatus").text, "이전 날씨 · 날씨를 새로 받는 중…");
            network.respond(1, {error: true}, 503);
            const retry = findChild(weather, "weatherWakeRetry");
            verify(retry.running, "a failure right after waking is retried soon");
            compare(retry.interval, 20000);
            retry.stop();
            retry.triggered();
            compare(network.requests.length, 3);
            network.respond(2, forecast(3, 10));
            verify(!weather.stale);
            compare(weather.data.temperature, 10);
            verify(!retry.running);
            weather.tick();
            compare(network.requests.length, 3, "back to the 30-minute cadence");
        }
        function test_wake_rechecks_before_offline_retry_deadline_data() {
            return [{tag: "resume", backward: false, tick: false},
                    {tag: "clock-tick", backward: false, tick: true},
                    {tag: "clock-backward", backward: true, tick: false}];
        }
        function test_wake_rechecks_before_offline_retry_deadline(row) {
            selectSaved();
            network.respond(0, forecast(0, 12));
            // Simulate exhausted ordinary retry attempts without waiting.
            weather.retryStep = weather.retryDelays.length - 1;
            verify(weather.refresh());
            network.respond(1, {error: true}, 503);
            const offline = findChild(weather, "weatherOfflineRetry");
            const quick = findChild(weather, "weatherWakeRetry");
            compare(offline.interval, 1800000);
            verify(offline.running);
            verify(!weather.refreshIfDue(), "ordinary visibility respects backoff");
            compare(network.requests.length, 2);
            if (row.backward) {
                weather.lastTickAt = Date.now() + 3600000;
                weather.lastSuccessAt = Date.now() + 3600000;
                weather.nextRetryAt = Date.now() + 5400000;
            } else {
                weather.lastTickAt = Date.now() - 5 * 60000;
            }
            verify(weather.nextRetryAt > Date.now());
            if (row.tick) weather.tick();
            else verify(weather.refreshIfDue());
            compare(network.requests.length, 3, "wake gets one immediate attempt");
            verify(!offline.running);
            verify(!weather.refreshIfDue(), "in-flight request is not duplicated");
            network.respond(2, {error: true}, 503);
            verify(quick.running);
            compare(quick.interval, 20000);
            weather.tick();
            verify(!weather.refreshIfDue(), "wake retry budget remains bounded");
            compare(network.requests.length, 3);
            quick.stop();
            quick.triggered();
            compare(network.requests.length, 4);
            network.respond(3, forecast(1, 17));
            compare(weather.data.temperature, 17);
            compare(weather.nextRetryAt, 0);
            compare(weather.wakeRetry, -1);
            verify(!quick.running);
            verify(!weather.refreshIfDue(), "success restores normal cadence");
        }
        function test_offline_failures_back_off_and_a_success_restores_regular_cadence() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            const successAt = weather.lastSuccessAt;
            const retry = findChild(weather, "weatherOfflineRetry");
            const delays = [60000, 180000, 600000, 1800000, 1800000];
            verify(weather.refresh());
            for (let i = 0; i < delays.length; i++) {
                network.respond(i + 1, {error: true}, 503);
                compare(weather.lastSuccessAt, successAt);
                compare(weather.data.temperature, 12);
                verify(weather.stale);
                verify(retry.running);
                compare(retry.interval, delays[i]);
                verify(!weather.due(weather.nextRetryAt - 1));
                verify(weather.due(weather.nextRetryAt));
                verify(!weather.refreshIfDue(), "visibility and clock checks honor the delay");
                retry.stop();
                retry.triggered();
                compare(network.requests.length, i + 3);
            }
            network.respond(delays.length + 1, forecast(1, 17));
            verify(!retry.running);
            compare(weather.nextRetryAt, 0);
            compare(weather.retryStep, 0);
            compare(weather.data.temperature, 17);
            verify(!weather.due(weather.lastSuccessAt + weather.refreshInterval - 1));
            verify(weather.due(weather.lastSuccessAt + weather.refreshInterval));
            verify(weather.refresh());
            network.respond(network.requests.length - 1, {error: true}, 503);
            compare(retry.interval, delays[0]);
            config.weatherEnabled = false;
            verify(!retry.running);
            compare(weather.nextRetryAt, 0);
        }
        function test_wake_retries_are_bounded_and_need_consent_and_location() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            suspend(1);
            weather.tick();
            const retry = findChild(weather, "weatherWakeRetry");
            const delays = [20000, 60000, 180000];
            for (let index = 0; index < delays.length; index++) {
                network.respond(network.requests.length - 1, {error: true}, 503);
                verify(retry.running);
                compare(retry.interval, delays[index]);
                retry.stop();
                retry.triggered();
            }
            compare(network.requests.length, 5);
            network.respond(4, {error: true}, 503);
            verify(!retry.running, "after three quick retries only the 30-minute cadence remains");
            compare(weather.data.temperature, 12, "the old reading is kept and marked");
            verify(findChild(settings, "weatherStatus").text.startsWith("이전 날씨"));
            weather.tick();
            compare(network.requests.length, 5);
            config.weatherEnabled = false;
            weather.lastSuccessAt -= 2 * 60 * 60 * 1000;
            weather.lastTickAt -= 2 * 60 * 60 * 1000;
            weather.tick();
            verify(!weather.refreshIfDue());
            compare(network.requests.length, 5, "no request without weather enabled");
        }
        function test_widget_coming_into_view_catches_up_only_when_due() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            const widget = findChild(settings, "weatherSettingsWidget");
            widget.visible = false;
            widget.visible = true;
            compare(network.requests.length, 1, "a fresh reading is not refetched");
            widget.visible = false;
            suspend(1);
            widget.visible = true;
            compare(network.requests.length, 2);
            network.respond(1, forecast(0, 9));
        }
        function test_widget_waking_before_clock_tick_keeps_reconnect_retries_bounded() {
            selectSaved();
            network.respond(0, forecast(0, 12));
            const widget = findChild(settings, "weatherSettingsWidget");
            const retry = findChild(weather, "weatherWakeRetry");
            widget.visible = false;
            suspend(2);
            widget.visible = true;
            compare(network.requests.length, 2, "visibility refreshes before the first clock tick");
            network.respond(1, {error: true}, 503);
            verify(retry.running, "the visibility-triggered wake request also retries after reconnect failure");
            weather.tick();
            compare(network.requests.length, 2, "the clock does not send another immediate request");
            const delays = [20000, 60000, 180000];
            for (let index = 0; index < delays.length; index++) {
                verify(retry.running);
                compare(retry.interval, delays[index]);
                widget.visible = false;
                widget.visible = true;
                compare(network.requests.length, 2 + index, "visibility changes do not restart the wake budget");
                retry.stop();
                retry.triggered();
                compare(network.requests.length, 3 + index);
                network.respond(2 + index, {error: true}, 503);
                weather.tick();
            }
            verify(!retry.running, "only three quick retries are allowed regardless of wake entry point");
            compare(weather.data.temperature, 12, "the previous reading is preserved");
            widget.visible = false;
            widget.visible = true;
            weather.tick();
            compare(network.requests.length, 5, "the normal cadence resumes after the retry budget");
        }
        function test_widget_states_each_say_what_happened_and_offer_the_next_action() {
            const widget = findChild(settings, "weatherSettingsWidget");
            const condition = findChild(widget, "weatherCondition");
            const configure = findChild(widget, "weatherConfigure");
            const retry = findChild(widget, "weatherRetry");
            // No location.
            compare(widget.view, "unset");
            compare(condition.text, "지역을 고르면 날씨가 나옵니다.");
            compare(configure.text, "지역 고르기");
            verify(configure.strong);
            verify(!retry.visible);
            // A saved place with weather use off: the switch, not a search.
            config.applyOptions(config.normalized({weatherEnabled: false, weatherLocationName: "서울",
                weatherLatitude: 37.566, weatherLongitude: 126.978, animationsEnabled: false}));
            wait(30);
            compare(widget.view, "off");
            compare(condition.text, "날씨 사용이 꺼져 있습니다.");
            compare(configure.text, "설정 열기");
            verify(configure.strong);
            verify(!retry.visible);
            activate("weatherConfigure");
            tryCompare(findChild(settings, "weatherEnabledToggle"), "activeFocus", true);
            compare(network.requests.length, 0, "explaining the off state sends nothing");
            // Loading, then a failure with nothing to show.
            selectSaved();
            compare(widget.view, "loading");
            compare(condition.text, "날씨를 받는 중…");
            verify(!retry.visible);
            compare(configure.text, "지역");
            verify(!configure.strong);
            network.respond(0, {error: true}, 503);
            compare(widget.view, "offline");
            verify(retry.visible);
            verify(retry.strong, "retrying is the one primary action when offline");
            verify(retry.width >= 48 && retry.height >= 48);
            compare(findChild(widget, "weatherStatus").text, weather.error);
            findChild(weather, "weatherOfflineRetry").stop();
            activate("weatherRetry");
            compare(network.requests.length, 2);
            verify(retry.visible && retry.busy, "it stays while its own retry runs");
            compare(retry.text, "받는 중…");
            verify(retry.activeFocus);
            keyClick(Qt.Key_Space);
            compare(network.requests.length, 2, "pressing again does not send another request");
            network.respond(1, forecast(0, 3));
            compare(widget.view, "ready");
            tryCompare(retry, "visible", false);
            tryCompare(findChild(widget, "weatherRefresh"), "activeFocus", true);
            // A failure that keeps the old reading still offers a retry.
            verify(weather.refresh());
            network.respond(2, {error: true}, 503);
            compare(widget.view, "ready");
            verify(retry.visible);
            verify(!retry.strong);
            findChild(weather, "weatherOfflineRetry").stop();
        }
        function test_manual_refresh_keeps_keyboard_focus_and_blocks_duplicate_requests() {
            selectSaved();
            network.respond(0, forecast(0, 3));
            const refresh = activate("weatherRefresh");
            compare(network.requests.length, 2);
            verify(weather.loading);
            verify(refresh.enabled && refresh.activeFocus);
            compare(refresh.Accessible.name, "날씨를 새로 받는 중");
            keyClick(Qt.Key_Return);
            keyClick(Qt.Key_Space);
            compare(network.requests.length, 2);
            network.respond(1, forecast(61, 5));
            verify(refresh.activeFocus);
            compare(refresh.Accessible.name, "날씨 새로 고침");
            compare(weather.data.temperature, 5);
            keyClick(Qt.Key_Return);
            compare(network.requests.length, 3);
            network.respond(2, {error: true}, 503);
            verify(refresh.activeFocus);
            compare(refresh.Accessible.name, "날씨 새로 고침");
            verify(findChild(settings, "weatherRetry").visible);
            findChild(weather, "weatherOfflineRetry").stop();
            keyClick(Qt.Key_Space);
            compare(network.requests.length, 4);
            network.respond(3, forecast(0, 7));
            verify(refresh.activeFocus);
            compare(weather.data.temperature, 7);
            config.applyOptions(config.normalized({weatherEnabled: false, weatherLocationName: "서울",
                weatherLatitude: 37.566, weatherLongitude: 126.978, animationsEnabled: false}));
            verify(!refresh.enabled);
            compare(network.requests.length, 4);
        }
        function test_widget_says_how_long_ago_it_updated_and_speaks_one_sentence() {
            selectSaved();
            network.respond(0, forecast(0, 3));
            const widget = findChild(settings, "weatherSettingsWidget");
            const status = findChild(widget, "weatherStatus");
            verify(status.text.startsWith("방금 갱신 · 예보 기준"), status.text);
            verify(status.text.indexOf("이 기기 시각") >= 0);
            // The provider's minute clock moves the label; no extra timer.
            weather.clockNow = weather.data.fetchedAt + 10 * 60 * 1000 + 5000;
            verify(status.text.startsWith("10분 전 갱신 · "), status.text);
            weather.clockNow = weather.data.fetchedAt + 2 * 60 * 60 * 1000;
            verify(weather.stale);
            compare(status.text, "이전 날씨 · 2시간 전 갱신 · 새로 고쳐 주세요.");
            weather.clockNow = Date.now();
            const temperature = findChild(widget, "weatherTemperature");
            compare(temperature.Accessible.name, "서울, 맑음, 3도, 체감 1도");
            verify(findChild(widget, "weatherCondition").Accessible.ignored, "not read twice");
            verify(findChild(widget, "weatherPlace").Accessible.ignored);
            // The compact card shows feels-like and wind on one extra line.
            const line = findChild(widget, "weatherDetailLine");
            verify(line.visible);
            compare(line.text, "체감 1°C · 바람 12 km/h · 강수 0.3 mm");
            config.weatherUnits = "fahrenheit";
            compare(temperature.Accessible.name, "서울, 맑음, 화씨 37도, 체감 화씨 34도");
            compare(line.text, "체감 34°F · 바람 7 mph · 강수 0.01 in");
            config.weatherUnits = "celsius";
        }
        function test_widget_fits_a_narrow_column_and_ends_a_long_place_name() {
            const longName = "타운스빌 · 퀸즐랜드 북부 해안 지역 행정 구역 · 오스트레일리아 연방";
            config.applyOptions(config.normalized({weatherEnabled: true, weatherLocationName: longName,
                weatherLatitude: -19.26, weatherLongitude: 146.81, animationsEnabled: false}));
            wait(30);
            network.respond(0, {error: true}, 503);
            findChild(weather, "weatherOfflineRetry").stop();
            scroll.width = 300;
            scroll.height = 600;
            wait(40);
            const widget = findChild(settings, "weatherSettingsWidget");
            const place = findChild(widget, "weatherPlace");
            verify(place.truncated, "a long place ends in an ellipsis");
            compare(place.lineCount, 1);
            for (const name of ["weatherPlace", "weatherRefresh", "weatherRetry", "weatherConfigure", "weatherStatus", "weatherCondition"]) {
                const item = findChild(widget, name);
                verify(item.visible, name + " shown");
                const point = item.mapToItem(widget, 0, 0);
                verify(point.x >= 0 && point.x + item.width <= widget.width + 1, name + " fits in " + widget.width);
            }
            for (const name of ["weatherRefresh", "weatherRetry", "weatherConfigure"]) {
                const item = findChild(widget, name);
                verify(item.width >= 48 && item.height >= 48, name + " touch target");
            }
            weather.refresh();
            network.respond(1, forecast(0, 3));
            const temperature = findChild(widget, "weatherTemperature");
            verify(temperature.Accessible.name.startsWith("타운스빌, 퀸즐랜드 북부 해안 지역 행정 구역, 오스트레일리아 연방, 맑음"),
                "the spoken name is whole");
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
