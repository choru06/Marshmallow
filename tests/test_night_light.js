// SPDX-License-Identifier: MIT
// Night light schedule, sun and command logic, without Qt. Each node --test
// file runs in its own process, so pinning TZ here affects only this file.
process.env.TZ = "America/New_York";
const assert = require("node:assert/strict");
const test = require("node:test");
const logic = require("./qml_js_loader")("standalone/NightLightLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));
const local = (y, mo, d, h, mi) => new Date(y, mo - 1, d, h, mi || 0).getTime();
const minutes = 60000;
const settings = values => logic.settingsFrom(Object.assign({nightLightEnabled: true, nightLightTemperature: 3500}, values));
const seoul = {weatherLocationName: "서울", weatherLatitude: 37.5665, weatherLongitude: 126.978};
const newYork = {weatherLocationName: "New York", weatherLatitude: 40.7128, weatherLongitude: -74.006};

test("temperatures are clamped to 2500-6500 K and non-numbers fall back", () => {
    assert.equal(logic.clampTemperature(1200), 2500);
    assert.equal(logic.clampTemperature(9000), 6500);
    assert.equal(logic.clampTemperature(4321.4), 4321);
    assert.equal(logic.clampTemperature("3000"), 4000);
    assert.equal(logic.clampTemperature(NaN, 3300), 3300);
    assert.equal(logic.clampTemperature(Infinity), 4000);
    assert.equal(logic.warmthLabel(2600), "촛불처럼 아주 따뜻함");
    assert.equal(logic.warmthLabel(6500), "거의 그대로");
    assert.match(logic.kelvinColor(4000), /^#[0-9A-F]{6}$/);
    const blue = hex => parseInt(hex.slice(5, 7), 16);
    assert.ok(blue(logic.kelvinColor(2500)) < blue(logic.kelvinColor(4000)) && blue(logic.kelvinColor(4000)) < blue(logic.kelvinColor(6500)));
    assert.equal(logic.kelvinColor(6500).slice(1, 3), "FF");
});

test("clock text round-trips and rejects impossible times", () => {
    assert.equal(logic.clockLabel(1290), "21:30");
    assert.equal(logic.clockLabel(65), "01:05");
    assert.equal(logic.clockLabel(1440), "");
    assert.equal(logic.parseClock("9:05"), 545);
    assert.equal(logic.parseClock(" 23:59 "), 1439);
    for (const bad of ["24:00", "12:60", "12", "ab:cd", "", null, "1:2:3"]) assert.equal(logic.parseClock(bad), -1);
});

test("settings are read defensively, location only when complete", () => {
    const fresh = plain(logic.settingsFrom({}));
    assert.deepEqual(fresh, {enabled: false, schedule: "off", temperature: 4000, startMinute: 1260, endMinute: 420, location: null});
    const odd = plain(logic.settingsFrom({nightLightEnabled: "yes", nightLightSchedule: "moon", nightLightStartMinute: 1440, nightLightEndMinute: 1.5}));
    assert.deepEqual(odd, fresh);
    assert.equal(logic.settingsFrom({...seoul, weatherLatitude: 91}).location, null);
    assert.equal(logic.settingsFrom({...seoul, weatherLocationName: "  "}).location, null);
    assert.deepEqual(plain(logic.settingsFrom(seoul).location), {name: "서울", latitude: 37.5665, longitude: 126.978});
});

test("disabled and manual modes need no clock", () => {
    assert.equal(logic.evaluate(settings({nightLightEnabled: false}), local(2026, 1, 1, 23)).wanted, false);
    const manual = logic.evaluate(settings({}), local(2026, 1, 1, 12));
    assert.deepEqual(plain(manual), {wanted: true, temperature: 3500, ramping: false, since: null, next: null, reason: "manual"});
    assert.equal(logic.evaluate(settings({}), NaN).wanted, false);
});

test("a custom window crossing midnight is on late and early, off by day", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 22 * 60, nightLightEndMinute: 6 * 60 + 30});
    const late = logic.evaluate(s, local(2026, 1, 10, 23, 30));
    assert.equal(late.wanted, true);
    assert.equal(late.temperature, 3500);
    assert.equal(late.since, local(2026, 1, 10, 22));
    assert.equal(late.next, local(2026, 1, 11, 6, 30));
    const early = logic.evaluate(s, local(2026, 1, 11, 3));
    assert.equal(early.wanted, true);
    assert.equal(early.next, local(2026, 1, 11, 6, 30));
    const day = logic.evaluate(s, local(2026, 1, 11, 12));
    assert.equal(day.wanted, false);
    assert.equal(day.temperature, 6500);
    assert.equal(day.next, local(2026, 1, 11, 22));
    // Exactly on an edge belongs to the new state.
    assert.equal(logic.evaluate(s, local(2026, 1, 11, 6, 30)).wanted, false);
    assert.equal(logic.evaluate(s, local(2026, 1, 11, 22)).wanted, true);
});

