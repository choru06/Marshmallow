// SPDX-License-Identifier: MIT
.pragma library

// Night light (야간 모드) for the standalone session. Pure: no QML, no clock
// reads, no processes. NightLightState.qml supplies "now" and runs commands.
//
// Times are milliseconds since the epoch. Custom schedules are wall-clock
// minutes of the local day, so a daylight-saving change moves the instant but
// never the 22:00 the user picked. Sun times are computed in UTC and compared
// as instants, so they are unaffected by the local offset altogether.

var neutral = 6500;
var minimumTemperature = 2500;
var maximumTemperature = 6500;
var defaultTemperature = 4000;
var temperatureStep = 50;
var defaultRampMinutes = 3;
var schedules = ["off", "custom", "sun"];
var compositors = ["hyprland", "niri", "wayfire", "labwc", "kwin", "ext-toplevel", "marshmallow"];
var roles = ["hyprsunset", "hyprctl", "gammastep", "wlsunset"];
var minuteMs = 60000;
var dayMs = 86400000;

function finite(value) {
    return typeof value === "number" && Number.isFinite(value);
}
function clampTemperature(value, fallback) {
    var base = finite(value) ? value : (finite(fallback) ? fallback : defaultTemperature);
    return Math.round(Math.max(minimumTemperature, Math.min(maximumTemperature, base)));
}
function validMinute(value) {
    return Number.isInteger(value) && value >= 0 && value < 1440;
}
function clockLabel(minute) {
    if (!validMinute(minute)) return "";
    var h = Math.floor(minute / 60), m = minute % 60;
    return (h < 10 ? "0" : "") + h + ":" + (m < 10 ? "0" : "") + m;
}
// "21:30" or "9:05" -> minutes, otherwise -1.
function parseClock(text) {
    var match = /^\s*(\d{1,2}):(\d{2})\s*$/.exec(typeof text === "string" ? text.replace(/[０-９：]/g, ch => String.fromCharCode(ch.charCodeAt(0) - 0xfee0)) : "");
    if (!match) return -1;
    var h = Number(match[1]), m = Number(match[2]);
    return h < 24 && m < 60 ? h * 60 + m : -1;
}
// Blank fields keep the current value. Invalid input never partially saves.
function scheduleTimePatch(start, end, settings) {
    if (!settings || settings.schedule !== "custom" || typeof start !== "string" || typeof end !== "string") return null;
    const patch = {};
    for (const [key, text] of [["nightLightStartMinute", start], ["nightLightEndMinute", end]]) {
        if (!text.trim()) continue;
        const minute = parseClock(text);
        if (minute < 0) return null;
        patch[key] = minute;
    }
    return Object.keys(patch).length ? patch : null;
}

// A temperature people can picture, for the preview label next to the slider.
function warmthLabel(kelvin) {
    var t = clampTemperature(kelvin);
    if (t <= 3000) return "촛불처럼 아주 따뜻함";
    if (t <= 3800) return "전구처럼 따뜻함";
    if (t <= 4800) return "노을빛";
    if (t <= 5800) return "살짝 따뜻함";
    return "거의 그대로";
}

// The approximate white point of a blackbody at kelvin, for the preview swatch
// (Tanner Helland's fit; good enough to show "warmer" honestly).
function kelvinColor(kelvin) {
    var t = clampTemperature(kelvin) / 100;
    var clamp = function (v) { return Math.max(0, Math.min(255, Math.round(v))); };
    var red = t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592);
    var green = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492);
    var blue = t >= 66 ? 255 : t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
    var hex = function (v) { var h = clamp(v).toString(16).toUpperCase(); return h.length < 2 ? "0" + h : h; };
    return "#" + hex(red) + hex(green) + hex(blue);
}

