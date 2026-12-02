#!/usr/bin/env node
// No Qt dependency: exercise the same schema imported by Config.qml.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const schema = {};
vm.createContext(schema);
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/SettingsSchema.js"), "utf8")
    .replace(/^\.pragma library\s*/m, ""), schema);
const plain = value => JSON.parse(JSON.stringify(value));
let assertions = 0;
function equal(actual, expected) { assert.deepEqual(plain(actual), expected); assertions++; }
function rejects(body, pattern) { assert.throws(body, pattern); assertions++; }

const defaults = schema.normalize({});
equal(defaults.schemaVersion, 4);
equal(defaults.widgetOrder, ["clock", "timer", "memo", "media", "calendar", "tasks", "weather"]);
equal(defaults.widgetEnabled, ["clock", "timer"]);
equal(defaults.islandAutoCollapseSeconds, 6);
equal(defaults.accentMode, "palette");
equal(defaults.customAccent, "#934358");
equal(defaults.surfaceRadius, 16);
equal(defaults.mediaArtworkMode, "local");
equal(defaults.mediaSeekStep, 10);
equal(defaults.calendarWeekStart, "system");
equal(defaults.tasksShowCompleted, true);
equal(defaults.tasks, []);
equal(schema.normalize(null), plain(defaults));
equal(schema.normalize([]), plain(defaults));

const legacy = schema.normalize({animationScale: 0, useSystemFont: true, desktopWidget: false, memo: "보관할 메모"});
equal(legacy.animationsEnabled, false);
equal(legacy.fontChoice, "system");
equal(legacy.desktopWidget, false);
equal(legacy.memo, "보관할 메모");
equal(schema.normalize({animationScale: 2, useSystemFont: false}).speed, 0.5);

const hostile = schema.normalize({widgetOrder: ["media", "bad", "media", {}, "memo"], widgetEnabled: ["memo", "memo", "bad"],
    islandWidth: Infinity, islandAutoCollapseSeconds: -20, focusMinutes: 600, breakMinutes: 0,
    nightStartHour: 99, nightEndHour: "6", shellNotifications: "yes", memo: "a".repeat(3000),
    pinnedApps: ["valid.app", "valid.app", "bad;command", "../path"], customProfiles: null});
equal(hostile.widgetOrder, ["media", "memo", "clock", "timer", "calendar", "tasks", "weather"]);
equal(hostile.widgetEnabled, ["memo"]);
equal(hostile.islandWidth, 360);
equal(hostile.islandAutoCollapseSeconds, 0);
equal(hostile.focusMinutes, 120);
equal(hostile.breakMinutes, 1);
equal(hostile.nightStartHour, 23);
equal(hostile.nightEndHour, 7);
equal(hostile.shellNotifications, false);
equal(hostile.memo.length, 2000);
equal(hostile.pinnedApps, ["valid.app"]);
equal(schema.normalize({widgetEnabled: []}).widgetEnabled, []);
equal(schema.normalize({islandWidth: 999, speed: 0}).islandWidth, 480);
equal(schema.normalize({schemaVersion: 2, widgetOrder: ["media", "memo", "timer", "clock"]}).widgetOrder,
    ["media", "memo", "timer", "clock", "calendar", "tasks", "weather"]);
equal(schema.normalize({customAccent: "#ABCDEF"}).customAccent, "#abcdef");
equal(schema.normalize({customAccent: "red", accentMode: "invalid", surfaceRadius: 999}).customAccent, "#934358");
equal(schema.normalize({surfaceRadius: 999}).surfaceRadius, 28);
equal(schema.normalize({surfaceRadius: -2}).surfaceRadius, 8);
equal(schema.normalize({mediaSeekStep: 900, mediaArtworkMode: "remote"}).mediaSeekStep, 60);
equal(schema.normalize({mediaSeekStep: 0}).mediaSeekStep, 5);
equal(schema.normalize({mediaArtworkMode: "remote"}).mediaArtworkMode, "local");
equal(schema.normalize({calendarWeekStart: "friday"}).calendarWeekStart, "system");

const taskData = [null, {id: "first", text: "  할 일 <b>그대로</b>  ", done: true, secret: "omit"},
    {id: "first", text: "duplicate"}, {id: "../bad", text: "bad"}, {id: "blank", text: "  "},
    {id: "long", text: "가".repeat(200), done: "true"}, {id: "__proto__", text: "ordinary bounded id"}];
equal(schema.normalize({tasks: taskData}).tasks, [
    {id: "first", text: "할 일 <b>그대로</b>", done: true},
    {id: "long", text: "가".repeat(160), done: false},
    {id: "__proto__", text: "ordinary bounded id", done: false}
]);
equal(schema.normalize({tasks: {id: "bad"}}).tasks, []);
equal(schema.normalize({tasks: Array.from({length: 120}, (_, i) => ({id: "task_" + i, text: "할 일 " + i}))}).tasks.length, 100);

equal(schema.isNightHour(23, 19, 7), true);
equal(schema.isNightHour(6, 19, 7), true);
equal(schema.isNightHour(7, 19, 7), false);
equal(schema.isNightHour(19, 19, 7), true);
equal(schema.isNightHour(12, 9, 17), true);
equal(schema.isNightHour(18, 9, 17), false);
equal(schema.isNightHour(12, 7, 7), false);