test("a window within one day and an empty window", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 13 * 60, nightLightEndMinute: 14 * 60});
    assert.equal(logic.evaluate(s, local(2026, 4, 2, 13, 30)).wanted, true);
    assert.equal(logic.evaluate(s, local(2026, 4, 2, 14, 30)).wanted, false);
    const empty = logic.evaluate(settings({nightLightSchedule: "custom", nightLightStartMinute: 600, nightLightEndMinute: 600}), local(2026, 4, 2, 10));
    assert.equal(empty.wanted, false);
    assert.equal(empty.reason, "empty-window");
});

test("an edge inside the previous ramp eases from the level reached, not the full one", () => {
    // A one-minute window with a three-minute ramp: the filter only got a
    // third of the way warm, so easing back must not start from 3000 K.
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 21 * 60, nightLightEndMinute: 21 * 60 + 1, nightLightTemperature: 3000});
    const reached = logic.evaluate(s, local(2026, 1, 10, 21, 1) - 1, null, 3).temperature;
    const leaving = logic.evaluate(s, local(2026, 1, 10, 21, 1), null, 3);
    assert.equal(leaving.wanted, false);
    assert.equal(leaving.ramping, true);
    assert.equal(leaving.temperature, reached, "no jump at the edge");
    assert.ok(logic.evaluate(s, local(2026, 1, 10, 21, 1) + 1.5 * minutes, null, 3).temperature > reached);
    assert.equal(logic.evaluate(s, local(2026, 1, 10, 21, 4), null, 3).temperature, 6500);
});

test("the ramp eases in after the start edge and out after the end edge", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 21 * 60, nightLightEndMinute: 7 * 60, nightLightTemperature: 3000});
    const begin = logic.evaluate(s, local(2026, 1, 10, 21), null, 3);
    assert.equal(begin.ramping, true);
    assert.equal(begin.temperature, 6500);
    const middle = logic.evaluate(s, local(2026, 1, 10, 21) + 1.5 * minutes, null, 3);
    assert.equal(middle.ramping, true);
    assert.ok(middle.temperature < 6500 && middle.temperature > 3000, String(middle.temperature));
    assert.equal(middle.temperature % 50, 0);
    // Even in mireds: the midpoint is warmer than the arithmetic mean.
    assert.ok(middle.temperature < 4750);
    const settled = logic.evaluate(s, local(2026, 1, 10, 21) + 3 * minutes, null, 3);
    assert.equal(settled.ramping, false);
    assert.equal(settled.temperature, 3000);
    const leaving = logic.evaluate(s, local(2026, 1, 11, 7) + minutes, null, 3);
    assert.equal(leaving.wanted, false);
    assert.equal(leaving.ramping, true);
    assert.ok(leaving.temperature > 3000 && leaving.temperature < 6500);
    assert.equal(logic.evaluate(s, local(2026, 1, 11, 7) + 3 * minutes, null, 3).temperature, 6500);
    assert.equal(logic.evaluate(s, local(2026, 1, 10, 21) + minutes, null, 0).temperature, 3000, "no ramp when 0");
});

