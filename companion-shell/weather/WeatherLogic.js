.pragma library

// Open-Meteo current variables/WMO codes and GeoNames-backed location search:
// https://open-meteo.com/en/docs
// https://open-meteo.com/en/docs/geocoding-api
var scenes = ["clear", "cloudy", "rain", "snow", "storm", "fog"];
var labels = {
    0: "맑음", 1: "대체로 맑음", 2: "구름 조금", 3: "흐림", 45: "안개", 48: "착빙 안개",
    51: "약한 이슬비", 53: "이슬비", 55: "짙은 이슬비", 56: "약한 어는 이슬비", 57: "어는 이슬비",
    61: "약한 비", 63: "비", 65: "강한 비", 66: "약한 어는 비", 67: "강한 어는 비",
    71: "약한 눈", 73: "눈", 75: "강한 눈", 77: "싸락눈", 80: "약한 소나기", 81: "소나기", 82: "강한 소나기",
    85: "약한 소낙눈", 86: "강한 소낙눈", 95: "뇌우", 96: "우박을 동반한 뇌우", 97: "강한 뇌우", 99: "강한 우박과 뇌우"
};
function finite(value, low, high) {
    return typeof value === "number" && Number.isFinite(value) && value >= low && value <= high;
}
function validCoordinates(latitude, longitude) {
    return finite(latitude, -90, 90) && finite(longitude, -180, 180);
}
function sceneForCode(code) {
    if ([0, 1].indexOf(code) >= 0) return "clear";
    if ([45, 48].indexOf(code) >= 0) return "fog";
    if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82].indexOf(code) >= 0) return "rain";
    if ([71, 73, 75, 77, 85, 86].indexOf(code) >= 0) return "snow";
    if ([95, 96, 97, 99].indexOf(code) >= 0) return "storm";
    return "cloudy";
}
function resolveScene(mode, data) {
    return scenes.indexOf(mode) >= 0 ? mode : data ? sceneForCode(data.code) : "clear";
}
// Illustrative local-clock lighting, not astronomical sunrise/sunset.
// A real observation (including false) always wins over the local clock,
// since the selected weather location may be in a different time zone.
function daylightForMinute(minute, observedDay) {
    if (typeof observedDay === "boolean") return observedDay ? 1 : 0;
    if (!Number.isFinite(minute) || minute < 0 || minute >= 1440) return 0;
    const rising = Math.max(0, Math.min(1, (minute - 300) / 120));
    const falling = Math.max(0, Math.min(1, (1200 - minute) / 120));
    const t = Math.min(rising, falling);
    return t * t * (3 - 2 * t);
}
function conditionLabel(code) { return labels[code] || "날씨 정보 없음"; }
function temperature(value, units) {
    if (!finite(value, -150, 100)) return null;
    return units === "fahrenheit" ? value * 9 / 5 + 32 : value;
}
function temperatureText(value, units) {
    var result = temperature(value, units);
    return result === null ? "—" : Math.round(result) + (units === "fahrenheit" ? "°F" : "°C");
}
// The unit choice covers every measure shown, not only temperature:
// 화씨 also shows wind in mph and rain/snow in inches.
function windText(kmh, units) {
    if (!finite(kmh, 0, 500)) return "—";
    return units === "fahrenheit" ? Math.round(kmh / 1.609344) + " mph" : Math.round(kmh) + " km/h";
}
function amountText(value, sourceUnit, units) {
    if (!finite(value, 0, 1000)) return "—";
    if (units !== "fahrenheit") return value.toFixed(1) + " " + sourceUnit;
    return (value / (sourceUnit === "cm" ? 2.54 : 25.4)).toFixed(2) + " in";
}
function parseBody(body) {
    if (typeof body === "string") {
        if (body.length > 256 * 1024) return null;
        try { body = JSON.parse(body); } catch (_) { return null; }
    }
    return body && typeof body === "object" && !Array.isArray(body) && body.error !== true ? body : null;
}
function optionalNumber(value, low, high) { return finite(value, low, high) ? value : null; }
function parseCurrent(body, now) {
    var payload = parseBody(body);
    var current = payload && payload.current;
    var units = payload && payload.current_units;
    now = typeof now === "number" && Number.isFinite(now) ? now : Date.now();
    if (!current || !units || units.temperature_2m !== "°C" || units.apparent_temperature !== "°C"
        || units.wind_speed_10m !== "km/h" || units.precipitation !== "mm" || units.snowfall !== "cm"
        || !finite(current.temperature_2m, -100, 70) || !Number.isInteger(current.weather_code)
        || !Object.prototype.hasOwnProperty.call(labels, current.weather_code) || ![0, 1].includes(current.is_day)
        || !finite(current.time, 0, 4102444800)) return null;
    var timestamp = current.time * 1000;
    if (timestamp > now + 60 * 60 * 1000 || timestamp < now - 7 * 24 * 60 * 60 * 1000) return null;
    return {temperature: current.temperature_2m, apparent: optionalNumber(current.apparent_temperature, -130, 90),
        code: current.weather_code, isDay: current.is_day === 1,
        precipitation: optionalNumber(current.precipitation, 0, 1000), snowfall: optionalNumber(current.snowfall, 0, 1000),
        wind: optionalNumber(current.wind_speed_10m, 0, 500), updatedAt: timestamp, fetchedAt: now,
        sourceUnits: "celsius", windUnits: "kmh", snowfallUnits: "cm"};
}
// A reading kept from an earlier start (a cache file the host keeps), checked
// as strictly as a fresh one: same fields, same ranges, no future times.
function restoreReading(value, now) {
    now = typeof now === "number" && Number.isFinite(now) ? now : Date.now();
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (!finite(value.temperature, -100, 70) || !Number.isInteger(value.code)
        || !Object.prototype.hasOwnProperty.call(labels, value.code) || typeof value.isDay !== "boolean"
        || !finite(value.updatedAt, 0, 4102444800000) || !finite(value.fetchedAt, 0, 4102444800000)
        || value.updatedAt > now + 60 * 60 * 1000 || value.fetchedAt > now + 60 * 60 * 1000
        || value.updatedAt < now - 7 * 24 * 60 * 60 * 1000) return null;
    return {temperature: value.temperature, apparent: optionalNumber(value.apparent, -130, 90),
        code: value.code, isDay: value.isDay,
        precipitation: optionalNumber(value.precipitation, 0, 1000), snowfall: optionalNumber(value.snowfall, 0, 1000),
        wind: optionalNumber(value.wind, 0, 500), updatedAt: value.updatedAt, fetchedAt: value.fetchedAt,
        sourceUnits: "celsius", windUnits: "kmh", snowfallUnits: "cm"};
}
// Lone surrogates make encodeURIComponent throw, and a cut by UTF-16 length
// can split an emoji, so drop broken halves after the cut and trim again.
function dropLoneSurrogates(text) {
    return text.replace(/[\ud800-\udbff][\udc00-\udfff]|[\ud800-\udfff]/g,
        function(match) { return match.length === 2 ? match : ""; });
}
function safeText(value, length) {
    if (typeof value !== "string") return "";
    var text = dropLoneSurrogates(value.replace(/[\u0000-\u001f\u007f]/g, "")).trim();
    return dropLoneSurrogates(text.slice(0, length)).trim();
}
function parseLocations(body) {
    var payload = parseBody(body);
    if (!payload || (payload.results !== undefined && !Array.isArray(payload.results))) return null;
    var output = [], known = {};
    for (var item of (payload.results || []).slice(0, 100)) {
        if (!item || !validCoordinates(item.latitude, item.longitude)) continue;
        var name = safeText(item.name, 80);
        if (!name) continue;
        var country = safeText(item.country, 80), admin = safeText(item.admin1, 80);
        var parts = [name];
        if (admin && admin !== name) parts.push(admin);
        if (country && country !== name && country !== admin) parts.push(country);
        var key = item.latitude.toFixed(5) + "," + item.longitude.toFixed(5) + "," + name;
        if (known[key]) continue;
        known[key] = true;
        output.push({id: typeof item.id === "number" ? String(item.id) : key, name: name, label: parts.join(" · "),
            latitude: item.latitude, longitude: item.longitude, country: country, admin1: admin});
        if (output.length === 8) break;
    }
    return output;
}
function forecastUrl(latitude, longitude) {
    if (!validCoordinates(latitude, longitude)) return "";
    return "https://api.open-meteo.com/v1/forecast?latitude=" + encodeURIComponent(latitude.toFixed(5))
        + "&longitude=" + encodeURIComponent(longitude.toFixed(5))
        + "&current=temperature_2m,apparent_temperature,weather_code,is_day,precipitation,snowfall,wind_speed_10m"
        + "&temperature_unit=celsius&wind_speed_unit=kmh&precipitation_unit=mm&timeformat=unixtime&timezone=auto&forecast_days=1";
}
function searchUrl(query) {
    query = safeText(query, 80);
    return query.length >= 2 ? "https://geocoding-api.open-meteo.com/v1/search?name=" + encodeURIComponent(query)
        + "&count=8&language=ko&format=json" : "";
}

