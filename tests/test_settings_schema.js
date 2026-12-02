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
equal(defaults.material, "milk");
equal(defaults.decoration, "none");
equal(defaults.customColorsEnabled, false);
equal(defaults.surfaceRoundness, 24);
equal(defaults.effectLayers, []);
equal(defaults.effectStrength, 55);
equal(defaults.surfaceMaterials, {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"});
equal(defaults.pressResponse, "classic");
equal(defaults.favoriteThemes, []);
equal(defaults.widgetOrder, ["clock", "timer", "memo", "media", "calendar", "tasks", "weather"]);
equal(defaults.widgetEnabled, ["clock", "timer"]);
equal(defaults.islandAutoCollapseSeconds, 6);
equal(defaults.accentMode, "palette");
equal(defaults.customAccent, "#A34F70");
equal(defaults.surfaceRadius, 24);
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
const versionTwo = schema.normalize({schemaVersion: 2, flavour: "Mint", material: "translucent", opacityPercent: 88,
    reducedMotion: true, widgetEnabled: ["memo"], islandEnabled: false});
equal(versionTwo.schemaVersion, 4);
equal(versionTwo.material, "translucent");
equal(versionTwo.opacityPercent, 88);
equal(versionTwo.reducedMotion, true);
equal(versionTwo.widgetEnabled, ["memo"]);
equal(versionTwo.islandEnabled, false);
equal(versionTwo.customColorsEnabled, false);
equal(versionTwo.decoration, "none");
const previousLook = {schemaVersion: 3, flavour: "Lavender", material: "jelly", decoration: "hearts", opacityPercent: 88,
    surfaceRoundness: 36, glossStrength: 88, textureStrength: 52, decorationStrength: 34, shadowStrength: 72,
    customColorsEnabled: true, customAccent: "#85479B", customTint: "#DDB0EA", reducedMotion: true,
    widgetEnabled: ["memo"], islandEnabled: false};
const versionThree = schema.normalize(previousLook);
for (const key of Object.keys(previousLook)) {
    equal(versionThree[key], key === "schemaVersion" ? 4 : previousLook[key]);
}
equal(versionThree.effectLayers, []);
equal(versionThree.surfaceMaterials, plain(defaults.surfaceMaterials));
equal(versionThree.pressResponse, "classic");
const plannerThree = schema.normalize({schemaVersion: 3, accentMode: "custom", customAccent: "#abcdef", surfaceRadius: 8,
    widgetEnabled: ["calendar", "tasks", "media"], widgetOrder: ["tasks", "calendar", "media", "clock", "timer", "memo"],
    calendarWeekStart: "monday", tasksShowCompleted: false, tasks: [{id: "keep", text: "보관할 작업", done: true}],
    mediaArtworkMode: "all", mediaSeekStep: 30});
equal(plannerThree.schemaVersion, 4);
equal(plannerThree.accentMode, "custom");
equal(plannerThree.customColorsEnabled, false);
equal(plannerThree.customAccent, "#ABCDEF");
equal(plannerThree.surfaceRoundness, 8);
equal(plannerThree.surfaceRadius, 8);
equal(plannerThree.widgetEnabled, ["calendar", "tasks", "media"]);
equal(plannerThree.widgetOrder, ["tasks", "calendar", "media", "clock", "timer", "memo", "weather"]);
equal(plannerThree.calendarWeekStart, "monday");
equal(plannerThree.tasksShowCompleted, false);
equal(plannerThree.tasks, [{id: "keep", text: "보관할 작업", done: true}]);
equal(plannerThree.mediaArtworkMode, "all");
equal(plannerThree.mediaSeekStep, 30);
for (const radius of [8, 16, 28, 40]) {
    equal(schema.normalize({surfaceRadius: radius}).surfaceRoundness, radius);
    equal(schema.normalize({surfaceRoundness: radius}).surfaceRadius, radius);
}
equal(schema.normalize({surfaceRoundness: 38, surfaceRadius: 16}).surfaceRadius, 38);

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
const invalidLook = schema.normalize({material: "unknown", decoration: "confetti", surfaceRoundness: 100,
    glossStrength: -1, textureStrength: Infinity, decorationStrength: "80", shadowStrength: 140,
    customColorsEnabled: "true", customAccent: "url(example)", customTint: "#Ff00aA"});
equal(invalidLook.material, "milk");
equal(invalidLook.decoration, "none");
equal(invalidLook.surfaceRoundness, 40);
equal(invalidLook.glossStrength, 0);
equal(invalidLook.textureStrength, 45);
equal(invalidLook.decorationStrength, 40);
equal(invalidLook.shadowStrength, 100);
equal(invalidLook.customColorsEnabled, false);
equal(invalidLook.customAccent, "#A34F70");
equal(invalidLook.customTint, "#FF00AA");
const invalidLayers = schema.normalize({effectLayers: ["aurora", "aurora", "bad", {}, "sugar", "prism"], effectStrength: 120,
    surfaceMaterials: {panel: "glass", dock: "invalid", widget: null, control: "honey", unknown: "pearl"},
    pressResponse: "bounce", favoriteThemes: ["moon-pearl", "moon-pearl", "../bad", "a b", "UPPER", "", "bad\n", "valid-future-id"]});
equal(invalidLayers.effectLayers, ["aurora", "sugar"]);
equal(invalidLayers.effectStrength, 100);
equal(invalidLayers.surfaceMaterials, {panel: "glass", dock: "inherit", widget: "inherit", control: "honey"});
equal(invalidLayers.pressResponse, "classic");
equal(invalidLayers.favoriteThemes, ["moon-pearl", "valid-future-id"]);
equal(schema.normalize({effectLayers: "sugar", effectStrength: -1}).effectLayers, []);
equal(schema.normalize({effectStrength: -1}).effectStrength, 0);
equal(schema.normalize({effectStrength: Infinity}).effectStrength, 55);
equal(schema.normalize({effectStrength: 55.7}).effectStrength, 56);
equal(schema.normalize({surfaceMaterials: []}).surfaceMaterials, plain(defaults.surfaceMaterials));
equal(schema.normalize({surfaceMaterials: {panel: "pearl"}}).surfaceMaterials,
    {panel: "pearl", dock: "inherit", widget: "inherit", control: "inherit"});
equal(schema.normalize({favoriteThemes: Array.from({length: 40}, (_, i) => "theme-" + i)}).favoriteThemes.length, 32);
for (const response of ["classic", "squish", "lift", "tilt"]) equal(schema.normalize({pressResponse: response}).pressResponse, response);
equal(schema.normalize({schemaVersion: 2, widgetOrder: ["media", "memo", "timer", "clock"]}).widgetOrder,
    ["media", "memo", "timer", "clock", "calendar", "tasks", "weather"]);
equal(schema.normalize({customAccent: "#ABCDEF"}).customAccent, "#ABCDEF");
equal(schema.normalize({customAccent: "red", accentMode: "invalid", surfaceRadius: 999}).customAccent, "#A34F70");
equal(schema.normalize({surfaceRadius: 999}).surfaceRadius, 40);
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
    doNotDisturb: true, shellNotifications: true, tipsSeen: true, favoriteThemes: ["moon-pearl"],
    pressResponse: "tilt", tasks: [{id: "private", text: "개인 작업"}], widgetOrder: ["memo", "clock", "timer", "media"]});
