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
    // Optional host cache of the last reading, so a restart shows it at once
    // (marked old by the usual age rules) instead of only "받는 중":
    // load(locationKey) -> reading or null; save(locationKey, reading); save("", null) forgets it.
    property var cache: null
    property var data: null
    readonly property bool dataValid: enabled && locationValid && loadedLocation === locationKey && data !== null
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
    property bool previousReadingStale: false
    // A refresh clears the error message, not the reliability of its old reading.
    readonly property bool stale: dataValid && (previousReadingStale || error !== "" || clockNow - data.fetchedAt > 60 * 60 * 1000 || clockNow - data.updatedAt > 90 * 60 * 1000)
    property double clockNow: Date.now()
    // Automatic refresh cadence. QTimer runs on the monotonic clock, which
    // stops during suspend, so due-ness is judged on the wall clock instead.
    readonly property int refreshInterval: 30 * 60 * 1000
    property double lastSuccessAt: 0
    property double nextRetryAt: 0
    readonly property var retryDelays: [60000, 180000, 600000, 1800000]
    property int retryStep: 0
    property double lastTickAt: 0
    // After a wake the network often reconnects a few seconds later. Only
    // then a failed refresh is retried a bounded number of times.
    readonly property var wakeRetryDelays: [20000, 60000, 180000]
    property int wakeRetry: -1
    property string loadedLocation: ""
    property int forecastToken: 0
    property int searchToken: 0
    property double forecastStartedAt: 0
    property double searchStartedAt: 0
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
        forecastStartedAt = 0;
        loading = false;
        forecastDeadline.stop();
        if (active && typeof active.abort === "function") active.abort();
    }
    function abortSearch() {
        searchToken++;
        const active = searchRequest;
        searchRequest = null;
        searchStartedAt = 0;
        searching = false;
        searchDeadline.stop();
        if (active && typeof active.abort === "function") active.abort();
    }
    function expireForecast() {
        if (!loading) return;
        abortForecast();
        error = "날씨 서비스 응답이 늦습니다. 잠시 후 다시 시도해 주세요.";
        scheduleRetry();
    }
    function expireSearch() {
        if (!searching) return;
        abortSearch();
        searchError = "지역 검색 응답이 늦습니다. 잠시 후 다시 시도해 주세요.";
    }
    // A manual/visibility refresh can run before the coalesced configure().
    // Reconcile first; never relabel the old reading with the new location.
    function invalidateLocation() {
        // Invalidate the token even when A -> B -> A occurs before configure.
        // Do not send a request for intermediate coordinates.
        abortForecast();
        resetBackoff();
        lastSuccessAt = 0;
        data = null;
        previousReadingStale = false;
        error = "";
        loadedLocation = "";
    }
    function reconcileLocation() {
        const changed = loadedLocation !== locationKey;
        if (!enabled || !locationValid || changed) {
            invalidateLocation();
            if (enabled && locationValid) {
                loadedLocation = locationKey;
                clockNow = Date.now();
                data = cachedReading();
            }
        }
        return changed;
    }
    function configure() {
        if (!ready) return;
        const changed = reconcileLocation();
        if (enabled && locationValid && (changed || (!data && nextRetryAt === 0))) refresh();
    }
    function refresh() {
        if (!enabled || !locationValid) return false;
        if (loadedLocation !== locationKey) reconcileLocation();
        if (loading) {
            if (Logic.requestFresh(forecastStartedAt,Date.now(),forecastDeadline.interval)) return false;
            observeWake(Date.now());
            expireForecast();
        }
        const key = locationKey;
        const token = ++forecastToken;
        previousReadingStale = stale;
        forecastStartedAt = Date.now();
        loading = true;
        error = "";
        wakeRetryTimer.stop();
        offlineRetryTimer.stop();
        forecastDeadline.restart();
        try {
            const active = get(Logic.forecastUrl(latitude, longitude), (status, body) => {
                if (token !== weather.forecastToken || !weather.loading || !weather.enabled || key !== weather.locationKey) return;
                const now = Date.now();
                if (!Logic.requestFresh(weather.forecastStartedAt,now,forecastDeadline.interval)) {
                    weather.clockNow = now;
                    weather.observeWake(now);
                    weather.expireForecast();
                    return;
                }
                weather.forecastToken++;
                weather.forecastStartedAt = 0;
                weather.forecastRequest = null;
                weather.loading = false;
                forecastDeadline.stop();
                weather.clockNow = now;
                const parsed = status >= 200 && status < 300 ? Logic.parseCurrent(body, weather.clockNow) : null;
                if (parsed) {
                    weather.data = parsed;
                    weather.previousReadingStale = false;
                    weather.storeReading(key, parsed);
                    weather.lastSuccessAt = weather.clockNow;
                    weather.error = "";
                    weather.resetBackoff();
                } else {
                    weather.error = "날씨를 가져오지 못했습니다. 연결을 확인하고 다시 시도해 주세요.";
                    weather.scheduleRetry();
                }
            });
            // A fixture or a cache can complete synchronously during get().
            if (loading && token === forecastToken) forecastRequest = active;
        } catch (_) {
            if (token !== forecastToken || !loading) return true;
            abortForecast();
            error = "날씨 서비스에 연결하지 못했습니다.";
            scheduleRetry();
        }
        return true;
    }
    function due(now) {
        if (nextRetryAt > 0) return now >= nextRetryAt;
        return now - lastSuccessAt >= refreshInterval || now < lastSuccessAt;
    }
    function observeWake(now) {
        const slept = enabled && locationValid && lastTickAt > 0
            && (now - lastTickAt > 3 * clockTimer.interval || now < lastTickAt);
        if (slept) {
            // Visibility can refresh before the minute tick. Consume this
            // wake once so its failure gets retries without resetting their
            // budget on later visibility changes or clock ticks.
            lastTickAt = now;
            wakeRetry = 0;
            // A retry deadline was computed before sleep or a wall-clock
            // correction. Give the restored connection one immediate attempt
            // instead of leaving the old monotonic retry timer in charge.
            if (!loading && nextRetryAt > 0) {
                wakeRetryTimer.stop();
                offlineRetryTimer.stop();
                nextRetryAt = now;
            }
        }
        return slept;
    }
    function refreshIfDue() {
        const now = Date.now();
        clockNow = now;
        observeWake(now);
        if (searching && !Logic.requestFresh(searchStartedAt,now,searchDeadline.interval)) expireSearch();
        if (loading && !Logic.requestFresh(forecastStartedAt,now,forecastDeadline.interval)) {
            expireForecast();
            return false;
        }
        if (!enabled || !locationValid) return false;
        if (loadedLocation !== locationKey) return refresh();
        if (loading || !due(now)) return false;
        return refresh();
    }
    // Called every minute. A wall-clock gap much longer than the tick means
    // the device slept (or the clock moved); arm the short wake retries.
    function tick() {
        const now = Date.now();
        const slept = observeWake(now);
        lastTickAt = now;
        if (!slept && !wakeRetryTimer.running && !loading) wakeRetry = -1;
        refreshIfDue();
    }
    function resetBackoff() {
        nextRetryAt = 0;
        retryStep = 0;
        wakeRetry = -1;
        wakeRetryTimer.stop();
        offlineRetryTimer.stop();
    }
    function scheduleRetry() {
        if (!enabled || !locationValid) return;
        const now = Date.now();
        if (wakeRetry >= 0 && wakeRetry < wakeRetryDelays.length) {
            wakeRetryTimer.interval = wakeRetryDelays[wakeRetry++];
            nextRetryAt = now + wakeRetryTimer.interval;
            wakeRetryTimer.restart();
        } else {
            if (wakeRetry >= wakeRetryDelays.length) retryStep = retryDelays.length - 1;
            wakeRetry = -1;
            offlineRetryTimer.interval = retryDelays[retryStep];
            nextRetryAt = now + offlineRetryTimer.interval;
            retryStep = Math.min(retryStep + 1, retryDelays.length - 1);
            offlineRetryTimer.restart();
        }
    }
    function search(query) {
        abortSearch();
        results = [];
        searchedQuery = Logic.safeText(query, 80);
        const url = Logic.searchUrl(searchedQuery);
        if (!url) { searchError = "도시나 지역 이름을 두 글자 이상 입력해 주세요."; return false; }
        const token = ++searchToken;
        searchStartedAt = Date.now();
        searching = true;
        searchError = "";
        searchDeadline.restart();
        try {
            const active = get(url, (status, body) => {
                if (token !== weather.searchToken || !weather.searching) return;
                if (!Logic.requestFresh(weather.searchStartedAt,Date.now(),searchDeadline.interval)) {
                    weather.expireSearch();
                    return;
                }
                weather.searchToken++;
                weather.searchStartedAt = 0;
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
            if (token !== searchToken || !searching) return true;
            abortSearch();
            searchError = "지역 검색 서비스에 연결하지 못했습니다.";
        }
        return true;
    }
    function cachedReading() {
        if (!cache || typeof cache.load !== "function") return null;
        try { return Logic.restoreReading(cache.load(locationKey), Date.now()); } catch (_) { return null; }
    }
    function storeReading(key, reading) {
        if (!cache || typeof cache.save !== "function") return;
        try { cache.save(key, reading); } catch (_) {}
    }
    function scheduleConfigure() { if (ready) Qt.callLater(weather.configure); }
    onLocationKeyChanged: {
        if (ready && loadedLocation !== locationKey) invalidateLocation();
        scheduleConfigure();
    }
    onEnabledChanged: {
        if (!enabled) {
            invalidateLocation();
            abortSearch();
            results = [];
            searchError = "";
            // Turned off: the device keeps no reading of that place.
            if (ready) storeReading("", null);
        }
        scheduleConfigure();
    }
    Component.onCompleted: { ready = true; scheduleConfigure(); }
    Component.onDestruction: { abortForecast(); abortSearch(); }

    property QtObject forecastTimeout: Timer {
        id: forecastDeadline
        objectName: "weatherRequestTimeout"
        interval: 15000
        onTriggered: weather.expireForecast()
    }
    property QtObject searchTimeout: Timer {
        id: searchDeadline
        objectName: "weatherSearchTimeout"
        interval: 15000
        onTriggered: weather.expireSearch()
    }
    // One cheap minute tick drives both the age display and the 30-minute
    // cadence, so a resume is noticed within a minute without extra polling.
    property QtObject clockTimer: Timer {
        id: clockTimer
        objectName: "weatherClock"
        interval: 60000
        running: weather.enabled && weather.locationValid
        repeat: true
        onRunningChanged: if (running) weather.lastTickAt = Date.now()
        onTriggered: weather.tick()
    }
    property QtObject wakeRetryTimer: Timer {
        id: wakeRetryTimer
        objectName: "weatherWakeRetry"
        onTriggered: if (weather.enabled && weather.locationValid && !weather.loading) weather.refresh()
    }
    property QtObject offlineRetryTimer: Timer {
        id: offlineRetryTimer
        objectName: "weatherOfflineRetry"
        onTriggered: if (weather.enabled && weather.locationValid && !weather.loading) weather.refresh()
    }
}