// Display-only helpers for the widget. They read provider state and never
// decide when or what to request.
//
// Which screen the widget shows: "unset" (no location), "off" (location kept
// but weather use is off), "ready" (a reading, possibly old), "loading",
// "offline" (the last attempt failed and nothing to show) or "waiting".
function widgetState(enabled, locationValid, hasReading, loading, error) {
    if (!locationValid) return "unset";
    if (!enabled) return "off";
    if (hasReading) return "ready";
    if (loading) return "loading";
    if (error) return "offline";
    return "waiting";
}
// "방금 갱신", "10분 전 갱신", "2시간 전 갱신", "3일 전 갱신". A time well
// ahead of the clock (the clock moved back) says nothing rather than guess.
function updatedAgoText(at, now) {
    if (!finite(at, 0, 4102444800000) || typeof now !== "number" || !Number.isFinite(now)) return "";
    var elapsed = now - at;
    if (elapsed < -60 * 1000) return "";
    var minutes = Math.floor(elapsed / 60000);
    if (minutes < 1) return "방금 갱신";
    if (minutes < 60) return minutes + "분 전 갱신";
    var hours = Math.floor(minutes / 60);
    if (hours < 24) return hours + "시간 전 갱신";
    return Math.floor(hours / 24) + "일 전 갱신";
}
// A temperature as it is read aloud: "3도", "영하 1도", "화씨 37도".
function spokenTemperature(value, units) {
    var result = temperature(value, units);
    if (result === null) return "";
    var rounded = Math.round(result);
    var spoken = rounded < 0 ? "영하 " + (-rounded) + "도" : Math.abs(rounded) + "도";
    return units === "fahrenheit" ? "화씨 " + spoken : spoken;
}
// One sentence for a screen reader: "서울, 맑음, 3도, 체감 영하 1도".
function spokenSummary(place, reading, units) {
    if (!reading) return "";
    var parts = [];
    var name = safeText(place, 160).split(" · ").join(", ");
    if (name) parts.push(name);
    parts.push(conditionLabel(reading.code));
    var now = spokenTemperature(reading.temperature, units);
    if (now) parts.push(now);
    var apparent = spokenTemperature(reading.apparent, units);
    if (apparent) parts.push("체감 " + apparent);
    return parts.join(", ");
}
// The compact card's one extra line, from values already received: feels-like
// and wind always, rain and snow only when something is falling.
function detailLine(reading, units) {
    if (!reading) return "";
    var parts = [];
    if (temperature(reading.apparent, units) !== null) parts.push("체감 " + temperatureText(reading.apparent, units));
    if (finite(reading.wind, 0, 500)) parts.push("바람 " + windText(reading.wind, units));
    if (finite(reading.precipitation, 0, 1000) && reading.precipitation > 0)
        parts.push("강수 " + amountText(reading.precipitation, "mm", units));
    if (finite(reading.snowfall, 0, 1000) && reading.snowfall > 0)
        parts.push("눈 " + amountText(reading.snowfall, "cm", units));
    return parts.join(" · ");
}

