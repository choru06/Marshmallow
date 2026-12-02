// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "WeatherLogic.js" as Logic

// This object has no desktop-service dependency. Requests start only after a
// named location is selected and the host enables weather; search is explicit.
QtObject {
    id: weather
    property bool enabled: false
    property real latitude: 0
    property real longitude: 0
    property string locationName: ""
    property string units: "celsius"
    // Injectable get(url, callback(status, body)) -> {abort()} transport.
    property var transport: null
    property var data: null
    readonly property bool dataValid: data !== null
    property bool loading: false
    property string error: ""
    property var results: []
    property bool searching: false
    property string searchError: ""
    property string searchedQuery: ""
    readonly property string providerName: "Open-Meteo"
    readonly property string providerUrl: "https://open-meteo.com/"
    readonly property string attribution: "Open-Meteo · 기상 모델 기반"
    readonly property bool locationValid: locationName.trim() !== "" && Logic.validCoordinates(latitude, longitude)
    readonly property string locationKey: locationValid ? latitude.toFixed(5) + "," + longitude.toFixed(5) + ":" + locationName : ""
    readonly property bool stale: data !== null && (error !== "" || clockNow - data.fetchedAt > 60 * 60 * 1000 || clockNow - data.updatedAt > 90 * 60 * 1000)
    property double clockNow: Date.now()
    property string loadedLocation: ""
    property int forecastToken: 0
    property int searchToken: 0
    property var forecastRequest: null
    property var searchRequest: null
    property bool ready: false

    function get(url, callback) {
        if (transport && typeof transport.get === "function") return transport.get(url, callback);
        const xhr = new XMLHttpRequest();
        xhr.onreadystatechange = function () {
            if (xhr.readyState === XMLHttpRequest.DONE) callback(xhr.status, xhr.responseText);
        };
        xhr.open("GET", url);
        xhr.send();
        return {abort: function () { xhr.onreadystatechange = null; xhr.abort(); }};
    }
    function abortForecast() {
        forecastToken++;
        const active = forecastRequest;
        forecastRequest = null;
        loading = false;
        forecastDeadline.stop();
        if (active && typeof active.abort === "function") active.abort();
    }
    function abortSearch() {
        searchToken++;
        const active = searchRequest;
        searchRequest = null;
        searching = false;
        searchDeadline.stop();
        if (active && typeof active.abort === "function") active.abort();
    }
    function configure() {
        if (!ready) return;
        const changed = loadedLocation !== locationKey;
        if (!enabled || !locationValid || changed) {
            abortForecast();
            data = null;
            error = "";
            loadedLocation = locationKey;
        }
        if (enabled && locationValid && (changed || !data)) refresh();
    }
    function refresh() {
        if (!enabled || !locationValid || loading) return false;
        const key = locationKey;
        const token = ++forecastToken;
        loadedLocation = key;
        loading = true;
        error = "";
        forecastDeadline.restart();
        try {
            const active = get(Logic.forecastUrl(latitude, longitude), (status, body) => {
                if (token !== weather.forecastToken || !weather.enabled || key !== weather.locationKey) return;
                weather.forecastRequest = null;
                weather.loading = false;
                forecastDeadline.stop();
                weather.clockNow = Date.now();
                const parsed = status >= 200 && status < 300 ? Logic.parseCurrent(body, weather.clockNow) : null;
                if (parsed) {
                    weather.data = parsed;
                    weather.error = "";
                } else {
                    weather.error = "날씨를 가져오지 못했습니다. 연결을 확인하고 다시 시도해 주세요.";
                }
            });
            // A fixture or a cache can complete synchronously during get().
            if (loading && token === forecastToken) forecastRequest = active;
        } catch (_) {
            loading = false;
            forecastDeadline.stop();
            error = "날씨 서비스에 연결하지 못했습니다.";
        }
        return true;
    }
    function search(query) {
        abortSearch();
        results = [];
        searchedQuery = Logic.safeText(query, 80);
        const url = Logic.searchUrl(searchedQuery);
        if (!url) { searchError = "도시나 지역 이름을 두 글자 이상 입력해 주세요."; return false; }
        const token = ++searchToken;
        searching = true;
        searchError = "";
        searchDeadline.restart();
        try {
            const active = get(url, (status, body) => {
                if (token !== weather.searchToken) return;
                weather.searchRequest = null;
                weather.searching = false;
                searchDeadline.stop();
                const parsed = status >= 200 && status < 300 ? Logic.parseLocations(body) : null;
                if (parsed !== null) {
                    weather.results = parsed;
                    weather.searchError = parsed.length ? "" : "찾은 지역이 없습니다. 도시 이름이나 국가를 함께 입력해 보세요.";
                } else weather.searchError = "지역을 검색하지 못했습니다. 연결을 확인하고 다시 시도해 주세요.";
            });
            if (searching && token === searchToken) searchRequest = active;
        } catch (_) {
            searching = false;
            searchDeadline.stop();
            searchError = "지역 검색 서비스에 연결하지 못했습니다.";
        }
        return true;
    }
    function scheduleConfigure() { if (ready) Qt.callLater(weather.configure); }
    onLocationKeyChanged: scheduleConfigure()
    onEnabledChanged: {
        if (!enabled) {
            abortForecast();
            abortSearch();
            data = null;
            results = [];
            error = "";
            searchError = "";
        }
        scheduleConfigure();
    }
    Component.onCompleted: { ready = true; scheduleConfigure(); }
    Component.onDestruction: { abortForecast(); abortSearch(); }

    property QtObject forecastTimeout: Timer {
        id: forecastDeadline
        objectName: "weatherRequestTimeout"
        interval: 15000
        onTriggered: {
            if (!weather.loading) return;
            weather.abortForecast();
            weather.error = "날씨 서비스 응답이 늦습니다. 잠시 후 다시 시도해 주세요.";
        }
    }
    property QtObject searchTimeout: Timer {
        id: searchDeadline
        objectName: "weatherSearchTimeout"
        interval: 15000
        onTriggered: {
            if (!weather.searching) return;
            weather.abortSearch();
            weather.searchError = "지역 검색 응답이 늦습니다. 잠시 후 다시 시도해 주세요.";
        }
    }
    property QtObject refreshTimer: Timer {
        interval: 30 * 60 * 1000
        running: weather.enabled && weather.locationValid
        repeat: true
        onTriggered: weather.refresh()
    }
    property QtObject ageTimer: Timer {
        interval: 60000
        running: weather.enabled && weather.data !== null
        repeat: true
        onTriggered: weather.clockNow = Date.now()
    }
}
