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
equal(defaults.schemaVersion, 2);
equal(defaults.widgetOrder, ["clock", "timer", "memo", "media"]);
equal(defaults.widgetEnabled, ["clock", "timer"]);
equal(defaults.islandAutoCollapseSeconds, 6);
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
equal(hostile.widgetOrder, ["media", "memo", "clock", "timer"]);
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

equal(schema.isNightHour(23, 19, 7), true);
equal(schema.isNightHour(6, 19, 7), true);
equal(schema.isNightHour(7, 19, 7), false);
equal(schema.isNightHour(19, 19, 7), true);
equal(schema.isNightHour(12, 9, 17), true);
equal(schema.isNightHour(18, 9, 17), false);
equal(schema.isNightHour(12, 7, 7), false);

const current = schema.normalize({flavour: "Mint", memo: "private", recentApps: ["private.app"], pinnedApps: ["secret.app"],
    doNotDisturb: true, shellNotifications: true, tipsSeen: true, widgetOrder: ["memo", "clock", "timer", "media"]});
const backup = JSON.parse(schema.exportProfile(current));
equal(backup.format, "marshmallow-customization");
for (const key of ["memo", "recentApps", "pinnedApps", "doNotDisturb", "shellNotifications", "tipsSeen", "customProfiles"]) {
    equal(Object.hasOwn(backup.settings, key), false);
}
equal(schema.importProfile(JSON.stringify(backup)), backup.settings);
equal(schema.importProfile(JSON.stringify({format: backup.format, version: 1, settings: {flavour: "Cream"}})), {flavour: "Cream"});
rejects(() => schema.importProfile("{"), /JSON/);
for (const value of [null, [], {version: 1, settings: {}}, {...backup, version: 999}, {...backup, settings: []}]) {
    rejects(() => schema.importProfile(JSON.stringify(value)), /버전 1/);
}
for (const values of [{}, {memo: "do not import"}, {islandWidth: 900}, {islandEnabled: "false"},
    {widgetOrder: ["clock"]}, {widgetEnabled: ["clock", "clock"]}, {nightStartHour: 1.5}, {flavour: null}]) {
    rejects(() => schema.importProfile(JSON.stringify({...backup, settings: values})), /설정|범위/);
}
rejects(() => schema.importProfile(" ".repeat(65537)), /64KB/);

const presets = schema.normalize({customProfiles: [{name: "  집중  ", settings: current},
    {name: "집중", settings: {}}, {name: "", settings: {}}, {name: "다른 이름", settings: {flavour: "Lavender", customProfiles: [{name: "nested"}]}}]});
equal(presets.customProfiles.length, 2);
equal(presets.customProfiles[0].name, "집중");
equal(Object.hasOwn(presets.customProfiles[0].settings, "memo"), false);
equal(Object.hasOwn(presets.customProfiles[1].settings, "customProfiles"), false);
equal(schema.normalize({customProfiles: Array.from({length: 20}, (_, i) => ({name: String(i), settings: {}}))}).customProfiles.length, 8);
for (const id of ["soft", "focus", "evening", "minimal"]) {
    const preset = schema.preset(id);
    assert(preset && Object.keys(preset).length >= 8); assertions++;
    equal(schema.importProfile(JSON.stringify({...backup, settings: preset})), plain(preset));
}
equal(schema.preset("__proto__"), null);
equal(schema.preset("unknown"), null);
console.log(`PASS settings schema: ${assertions} migration, validation, privacy, schedule, and preset assertions`);