// ---- Sun -------------------------------------------------------------------
// The sunrise equation (NOAA-style approximation, about a minute of error away
// from the poles). Returns UTC instants for the solar day nearest localNoonMs.
// polar: "" normally, "day" (the sun never sets) or "night" (never rises).
function sunTimes(localNoonMs, latitude, longitude) {
    if (!finite(localNoonMs) || !finite(latitude) || !finite(longitude)
            || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
    var rad = Math.PI / 180;
    var julian = localNoonMs / dayMs + 2440587.5;
    var n = Math.round(julian - 2451545.0 + longitude / 360);
    var meanNoon = n - longitude / 360;
    var anomaly = (357.5291 + 0.98560028 * meanNoon) % 360;
    var m = anomaly * rad;
    var centre = 1.9148 * Math.sin(m) + 0.02 * Math.sin(2 * m) + 0.0003 * Math.sin(3 * m);
    var ecliptic = ((anomaly + centre + 180 + 102.9372) % 360) * rad;
    var transit = 2451545.0 + meanNoon + 0.0053 * Math.sin(m) - 0.0069 * Math.sin(2 * ecliptic);
    var declination = Math.asin(Math.sin(ecliptic) * Math.sin(23.4397 * rad));
    var phi = latitude * rad;
    var cosHour = (Math.sin(-0.833 * rad) - Math.sin(phi) * Math.sin(declination))
        / (Math.cos(phi) * Math.cos(declination));
    var toMs = function (j) { return Math.round((j - 2440587.5) * dayMs); };
    if (cosHour > 1) return {polar: "night", sunrise: null, sunset: null, noon: toMs(transit)};
    if (cosHour < -1) return {polar: "day", sunrise: null, sunset: null, noon: toMs(transit)};
    var half = Math.acos(cosHour) / (2 * Math.PI);
    return {polar: "", sunrise: toMs(transit - half), sunset: toMs(transit + half), noon: toMs(transit)};
}

// Local calendar day `offset` days after the one containing nowMs, at h:m.
// Date's own normalisation moves a nonexistent local time (spring forward)
// to the next valid instant and an ambiguous one to its first occurrence.
function localAt(nowMs, offset, minute) {
    var day = new Date(nowMs);
    return new Date(day.getFullYear(), day.getMonth(), day.getDate() + offset,
                    Math.floor(minute / 60), minute % 60, 0, 0).getTime();
}

// Edges around nowMs: {at, on}. "on" edges start the night, "off" ones end it.
function customEdges(nowMs, startMinute, endMinute) {
    var edges = [];
    if (startMinute === endMinute) return edges;
    var overnight = startMinute > endMinute;
    var windows = [];
    // Pair each start with its intended end before normalising wall times.
    // A spring-forward gap can collapse or invert a short window, or make
    // consecutive overnight windows overlap. Only real state changes are
    // edges: skip empty windows and merge overlapping/touching ones.
    for (var offset = -3; offset <= 3; ++offset) {
        var start = localAt(nowMs, offset, startMinute);
        var end = localAt(nowMs, offset + (overnight ? 1 : 0), endMinute);
        if (end <= start) continue;
        var last = windows.length ? windows[windows.length - 1] : null;
        if (last && start <= last.end) last.end = Math.max(last.end, end);
        else windows.push({start: start, end: end});
    }
    for (var window of windows) {
        edges.push({at: window.start, on: true});
        edges.push({at: window.end, on: false});
    }
    return edges;
}
function sunEdges(nowMs, latitude, longitude) {
    // The weather location's solar day is independent of the machine's
    // timezone. The neighbouring transits bound each approximate solar day.
    // Keep the existing short observation horizon, plus one transit at
    // either end to establish the actual interval boundaries.
    var days = [], windows = [], polar = "";
    for (var offset = -3; offset <= 3; ++offset) {
        var times = sunTimes(nowMs + offset * dayMs, latitude, longitude);
        if (!times || !finite(times.noon) || (days.length && times.noon <= days[days.length-1].noon)) return null;
        days.push(times);
    }
    function append(start, end) {
        if (end <= start) return;
        var last = windows.length ? windows[windows.length-1] : null;
        if (last && start <= last.end) last.end = Math.max(last.end, end);
        else windows.push({start: start, end: end});
    }
    var first = Math.round((days[0].noon + days[1].noon) / 2);
    var last = first;
    for (var i = 1; i < days.length-1; ++i) {
        var day = days[i], start = last;
        last = Math.round((day.noon + days[i+1].noon) / 2);
        if (nowMs >= start && nowMs < last) polar = day.polar;
        if (day.polar === "night") append(start, last);
        else if (!day.polar) {
            // Near the polar circle a daily approximation may put a rise
            // or set a few minutes beyond its adjacent transit midpoint.
            // Clip only to that solar day, never to a host-calendar date.
            var rise = Math.max(start, Math.min(last, day.sunrise));
            var set = Math.max(start, Math.min(last, day.sunset));
            append(start, rise);
            append(set, last);
        }
    }
    var edges = [];
    for (var window of windows) {
        // The scan horizon is not an observed state transition. Continuous
        // polar intervals and ordinary nights merge across day boundaries.
        if (window.start > first) edges.push({at: window.start, on: true});
        if (window.end < last) edges.push({at: window.end, on: false});
    }
    return {edges: edges, polar: polar,
        wanted: windows.some(window => nowMs >= window.start && nowMs < window.end)};
}
function locate(edges, nowMs) {
    var last = null, next = null, previous = null;
    edges.forEach(function (edge) {
        if (edge.at <= nowMs && (!last || edge.at > last.at)) last = edge;
        if (edge.at > nowMs && (!next || edge.at < next.at)) next = edge;
    });
    if (last) edges.forEach(function (edge) {
        if (edge.at < last.at && (!previous || edge.at > previous.at)) previous = edge;
    });
    return {last: last, next: next, previous: previous};
}

function settingsFrom(values) {
    values = values && typeof values === "object" ? values : {};
    var located = typeof values.weatherLocationName === "string" && values.weatherLocationName.trim() !== ""
        && finite(values.weatherLatitude) && finite(values.weatherLongitude)
        && Math.abs(values.weatherLatitude) <= 90 && Math.abs(values.weatherLongitude) <= 180;
    return {
        enabled: values.nightLightEnabled === true,
        schedule: schedules.indexOf(values.nightLightSchedule) >= 0 ? values.nightLightSchedule : "off",
        temperature: clampTemperature(values.nightLightTemperature),
        startMinute: validMinute(values.nightLightStartMinute) ? values.nightLightStartMinute : 1260,
        endMinute: validMinute(values.nightLightEndMinute) ? values.nightLightEndMinute : 420,
        location: located ? {name: values.weatherLocationName.trim(), latitude: values.weatherLatitude, longitude: values.weatherLongitude} : null
    };
}

function mired(kelvin) { return 1000000 / kelvin; }
// Perceptually even steps: interpolate in mireds, round to temperatureStep.
function blend(from, to, fraction) {
    var f = Math.max(0, Math.min(1, fraction));
    var value = 1000000 / (mired(from) + (mired(to) - mired(from)) * f);
    return Math.round(value / temperatureStep) * temperatureStep;
}

// What the display should look like at nowMs.
//   settings: settingsFrom(...) output
//   override: null or {on: bool, until: ms} (a tap in the control centre)
// Returns {wanted, temperature, ramping, since, next, reason}.
// temperature is in Kelvin; neutral (6500) means no filter.
function evaluate(settings, nowMs, override, rampMinutes) {
    var s = settings || settingsFrom({});
    var ramp = finite(rampMinutes) ? Math.max(0, rampMinutes) * minuteMs : defaultRampMinutes * minuteMs;
    var result = {wanted: false, temperature: neutral, ramping: false, since: null, next: null, reason: "disabled"};
    if (!finite(nowMs)) return result;
    if (!s.enabled) return result;
    if (s.schedule === "off") {
        result.wanted = true;
        result.temperature = s.temperature;
        result.reason = "manual";
        return result;
    }
    var located, sun = null;
    if (s.schedule === "custom") {
        if (s.startMinute === s.endMinute) { result.reason = "empty-window"; return result; }
        located = locate(customEdges(nowMs, s.startMinute, s.endMinute), nowMs);
    } else {
        if (!s.location) { result.reason = "no-location"; return result; }
        sun = sunEdges(nowMs, s.location.latitude, s.location.longitude);
        if (!sun) { result.reason = "no-location"; return result; }
        located = locate(sun.edges, nowMs);
    }
    result.reason = sun && sun.polar ? "polar-" + sun.polar : "schedule";
    result.next = located.next ? located.next.at : null;
    if (!located.last) {
        // The previous real edge can predate the bounded scan, especially
        // before the first sunrise after weeks of polar night.
        if (sun) {
            result.wanted = sun.wanted;
            result.temperature = result.wanted ? s.temperature : neutral;
        }
        return applyOverride(result, s, nowMs, override);
    }
    result.wanted = located.last.on;
    result.since = located.last.at;
    var elapsed = nowMs - located.last.at;
    if (ramp > 0 && elapsed < ramp) {
        result.ramping = true;
        // An edge that lands inside the previous ramp (a very short window,
        // or a short day near the polar circle) starts from the level that
        // ramp reached, so the display never jumps at the edge.
        var target = result.wanted ? s.temperature : neutral;
        var start = result.wanted ? neutral : s.temperature;
        var previous = located.previous;
        if (previous && previous.on !== located.last.on && located.last.at - previous.at < ramp)
            start = blend(previous.on ? neutral : s.temperature, previous.on ? s.temperature : neutral,
                          (located.last.at - previous.at) / ramp);
        result.temperature = blend(start, target, elapsed / ramp);
    } else {
        result.temperature = result.wanted ? s.temperature : neutral;
    }
    return applyOverride(result, s, nowMs, override);
}
function overrideActive(override, nowMs) {
    return !!override && typeof override === "object" && typeof override.on === "boolean"
        && finite(override.until) && finite(nowMs) && nowMs < override.until;
}
function applyOverride(result, s, nowMs, override) {
    if (!overrideActive(override, nowMs)) return result;
    result.wanted = override.on;
    result.temperature = override.on ? s.temperature : neutral;
    result.ramping = false;
    result.since = null;
    result.reason = "override";
    return result;
}

// The temperature to command, or 0 for "leave the display neutral".
// Backends that cannot change a running helper skip the ramp.
function commandTemperature(plan, liveAdjust, target) {
    if (!plan) return 0;
    var kelvin = liveAdjust ? plan.temperature : (plan.wanted ? clampTemperature(target) : neutral);
    return kelvin >= neutral ? 0 : clampTemperature(kelvin);
}

// What a tap on the control-centre tile does, given the current plan.
// Returns {options: {...} | null, override: {...} | null, openSettings: bool}.
// override null clears any earlier tap. The tile shows what the screen shows
// (plan.wanted), so a tap always flips that, at least until the next edge.
function toggleAction(settings, plan, nowMs) {
    var s = settings || settingsFrom({});
    var on = !!plan && plan.wanted;
    if (!s.enabled) {
        var preview = evaluate(Object.assign({}, s, {enabled: true}), nowMs, null, 0);
        // Turning the feature on follows the schedule, but shows the change now.
        return {options: {nightLightEnabled: true}, openSettings: false,
                override: s.schedule === "off" || preview.wanted || !finite(preview.next) ? null : {on: true, until: preview.next}};
    }
    if (s.schedule === "off") return {options: {nightLightEnabled: false}, override: null, openSettings: false};
    // A schedule is running: change things only until its next edge.
    if (plan && plan.reason === "override") return {options: null, override: null, openSettings: false};
    var next = plan && finite(plan.next) ? plan.next : null;
    if (next === null) {
        // No edge to wait for (no location, an empty window): fix it in settings.
        return on ? {options: {nightLightEnabled: false}, override: null, openSettings: false}
                  : {options: null, override: null, openSettings: true};
    }
    return {options: null, override: {on: !on, until: next}, openSettings: false};
}

function statusText(plan, settings, nowMs) {
    var s = settings || settingsFrom({});
    if (!plan) return "꺼짐";
    var nextText = plan.next ? clockOf(plan.next) : "";
    if (plan.reason === "no-location") return "날씨 지역을 정하면 해질녘 일정이 켜집니다";
    if (plan.reason === "empty-window") return "시작과 끝 시간이 같습니다";
    if (plan.reason === "override")
        return (plan.wanted ? "켜짐 · " : "꺼짐 · ") + (nextText ? nextText + "까지" : "다음 일정까지");
    if (plan.wanted) {
        var head = plan.ramping ? "바뀌는 중 · " : "켜짐 · ";
        return head + s.temperature + "K" + (nextText && s.schedule !== "off" ? " · " + nextText + "에 꺼짐" : "");
    }
    if (!s.enabled) return "꺼짐";
    return plan.ramping ? "꺼지는 중" : nextText ? nextText + "에 켜짐" : "꺼짐";
}
function clockOf(ms) {
    var d = new Date(ms);
    return clockLabel(d.getHours() * 60 + d.getMinutes());
}

// ---- Backends -------------------------------------------------------------
// A program is a bare command name or an absolute path; never an option, never
// anything a shell would interpret (no shell is ever involved, but a stray
// leading "-" or control character is still refused).
function validProgram(value) {
    if (typeof value !== "string" || value.length === 0 || value.length > 4096) return false;
    if (/[\x00-\x1f\x7f]/.test(value)) return false;
    if (value.charAt(0) === "/") return value.indexOf("/../") < 0 && !/\/\.\.$/.test(value);
    return /^[A-Za-z0-9_][A-Za-z0-9._+-]*$/.test(value);
}
function validTemperature(value) {
    return Number.isInteger(value) && value >= 1000 && value <= 10000;
}
// A long-running helper holding the colour temperature at kelvin. Ending the
// process gives the display back (the compositor resets gamma/CTM on exit).
function helperCommand(backend, program, kelvin) {
    if (!validProgram(program) || !validTemperature(kelvin)) return null;
    var t = String(kelvin);
    switch (backend) {
    case "hyprsunset": return [program, "-t", t];
    // Continuous mode with equal day/night temperatures: a constant value
    // that stays applied while the process runs; -r: no fade of its own.
    case "gammastep": return [program, "-m", "wayland", "-l", "0:0", "-t", t + ":" + t, "-r"];
    // wlsunset needs high > low; one kelvin apart is a constant filter.
    case "wlsunset": return [program, "-t", t, "-T", String(kelvin + 1), "-S", "06:00", "-s", "18:00"];
    default: return null;
    }
}
// hyprctl talks to a running hyprsunset; kelvin 0 restores identity.
function hyprctlCommand(program, kelvin) {
    if (!validProgram(program)) return null;
    if (kelvin === 0) return [program, "hyprsunset", "identity"];
    return validTemperature(kelvin) ? [program, "hyprsunset", "temperature", String(kelvin)] : null;
}
// Which helpers are installed, without a shell: names travel as argv.
var probeScript = "import json, shutil, sys\nprint(json.dumps([shutil.which(n) is not None for n in sys.argv[1:]]))\n";
function probeCommand(programs, daemon) {
    var list = roles.map(function (role) { return programs && programs[role]; });
    if (!list.every(validProgram)) return null;
    return (daemon ? [daemon, "--helper", "which"] : ["python3", "-B", "-c", probeScript]).concat(list);
}
function parseProbe(text) {
    var value;
    try { value = JSON.parse(String(text || "").trim().split("\n").pop()); } catch (_) { return null; }
    if (!Array.isArray(value) || value.length !== roles.length || !value.every(function (v) { return typeof v === "boolean"; }))
        return null;
    var result = {};
    roles.forEach(function (role, index) { result[role] = value[index]; });
    return result;
}

// installed: undefined while probing, null when the probe failed, else {role: bool}.
function chooseBackend(compositor, installed, standalone) {
    var base = {backend: "", liveAdjust: false, supported: false, hidden: false, pending: false, message: ""};
    if (standalone !== true || compositor === "kwin") {
        // Plasma and KWin have their own night colour; the shell stays out of it.
        base.hidden = true;
        base.message = "KDE 야간 색상 설정을 사용하세요.";
        return base;
    }
    if (installed === undefined) {
        base.pending = true;
        base.message = "야간 모드 도우미를 확인하는 중…";
        return base;
    }
    if (!installed || typeof installed !== "object") {
        base.message = "설치된 야간 모드 도우미를 확인하지 못했습니다.";
        return base;
    }
    var hyprland = compositor === "hyprland";
    if (hyprland && installed.hyprsunset === true)
        return Object.assign(base, {backend: "hyprsunset", liveAdjust: installed.hyprctl === true, supported: true});
    if (installed.gammastep === true) return Object.assign(base, {backend: "gammastep", supported: true});
    if (installed.wlsunset === true) return Object.assign(base, {backend: "wlsunset", supported: true});
    var name = compositors.indexOf(compositor) >= 0 ? compositor : "이 컴포지터";
    base.message = hyprland
        ? "야간 모드에는 hyprsunset이 필요합니다. 패키지 관리자로 hyprsunset을 설치한 뒤 ‘다시 확인’을 누르세요."
        : "야간 모드에는 gammastep 또는 wlsunset이 필요합니다. " + name
          + "에서 화면 색 온도는 이 도우미가 바꿉니다. 설치한 뒤 ‘다시 확인’을 누르세요.";
    return base;
}

// Restarts after unexpected exits: 2, 4, 8, 16 s, then give up visibly.
var maxRestarts = 4;
function restartDelay(attempt) {
    return Math.min(16000, 1000 * Math.pow(2, Math.max(1, Math.min(4, attempt))));
}