// An unobserved sky is not a cloudy sky; use only observed day/night.
function observationGlyph(reading) {
    if (!reading || !Number.isInteger(reading.code) || !Object.prototype.hasOwnProperty.call(labels, reading.code)) return "";
    var scene = sceneForCode(reading.code);
    if (scene === "clear") return reading.isDay === true ? "☀" : reading.isDay === false ? "☾" : "";
    return ({cloudy:"☁", rain:"☂", snow:"❄", storm:"ϟ", fog:"≋"})[scene] || "";
}
function observationSummary(place, reading, units, stale) {
    var summary = spokenSummary(place, reading, units);
    return summary ? (stale ? "이전 날씨, " : "") + summary : "날씨 정보 없음";
}

// Font-independent silhouettes reuse the validated observation glyph. These
// constant 48x48 vector paths are not constructed from network metadata.
function observationArt(reading) {
    const glyph = observationGlyph(reading);
    if (!glyph) return null;
    const cloud = "M 12 29 C 6 29 4 25 6 20 C 7 16 11 14 15 15 C 16 9 21 6 26 8 C 31 8 34 12 34 16 C 40 15 44 19 43 24 C 42 28 39 29 35 29 Z";
    const cloudLight = "M 9 21 Q 10 17 16 18 M 19 13 Q 23 9 28 12";
    switch (glyph) {
    case "☀":
        return {kind: "sun",
            body: "M 24 13 A 11 11 0 1 1 24 35 A 11 11 0 1 1 24 13 Z",
            marks: "M 24 4 L 24 8 M 24 40 L 24 44 M 4 24 L 8 24 M 40 24 L 44 24 M 10 10 L 13 13 M 35 35 L 38 38 M 10 38 L 13 35 M 35 13 L 38 10",
            highlight: "M 17 23 Q 18 17 24 16"};
    case "☾":
        return {kind: "moon",
            body: "M 31 7 C 17 4 8 16 11 29 C 14 41 30 43 39 31 C 25 34 18 18 31 7 Z",
            marks: "", highlight: "M 19 13 Q 12 19 15 27"};
    case "☁":
        return {kind: "cloud", body: cloud, marks: "", highlight: cloudLight};
    case "☂":
        return {kind: "rain", body: cloud,
            marks: "M 15 34 L 12 40 M 25 34 L 22 40 M 35 34 L 32 40",
            highlight: cloudLight};
    case "❄":
        return {kind: "snow", body: cloud,
            marks: "M 24 32 L 24 44 M 19 35 L 29 41 M 29 35 L 19 41",
            highlight: cloudLight};
    case "ϟ":
        return {kind: "storm", body: cloud,
            marks: "M 26 31 L 20 37 L 27 37 L 23 44",
            highlight: cloudLight};
    case "≋":
        return {kind: "fog", body: "",
            marks: "M 7 15 Q 15 11 23 15 T 41 15 M 7 24 Q 15 20 23 24 T 41 24 M 7 33 Q 15 29 23 33 T 41 33",
            highlight: ""};
    default: return null;
    }
}

// Qt timers do not count suspended time. Reject ambiguous backward clocks.
function requestFresh(start,now,limit) {
    return Number.isFinite(start) && Number.isFinite(now) && Number.isFinite(limit)
        && start>0 && limit>0 && now>=start && now-start<limit;
}