const backup = JSON.parse(schema.exportProfile(current));
equal(backup.format, "marshmallow-customization");
for (const key of ["memo", "tasks", "recentApps", "pinnedApps", "doNotDisturb", "shellNotifications", "tipsSeen", "customProfiles", "favoriteThemes",
                  "weatherEnabled", "weatherLocationName", "weatherLatitude", "weatherLongitude"]) {
    equal(Object.hasOwn(backup.settings, key), false);
}
equal(schema.importProfile(JSON.stringify(backup)), backup.settings);
equal(schema.importProfile(JSON.stringify({format: backup.format, version: 1, settings: {flavour: "Cream"}})), {flavour: "Cream"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {customAccent: "#aBcDeF", customTint: "#f1e2d3"}})),
    {customAccent: "#ABCDEF", customTint: "#F1E2D3"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {customAccent: "#ABCDEF", accentMode: "custom"}})),
    {customAccent: "#ABCDEF", accentMode: "custom"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["media", "memo", "timer", "clock"]}})),
    {widgetOrder: ["media", "memo", "timer", "clock", "calendar", "tasks", "weather"]});
for (const values of [{surfaceRadius: 8}, {surfaceRoundness: 8}, {surfaceRadius: 8, surfaceRoundness: 8}]) {
    const imported = schema.importProfile(JSON.stringify({...backup, settings: values}));
    equal(imported, {surfaceRadius: 8, surfaceRoundness: 8});
    equal(schema.normalize({...current, ...imported}).surfaceRoundness, 8);
}
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {surfaceRadius: 16, surfaceRoundness: 28}})), /설정|범위/);
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["clock", "clock", "memo", "media"]}})), /설정|범위/);
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["clock", "timer", "memo", "calendar"]}})), /설정|범위/);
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
for (const value of [null, [], {version: 1, settings: {}}, {...backup, version: 999}, {...backup, settings: []},
    {...backup, version: "1"}, {...backup, extra: "unknown"}]) {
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
for (const values of [{material: "unknown"}, {decoration: "unknown"}, {surfaceRoundness: 7}, {surfaceRoundness: 40.5},
    {glossStrength: 101}, {textureStrength: -1}, {decorationStrength: "20"}, {shadowStrength: null},
    {customColorsEnabled: "true"}, {customAccent: "red"}, {customAccent: "#123"}, {customTint: "#12345678"},
    {customTint: "#123456\n"}, {customTint: null}, {customAccent: ["#112233"]}]) {
    rejects(() => schema.importProfile(JSON.stringify({...backup, settings: values})), /설정|범위/);
}
for (const values of [{effectLayers: "prism"}, {effectLayers: ["prism", "prism"]}, {effectLayers: ["unknown"]},
    {effectLayers: ["prism", "aurora", "sugar"]}, {effectLayers: [null]}, {effectStrength: 101}, {effectStrength: 0.5},
    {effectStrength: null}, {surfaceMaterials: {panel: "glass"}}, {surfaceMaterials: []}, {surfaceMaterials: null},
    {surfaceMaterials: {...plain(defaults.surfaceMaterials), panel: "unknown"}},
    {surfaceMaterials: {...plain(defaults.surfaceMaterials), extra: "milk"}}, {pressResponse: "bounce"},
    {favoriteThemes: ["moon-pearl"]}]) {
    rejects(() => schema.importProfile(JSON.stringify({...backup, settings: values})), /설정|범위/);
}
const reversedOverrides = {control: "sticker", widget: "knit", dock: "pearl", panel: "glass"};
const importedLayers = schema.importProfile(JSON.stringify({...backup, settings: {
    effectLayers: ["aurora", "foil"], effectStrength: 0, surfaceMaterials: reversedOverrides, pressResponse: "squish"}}));
equal(importedLayers, {effectLayers: ["aurora", "foil"], effectStrength: 0,
    surfaceMaterials: {panel: "glass", dock: "pearl", widget: "knit", control: "sticker"}, pressResponse: "squish"});
const hostileOverrides = JSON.parse('{"panel":"glass","dock":"inherit","widget":"inherit","control":"inherit","__proto__":{"polluted":true}}');
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {surfaceMaterials: hostileOverrides}})), /설정|범위/);
equal(Object.prototype.hasOwnProperty.call({}, "polluted"), false);
// A partial version-1 profile must not inject defaults for the newly added fields.
const oldPartial = schema.importProfile(JSON.stringify({...backup, settings: {material: "pudding", customTint: "#FFEEDD"}}));
equal(Object.keys(oldPartial).sort(), ["customTint", "material"]);
const afterPartial = schema.normalize({...current, ...importedLayers, ...oldPartial});
equal(afterPartial.effectLayers, ["aurora", "foil"]);
equal(afterPartial.pressResponse, "squish");
equal(afterPartial.favoriteThemes, ["moon-pearl"]);
equal(afterPartial.tasks, plain(current.tasks));