test("custom times keep their wall-clock meaning across daylight-saving changes", () => {
    // New York springs forward on 2026-03-08 (02:00 -> 03:00) and falls back on 2026-11-01.
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 22 * 60, nightLightEndMinute: 7 * 60});
    const spring = logic.evaluate(s, local(2026, 3, 8, 1, 30));
    assert.equal(spring.wanted, true);
    assert.equal(new Date(spring.next).getHours(), 7);
    assert.equal(spring.next - spring.since, 8 * 60 * minutes, "the night is one hour shorter");
    const fall = logic.evaluate(s, local(2026, 11, 1, 1, 30));
    assert.equal(fall.next - fall.since, 10 * 60 * minutes, "and one hour longer in autumn");
    assert.equal(new Date(fall.next).getHours(), 7);
    // A start inside the skipped hour moves to the next valid instant instead of vanishing.
    const skipped = settings({nightLightSchedule: "custom", nightLightStartMinute: 2 * 60 + 30, nightLightEndMinute: 5 * 60});
    const after = logic.evaluate(skipped, local(2026, 3, 8, 3, 45));
    assert.equal(after.wanted, true);
    assert.equal(new Date(after.since).getHours(), 3);
});

test("spring-forward cannot turn an inverted or collapsed window into an all-day filter", () => {
    // The nonexistent 02:45 is normalised to 03:45. With a 03:30 or
    // 03:45 end the intended interval is empty on the transition day.
    for (const end of [210, 225]) {
        const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 165, nightLightEndMinute: end});
        for (const hour of [0, 3, 4, 12, 23]) {
            const now = local(2026, 3, 8, hour, 50);
            const plan = logic.evaluate(s, now, null, 0);
            assert.equal(plan.wanted, false);
            assert.equal(plan.temperature, 6500);
            assert.equal(plan.next, local(2026, 3, 9, 2, 45));
        }
        const tomorrow = logic.evaluate(s, local(2026, 3, 9, 3), null, 0);
        assert.equal(tomorrow.wanted, true, "the normal schedule resumes the next day");
    }
});

test("overlapping overnight windows across spring-forward have no false off edge", () => {
    // 03:15 starts the next window before the previous one's 02:45
    // (normalised to 03:45) end. Their union stays on.
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 195, nightLightEndMinute: 165});
    const now = local(2026, 3, 8, 3, 50);
    const plan = logic.evaluate(s, now);
    assert.equal(plan.wanted, true);
    assert.equal(plan.ramping, false);
    assert.equal(plan.temperature, 3500);
    assert.equal(plan.since, local(2026, 3, 7, 3, 15));
    assert.equal(plan.next, local(2026, 3, 9, 2, 45));
    assert.equal(logic.toggleAction(s, plan, now).override.until, plan.next);
    assert.equal(logic.evaluate(s, plan.next, null, 0).wanted, false);
});

test("sunrise and sunset are computed locally", () => {
    // Seoul, 21 June and 21 December 2026 (reference: 05:11/19:57 and 07:43/17:17 KST).
    const summer = logic.sunTimes(Date.UTC(2026, 5, 21, 3), seoul.weatherLatitude, seoul.weatherLongitude);
    const kst = ms => new Date(ms + 9 * 3600000).toISOString().slice(11, 16);
    assert.equal(summer.polar, "");
    assert.ok(Math.abs(summer.sunrise - Date.UTC(2026, 5, 20, 20, 11)) < 4 * minutes, kst(summer.sunrise));
    assert.ok(Math.abs(summer.sunset - Date.UTC(2026, 5, 21, 10, 57)) < 4 * minutes, kst(summer.sunset));
    const winter = logic.sunTimes(Date.UTC(2026, 11, 21, 3), seoul.weatherLatitude, seoul.weatherLongitude);
    assert.ok(Math.abs(winter.sunrise - Date.UTC(2026, 11, 20, 22, 43)) < 4 * minutes, kst(winter.sunrise));
    assert.ok(Math.abs(winter.sunset - Date.UTC(2026, 11, 21, 8, 17)) < 4 * minutes, kst(winter.sunset));
    // Tromsø: polar night in December, midnight sun in June.
    assert.equal(logic.sunTimes(Date.UTC(2026, 11, 21, 11), 69.65, 18.96).polar, "night");
    assert.equal(logic.sunTimes(Date.UTC(2026, 5, 21, 11), 69.65, 18.96).polar, "day");
    for (const bad of [[NaN, 0, 0], [0, 91, 0], [0, 0, 181], [0, "1", 0]]) assert.equal(logic.sunTimes(...bad), null);
});