const current = schema.normalize({flavour: "Mint", memo: "private", recentApps: ["private.app"], pinnedApps: ["secret.app"],
    doNotDisturb: true, shellNotifications: true, tipsSeen: true, tasks: [{id: "private", text: "개인 작업"}],
    widgetOrder: ["memo", "clock", "timer", "media"]});
const backup = JSON.parse(schema.exportProfile(current));
equal(backup.format, "marshmallow-customization");
for (const key of ["memo", "tasks", "recentApps", "pinnedApps", "doNotDisturb", "shellNotifications", "tipsSeen", "customProfiles",
                  "weatherEnabled", "weatherLocationName", "weatherLatitude", "weatherLongitude"]) {
    equal(Object.hasOwn(backup.settings, key), false);
}
equal(schema.importProfile(JSON.stringify(backup)), backup.settings);
equal(schema.importProfile(JSON.stringify({format: backup.format, version: 1, settings: {flavour: "Cream"}})), {flavour: "Cream"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {customAccent: "#ABCDEF", accentMode: "custom"}})),
    {customAccent: "#abcdef", accentMode: "custom"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["media", "memo", "timer", "clock"]}})),
    {widgetOrder: ["media", "memo", "timer", "clock", "calendar", "tasks", "weather"]});
equal(schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["tasks", "calendar", "clock", "timer", "memo", "media"]}})),
    {widgetOrder: ["tasks", "calendar", "clock", "timer", "memo", "media", "weather"]});
equal(defaults.weatherEnabled, false);
equal(schema.normalize({weatherEnabled: true}).weatherEnabled, false);
const located = {weatherEnabled: true, weatherLocationName: "서울", weatherLatitude: 37.57, weatherLongitude: 126.98};
equal(schema.normalize(located).weatherEnabled, true);
equal(schema.normalize({...located, weatherLatitude: 100}).weatherLocationName, "");
equal(schema.normalize({...located, weatherLongitude: NaN}).weatherEnabled, false);
equal(schema.normalize({...located, weatherLocationName: "도시\n이름"}).weatherEnabled, false);
equal(schema.normalize({weatherSceneMode: "snow", weatherIntensity: 500, weatherUnits: "kelvin"}).weatherIntensity, 100);
equal(schema.normalize({weatherSceneMode: "snow"}).weatherSceneMode, "snow");
equal(schema.normalize({weatherUnits: "kelvin"}).weatherUnits, "celsius");
for (const key of ["weatherEnabled", "weatherLocationName", "weatherLatitude", "weatherLongitude"])
    equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize(located))).settings, key), false);
rejects(() => schema.importProfile("{"), /JSON/);
for (const value of [null, [], {version: 1, settings: {}}, {...backup, version: 999}, {...backup, settings: []}]) {
    rejects(() => schema.importProfile(JSON.stringify(value)), /버전 1/);
}
for (const values of [{}, {memo: "do not import"}, {islandWidth: 900}, {islandEnabled: "false"},
    {widgetOrder: ["clock"]}, {widgetEnabled: ["clock", "clock"]}, {nightStartHour: 1.5}, {flavour: null},
    {tasks: [{id: "private", text: "do not import"}]}, {customAccent: "#abc"}, {customAccent: "#gg0000"},
    {surfaceRadius: 2}, {mediaArtworkMode: "remote"}, {mediaSeekStep: 2}, {calendarWeekStart: "friday"},
    {weatherEnabled: true}, {weatherLatitude: 37}, {weatherIntensity: 101}, {weatherSceneMode: "tornado"}, {weatherUnits: "kelvin"}]) {
    rejects(() => schema.importProfile(JSON.stringify({...backup, settings: values})), /설정|범위/);
}
rejects(() => schema.importProfile(" ".repeat(65537)), /64KB/);

const presets = schema.normalize({customProfiles: [{name: "  집중  ", settings: current},
    {name: "집중", settings: {}}, {name: "", settings: {}}, {name: "다른 이름", settings: {flavour: "Lavender", customProfiles: [{name: "nested"}]}}]});
equal(presets.customProfiles.length, 2);
equal(presets.customProfiles[0].name, "집중");
equal(Object.hasOwn(presets.customProfiles[0].settings, "memo"), false);
equal(Object.hasOwn(presets.customProfiles[0].settings, "tasks"), false);
equal(Object.hasOwn(presets.customProfiles[1].settings, "customProfiles"), false);
equal(schema.normalize({customProfiles: Array.from({length: 20}, (_, i) => ({name: String(i), settings: {}}))}).customProfiles.length, 8);
for (const id of ["soft", "focus", "evening", "minimal", "planner", "listening"]) {
    const preset = schema.preset(id);
    assert(preset && Object.keys(preset).length >= 8); assertions++;
    equal(schema.importProfile(JSON.stringify({...backup, settings: preset})), plain(preset));
}
equal(schema.preset("__proto__"), null);
equal(schema.preset("unknown"), null);
console.log(`PASS settings schema: ${assertions} migration, validation, privacy, schedule, and preset assertions`);