const customLook = schema.normalize({...current, material: "jelly", decoration: "hearts", surfaceRoundness: 36,
    glossStrength: 84, textureStrength: 62, decorationStrength: 31, shadowStrength: 72,
    customColorsEnabled: true, customAccent: "#ac4772", customTint: "#f2b8ce", effectLayers: ["prism", "sugar"],
    effectStrength: 72, surfaceMaterials: {panel: "glass", dock: "honey", widget: "knit", control: "pearl"}});
const customBackup = JSON.parse(schema.exportProfile(customLook));
equal(schema.importProfile(JSON.stringify(customBackup)), customBackup.settings);
const savedLook = schema.normalize({customProfiles: [{name: "나만의 젤리", settings: customLook}]}).customProfiles[0];
equal(savedLook.settings, plain(schema.profile(customLook)));
// All copies used by queued writes and saved profiles own their nested values.
const normalizedCopy = schema.normalize(customLook);
const profileCopy = schema.profile(customLook);
normalizedCopy.effectLayers.push("foil");
normalizedCopy.surfaceMaterials.panel = "sticker";
profileCopy.effectLayers[0] = "bubbles";
profileCopy.surfaceMaterials.widget = "milk";
equal(customLook.effectLayers, ["prism", "sugar"]);
equal(customLook.surfaceMaterials, {panel: "glass", dock: "honey", widget: "knit", control: "pearl"});
customLook.effectLayers[0] = "aurora";
customLook.surfaceMaterials.dock = "paper";
equal(savedLook.settings.effectLayers, ["prism", "sugar"]);
equal(savedLook.settings.surfaceMaterials.dock, "honey");
const cloned = schema.clone({nested: {values: ["a", {b: 1}]}});
const clonedAgain = schema.clone(cloned);
clonedAgain.nested.values[1].b = 2;
equal(cloned.nested.values[1].b, 1);
equal(schema.sameValue({a: 1, b: [2]}, {b: [2], a: 1}), true);
equal(schema.sameValue(["prism", "foil"], ["foil", "prism"]), false);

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
    equal(preset.accentMode, "palette");
    equal(preset.customColorsEnabled, false);
}
equal(schema.preset("planner").widgetEnabled, ["calendar", "tasks", "clock"]);
equal(schema.preset("listening").mediaArtworkMode, "local");
equal(schema.preset("__proto__"), null);
equal(schema.preset("unknown"), null);
console.log(`PASS settings schema: ${assertions} migration, validation, privacy, schedule, and preset assertions`);