test("the sun schedule is DST-safe and uses the weather location", () => {
    const s = settings({nightLightSchedule: "sun", ...newYork});
    // The day after the spring change: sunset after 18:50 EDT, sunrise after 07:00 EDT.
    const evening = logic.evaluate(s, local(2026, 3, 9, 20), null, 0);
    assert.equal(evening.wanted, true);
    assert.equal(new Date(evening.since).getHours(), 18);
    assert.equal(new Date(evening.next).getHours(), 7);
    const noon = logic.evaluate(s, local(2026, 3, 9, 12), null, 0);
    assert.equal(noon.wanted, false);
    assert.equal(new Date(noon.next).getHours(), 18);
    const missing = logic.evaluate(settings({nightLightSchedule: "sun"}), local(2026, 3, 9, 20));
    assert.equal(missing.wanted, false);
    assert.equal(missing.reason, "no-location");
    const polar = logic.evaluate(settings({nightLightSchedule: "sun", weatherLocationName: "Tromsø", weatherLatitude: 69.65, weatherLongitude: 18.96}),
                                 local(2026, 12, 21, 6));
    assert.equal(polar.wanted, true);
    assert.equal(polar.reason, "polar-night");
    assert.equal(polar.ramping, false);
});

test("a tap overrides the schedule only until its next edge", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 22 * 60, nightLightEndMinute: 7 * 60});
    const now = local(2026, 1, 10, 23);
    const plan = logic.evaluate(s, now);
    const tap = logic.toggleAction(s, plan, now);
    assert.deepEqual(plain(tap), {options: null, override: {on: false, until: local(2026, 1, 11, 7)}, openSettings: false});
    const held = logic.evaluate(s, now + minutes, tap.override);
    assert.equal(held.wanted, false);
    assert.equal(held.reason, "override");
    assert.equal(logic.evaluate(s, local(2026, 1, 11, 7), tap.override).reason, "schedule", "expired at the edge");
    // A second tap gives the screen back to the schedule.
    assert.deepEqual(plain(logic.toggleAction(s, held, now)), {options: null, override: null, openSettings: false});
    // By day, a tap turns it on until the evening edge.
    const day = logic.evaluate(s, local(2026, 1, 11, 12));
    assert.deepEqual(plain(logic.toggleAction(s, day, local(2026, 1, 11, 12)).override), {on: true, until: local(2026, 1, 11, 22)});
    for (const bad of [{on: "yes", until: now + 1}, {on: true, until: NaN}, {on: true}])
        assert.equal(logic.evaluate(s, now, bad).reason, "schedule");
});

test("taps without a schedule switch the saved setting", () => {
    const manual = settings({});
    assert.deepEqual(plain(logic.toggleAction(manual, logic.evaluate(manual, 0), 0)), {options: {nightLightEnabled: false}, override: null, openSettings: false});
    const off = settings({nightLightEnabled: false});
    assert.deepEqual(plain(logic.toggleAction(off, logic.evaluate(off, 0), 0)), {options: {nightLightEnabled: true}, override: null, openSettings: false});
    // Enabling a schedule by day still shows the change at once, until the evening.
    const sched = settings({nightLightEnabled: false, nightLightSchedule: "custom", nightLightStartMinute: 22 * 60, nightLightEndMinute: 7 * 60});
    const now = local(2026, 1, 11, 12);
    assert.deepEqual(plain(logic.toggleAction(sched, logic.evaluate(sched, now), now)),
                     {options: {nightLightEnabled: true}, override: {on: true, until: local(2026, 1, 11, 22)}, openSettings: false});
    // Sunset schedule without a location: the tile opens the settings instead.
    const lost = settings({nightLightSchedule: "sun"});
    assert.equal(logic.toggleAction(lost, logic.evaluate(lost, now), now).openSettings, true);
});

test("command temperatures follow the backend's ability to adjust live", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 21 * 60, nightLightEndMinute: 7 * 60, nightLightTemperature: 3000});
    const ramping = logic.evaluate(s, local(2026, 1, 10, 21) + minutes, null, 3);
    assert.equal(logic.commandTemperature(ramping, true, 3000), ramping.temperature);
    assert.equal(logic.commandTemperature(ramping, false, 3000), 3000, "restart-only helpers jump");
    const leaving = logic.evaluate(s, local(2026, 1, 11, 7) + minutes, null, 3);
    assert.ok(logic.commandTemperature(leaving, true, 3000) > 3000);
    assert.equal(logic.commandTemperature(leaving, false, 3000), 0);
    assert.equal(logic.commandTemperature({wanted: true, temperature: 6500}, true, 6500), 0, "neutral is identity");
    assert.equal(logic.commandTemperature(null, true, 3000), 0);
});

test("helper commands are argv lists with validated values", () => {
    assert.deepEqual(plain(logic.helperCommand("hyprsunset", "hyprsunset", 4000)), ["hyprsunset", "-t", "4000"]);
    assert.deepEqual(plain(logic.helperCommand("gammastep", "/usr/bin/gammastep", 3500)),
                     ["/usr/bin/gammastep", "-m", "wayland", "-l", "0:0", "-t", "3500:3500", "-r"]);
    assert.deepEqual(plain(logic.helperCommand("wlsunset", "wlsunset", 3500)),
                     ["wlsunset", "-t", "3500", "-T", "3501", "-S", "06:00", "-s", "18:00"]);
    assert.deepEqual(plain(logic.hyprctlCommand("hyprctl", 3200)), ["hyprctl", "hyprsunset", "temperature", "3200"]);
    assert.deepEqual(plain(logic.hyprctlCommand("hyprctl", 0)), ["hyprctl", "hyprsunset", "identity"]);
    for (const program of ["", "-t", "a b", "x;rm", "$(id)", "a\nb", "/usr/../bin/x", "../x", "`id`", 7, null])
        assert.equal(logic.helperCommand("hyprsunset", program, 4000), null, String(program));
    for (const kelvin of [999, 10001, 4000.5, "4000", NaN, -1])
        assert.equal(logic.helperCommand("gammastep", "gammastep", kelvin), null, String(kelvin));
    assert.equal(logic.helperCommand("redshift", "redshift", 4000), null);
    assert.equal(logic.hyprctlCommand("hyprctl", 50000), null);
});

test("the probe passes names as arguments and parses only a boolean list", () => {
    const command = logic.probeCommand({hyprsunset: "hyprsunset", hyprctl: "hyprctl", gammastep: "gammastep", wlsunset: "/opt/wlsunset"});
    assert.deepEqual(plain(command.slice(0, 3)), ["python3", "-B", "-c"]);
    assert.deepEqual(plain(command.slice(4)), ["hyprsunset", "hyprctl", "gammastep", "/opt/wlsunset"]);
    assert.deepEqual(plain(logic.probeCommand({hyprsunset: "a", hyprctl: "b", gammastep: "c", wlsunset: "/d"}, "/bin/daemon")),
                     ["/bin/daemon", "--helper", "which", "a", "b", "c", "/d"]);
    assert.equal(logic.probeCommand({hyprsunset: "x; rm -rf ~", hyprctl: "hyprctl", gammastep: "g", wlsunset: "w"}), null);
    assert.deepEqual(plain(logic.parseProbe("[true, false, false, true]\n")), {hyprsunset: true, hyprctl: false, gammastep: false, wlsunset: true});
    for (const bad of ["", "{}", "[true]", "[1,0,0,0]", "nope"]) assert.equal(logic.parseProbe(bad), null);
});

test("backend choice is honest about what is missing", () => {
    const none = {hyprsunset: false, hyprctl: false, gammastep: false, wlsunset: false};
    assert.equal(logic.chooseBackend("hyprland", {...none, hyprsunset: true, hyprctl: true}, true).backend, "hyprsunset");
    assert.equal(logic.chooseBackend("hyprland", {...none, hyprsunset: true}, true).liveAdjust, false);
    assert.equal(logic.chooseBackend("hyprland", {...none, wlsunset: true}, true).backend, "wlsunset");
    assert.equal(logic.chooseBackend("niri", {...none, hyprsunset: true, gammastep: true}, true).backend, "gammastep");
    assert.equal(logic.chooseBackend("labwc", {...none, hyprsunset: true}, true).supported, false, "hyprsunset is Hyprland-only");
    const hypr = logic.chooseBackend("hyprland", none, true);
    assert.equal(hypr.supported, false);
    assert.match(hypr.message, /hyprsunset/);
    const wayfire = logic.chooseBackend("wayfire", none, true);
    assert.match(wayfire.message, /gammastep 또는 wlsunset/);
    assert.match(wayfire.message, /wayfire/);
    assert.equal(logic.chooseBackend("kwin", none, true).hidden, true);
    assert.equal(logic.chooseBackend("hyprland", none, false).hidden, true, "Plasma keeps its own night colour");
    assert.equal(logic.chooseBackend("niri", undefined, true).pending, true);
    assert.match(logic.chooseBackend("niri", null, true).message, /확인하지 못했/);
});

test("restarts back off and are bounded", () => {
    assert.deepEqual([1, 2, 3, 4, 5, 9].map(logic.restartDelay), [2000, 4000, 8000, 16000, 16000, 16000]);
    assert.equal(logic.maxRestarts, 4);
});

test("status text says what will happen next", () => {
    const s = settings({nightLightSchedule: "custom", nightLightStartMinute: 22 * 60, nightLightEndMinute: 7 * 60});
    const now = local(2026, 1, 11, 12);
    assert.equal(logic.statusText(logic.evaluate(s, now), s, now), "22:00에 켜짐");
    assert.equal(logic.statusText(logic.evaluate(s, local(2026, 1, 11, 23), null, 0), s, now), "켜짐 · 3500K · 07:00에 꺼짐");
    assert.equal(logic.statusText(logic.evaluate(settings({}), now), settings({}), now), "켜짐 · 3500K");
    assert.match(logic.statusText(logic.evaluate(settings({nightLightSchedule: "sun"}), now), settings({nightLightSchedule: "sun"}), now), /날씨 지역/);
});

test("precise custom time edits validate both fields and produce one settings patch", () => {
    assert.equal(logic.parseClock("２１：０７"),1267);
    const s = settings({nightLightSchedule:"custom",nightLightStartMinute:1260,nightLightEndMinute:420});
    assert.deepEqual(plain(logic.scheduleTimePatch("22:07","06:43",s)),{nightLightStartMinute:1327,nightLightEndMinute:403});
    assert.deepEqual(plain(logic.scheduleTimePatch("","23:59",s)),{nightLightEndMinute:1439});
    assert.deepEqual(plain(logic.scheduleTimePatch("00:00","",s)),{nightLightStartMinute:0});
    for (const [a,b] of [["",""],["24:00","07:00"],["21:01","06:60"],["12",""],["","x"],[null,"07:00"]])
        assert.equal(logic.scheduleTimePatch(a,b,s),null);
    assert.equal(logic.scheduleTimePatch("21:00","07:00",settings({nightLightSchedule:"sun"})),null);
    assert.deepEqual(plain(logic.scheduleTimePatch("07:00","07:00",s)),{nightLightStartMinute:420,nightLightEndMinute:420});
    assert.equal(s.startMinute,1260);
    assert.equal(s.endMinute,420);
});

test("solar transitions preserve night after polar darkness and never advertise a no-op edge", () => {
    const s = settings({nightLightSchedule: "sun", weatherLocationName: "Tromso",
        weatherLatitude: 69.65, weatherLongitude: 18.96});
    const firstRise = logic.sunTimes(Date.UTC(2026, 0, 15, 11), 69.65, 18.96).sunrise;
    assert.ok(Number.isFinite(firstRise));
    const before = logic.evaluate(s, firstRise - 1, null, 0);
    assert.equal(before.wanted, true);
    assert.equal(before.temperature, 3500);
    assert.equal(before.next, firstRise);
    assert.equal(logic.evaluate(s, firstRise, null, 0).wanted, false);
    assert.equal(logic.evaluate(s, firstRise, null, 3).temperature, 3500);
    const beforeDark = logic.evaluate(s, Date.UTC(2026, 6, 25, 12), null, 0);
    assert.equal(beforeDark.wanted, false);
    assert.ok(beforeDark.next > Date.UTC(2026, 6, 25, 12));
    assert.equal(logic.evaluate(s, beforeDark.next, null, 0).wanted, true);
    const previous = process.env.TZ;
    try {
        const instants = [Date.UTC(2026,0,15,0), firstRise-1, firstRise,
            Date.UTC(2026,4,18,22), Date.UTC(2026,6,25,23), Date.UTC(2026,10,28,0)];
        const read = () => plain(instants.map(now=>logic.evaluate(s, now, null, 0)));
        process.env.TZ = "UTC";
        const baseline = read();
        for (const tz of ["Pacific/Kiritimati", "America/Adak", "Asia/Seoul", "America/New_York"]) {
            process.env.TZ = tz;
            assert.deepEqual(read(), baseline, tz);
        }
    } finally { process.env.TZ = previous; }
});
