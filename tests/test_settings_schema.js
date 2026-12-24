#!/usr/bin/env node
// No Qt dependency: exercise the same schema imported by Config.qml.
const assert = require("node:assert/strict");
const schema = require("./qml_js_loader")("SettingsSchema.js");
const plain = value => JSON.parse(JSON.stringify(value));
let assertions = 0;
function equal(actual, expected) { assert.deepEqual(plain(actual), expected); assertions++; }
function rejects(body, pattern) { assert.throws(body, pattern); assertions++; }

const ownedFocus = {endsAt: 100000, total: 60, paused: false, pausedMilliseconds: 0,
    focus: true, rest: false, quietOwned: true, quietBefore: false};
for (const quiet of [false, true]) {
    const previous = {timerSession: ownedFocus, doNotDisturb: true};
    equal(schema.quietOwnershipPatch(previous, {doNotDisturb: quiet}),
        {doNotDisturb: quiet, timerSession: {...ownedFocus, quietOwned: false}});
    equal(previous.timerSession, ownedFocus);
    equal(previous.timerSession.quietOwned, true);
}
for (const patch of [{memo: "draft"}, {doNotDisturb: "false"},
    {doNotDisturb: true, timerSession: ownedFocus}, {doNotDisturb: false, timerSession: null}])
    equal(schema.quietOwnershipPatch({timerSession: ownedFocus}, patch), patch);
equal(schema.quietOwnershipPatch({timerSession: {...ownedFocus, quietOwned: false}}, {doNotDisturb: true}), {doNotDisturb: true});
equal(schema.quietOwnershipPatch({timerSession: null}, {doNotDisturb: false}), {doNotDisturb: false});
const defaults = schema.normalize({});
equal(defaults.reachHand, "off");
for (const mode of ["off", "left", "right"]) {
    equal(schema.normalize({reachHand:mode}).reachHand, mode);
    equal(schema.lookOnly({reachHand:mode,flavour:"Mint"}), {flavour:"Mint"});
    equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize({reachHand:mode}))).settings,"reachHand"), false);
}
for (const invalid of [null,true,0,"LEFT","center",{},[]]) equal(schema.normalize({reachHand:invalid}).reachHand,"off");
const iconPrefs = {appIconMode:"pack",appIconTheme:"Dessert-Dark",appIconOverlay:true};
equal(schema.importProfile(schema.exportProfile(iconPrefs,false,"icons")),iconPrefs);
for (const bad of ["../escape","/tmp/pack","https://example.com","hicolor","Dessert\n","x".repeat(81),null]) {
    equal(schema.normalize({appIconTheme:bad}).appIconTheme,"");
    rejects(() => schema.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,
        settings:{appIconTheme:bad}})),/설정|범위/);
}
equal(schema.normalize({appIconMode:"unknown"}).appIconMode,"custom");
equal(schema.normalize({appIconOverlay:"true"}).appIconOverlay,false);
equal(schema.profileKeys.includes("iconThemeChoices"),false);
const widgetGeometry = {widgetWidth:"wide",widgetSpacing:"airy",widgetColumnLimit:2,widgetFlow:"edge"};
for (const key of Object.keys(widgetGeometry)) {
    equal(schema.normalize(widgetGeometry)[key],widgetGeometry[key]);
    equal(schema.normalize({[key]:"__proto__"})[key],defaults[key]);
    equal(schema.scopedProfile(schema.normalize(widgetGeometry),"layout")[key],widgetGeometry[key]);
}
equal(schema.importProfile(schema.exportProfile(widgetGeometry,false,"layout")),widgetGeometry);
equal(schema.normalize({widgetColumnLimit:"2"}).widgetColumnLimit,0);
equal(schema.normalize({widgetColumnLimit:99}).widgetColumnLimit,0);
rejects(() => schema.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,
    settings:{widgetColumnLimit:99}})),/설정|범위/);
equal(defaults.autoPowerMode, false);
equal(defaults.timerCompletionSound, false);
equal(schema.normalize({timerCompletionSound:true}).timerCompletionSound, true);
equal(schema.normalize({timerCompletionSound:"true"}).timerCompletionSound, false);
equal(schema.normalize({autoPowerMode:true}).autoPowerMode, true);
for (const invalid of [null, 1, "true", {}, []]) equal(schema.normalize({autoPowerMode:invalid}).autoPowerMode, false);
equal(schema.profileKeys.includes("autoPowerMode"), false);
equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize({autoPowerMode:true}))).settings,"autoPowerMode"),false);
equal(schema.lookOnly({autoPowerMode:true,flavour:"Mint"}),{flavour:"Mint"});
equal(defaults.rotationLock, false);
equal(schema.normalize({rotationLock:true}).rotationLock, true);
for (const invalid of [null, 1, "true", {}, []]) equal(schema.normalize({rotationLock:invalid}).rotationLock, false);
equal(schema.profileKeys.includes("rotationLock"), false);
equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize({rotationLock:true}))).settings,"rotationLock"),false);
equal(defaults.autoLockMinutes, 0);
for (const minutes of [0, 5, 10, 15, 30]) equal(schema.normalize({autoLockMinutes:minutes}).autoLockMinutes, minutes);
for (const invalid of [-1, 1, 300, 5.5, "5", null, true, Infinity]) equal(schema.normalize({autoLockMinutes:invalid}).autoLockMinutes, 0);
equal(schema.profileKeys.includes("autoLockMinutes"), false);
equal(schema.profile(schema.normalize({autoLockMinutes:5})).autoLockMinutes === undefined, true);
equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize({autoLockMinutes:5}))).settings, "autoLockMinutes"), false);
equal(defaults.schemaVersion, 5);
equal(defaults.recentAppsRecording, true);
equal(schema.normalize({recentApps:["firefox","kate"]}).recentApps, ["firefox","kate"]);
equal(schema.normalize({recentAppsRecording:false,recentApps:["firefox","kate"]}).recentApps, []);
equal(schema.normalize({recentAppsRecording:false}).recentAppsRecording, false);
equal(schema.normalize({recentAppsRecording:"false"}).recentAppsRecording, true);
equal(Object.prototype.hasOwnProperty.call(JSON.parse(schema.exportProfile(schema.normalize({recentAppsRecording:false}))).settings,"recentAppsRecording"),false);
equal(Object.prototype.hasOwnProperty.call(JSON.parse(schema.exportProfile(schema.normalize({recentApps:["firefox"]}))).settings,"recentApps"),false);
rejects(() => schema.importProfile('{"format":"marshmallow-customization","version":1,"settings":{"recentAppsRecording":true}}'), /recentAppsRecording/);
equal(defaults.textScale, 1);
equal(schema.normalize({schemaVersion: 2}).textScale, 1);
equal(schema.normalize({textScale: 1.15}).textScale, 1.15);
equal(schema.normalize({textScale: 3}).textScale, 1.3);
equal(schema.normalize({textScale: -1}).textScale, 0.9);
equal(schema.normalize({textScale: "1.3"}).textScale, 1);
equal(schema.lookOnly({textScale: 1.3, flavour: "Mint"}), {flavour: "Mint"});
equal(defaults.pressColorMode, "auto");
equal(defaults.customPressColor, "");
equal(schema.normalize({pressColorMode: "invalid", customPressColor: "#ABC"}).customPressColor, "");
const accessibility = {highContrast: true, reduceTransparency: true};
equal(schema.lookOnly({...accessibility, pressColorMode: "custom"}), {pressColorMode: "custom"});
for (const key of Object.keys(accessibility)) {
    equal(defaults[key], false);
    equal(schema.normalize({[key]: "true"})[key], false);
}
equal(schema.normalize({customPressColor: "#ab12cd"}).customPressColor, "#AB12CD");
equal(defaults.material, "milk");
equal(defaults.decoration, "none");
equal(defaults.customColorsEnabled, false);
equal(defaults.surfaceRoundness, 24);
equal(defaults.effectLayers, []);
equal(defaults.effectStrength, 55);
equal(defaults.graphicsQuality, "balanced");
equal(defaults.graphicsOnBattery, false);
equal(schema.normalize({graphicsOnBattery: true}).graphicsOnBattery, true);
equal(schema.normalize({graphicsOnBattery: "true"}).graphicsOnBattery, false);
equal(schema.lookOnly({graphicsOnBattery: true, flavour: "Mint"}), {flavour: "Mint"});
for (const value of ["simple", "balanced", "detail"]) {
    equal(schema.normalize({graphicsQuality: value}).graphicsQuality, value);
    equal(schema.importProfile(schema.exportProfile(schema.normalize({graphicsQuality: value}))).graphicsQuality, value);
}
equal(schema.normalize({graphicsQuality: "unknown"}).graphicsQuality, "balanced");
equal(schema.lookOnly({graphicsQuality: "simple", flavour: "Mint"}), {flavour: "Mint"});
rejects(() => schema.importProfile('{"format":"marshmallow-customization","version":1,"settings":{"graphicsQuality":"unknown"}}'), /graphicsQuality/);
equal(defaults.surfaceMaterials, {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"});
equal(defaults.pressResponse, "classic");
equal(defaults.favoriteThemes, []);
equal(defaults.favoriteFolders, []);
const folders = schema.normalize({favoriteFolders: ["/home/Work/", "/home/Work", "/home/work", "https://example.invalid", "/tmp/../etc"]});
equal(folders.favoriteFolders, ["/home/Work", "/home/work"]);
equal(schema.profileKeys.includes("favoriteFolders"), false);
equal(Object.hasOwn(JSON.parse(schema.exportProfile(folders)).settings, "favoriteFolders"), false);
rejects(() => schema.importProfile(JSON.stringify({format: "marshmallow-customization", version: 1, settings: {favoriteFolders: ["/private"]}})), /지원하지 않는 설정/);
equal(defaults.widgetOrder, ["clock", "timer", "memo", "media", "calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"]);
equal(defaults.widgetEnabled, ["clock", "timer"]);
equal(defaults.islandAutoCollapseSeconds, 6);
equal(schema.normalize(null), plain(defaults));
equal(schema.normalize([]), plain(defaults));

const layout = {controlCenterShortcuts: ["pairing", "tools", "notifications"], controlCenterHidden: ["remote"],
    islandSize: "large", islandTopMargin: "tight"};
equal(defaults.controlCenterShortcuts, ["notifications", "memo", "tasks", "capture", "appearance", "tips"]);
equal(defaults.controlCenterHidden, []);
equal(schema.normalize({controlCenterShortcuts: ["search", "bad", "search", "capture"]}).controlCenterShortcuts, ["search", "capture"]);
equal(schema.normalize({controlCenterShortcuts: []}).controlCenterShortcuts, []);
equal(schema.normalize({controlCenterHidden: ["appearance", "remote", "tips", "remote", "bad"]}).controlCenterHidden, ["remote"]);
for (const key of ["islandSize", "islandTopMargin"]) {
    equal(defaults[key], "standard");
    equal(schema.normalize({[key]: "invalid"})[key], "standard");
}
const cardData = {ddayTitle: "여행", ddayDate: "2028-02-29", habitTitle: "독서", habitCount: 12, habitGoal: 20};
const cardDefaults = {ddayTitle: "목표일", ddayDate: "", habitTitle: "물 마시기", habitCount: 0, habitGoal: 8};
const cards = schema.normalize({...layout, ...cardData, widgetEnabled: ["system", "shortcuts", "dday", "habit"]});
equal(cards.widgetEnabled, ["system", "shortcuts", "dday", "habit"]);
const sharedCards = schema.importProfile(schema.exportProfile(cards));
for (const [key, value] of Object.entries(layout)) equal(sharedCards[key], value);
for (const [key, value] of Object.entries(cardData)) {
    equal(defaults[key], cardDefaults[key]);
    equal(cards[key], value);
    equal(Object.hasOwn(sharedCards, key), false);
}
for (const key of ["ddayTitle", "habitTitle"]) {
    equal(schema.normalize({[key]: "가".repeat(39) + "🍓"})[key], "가".repeat(39));
    equal(schema.normalize({[key]: "가".repeat(41)})[key], "가".repeat(40));
}
for (const date of ["2027-02-29", "2026-04-31", "2026-1-09", "2026-15-01", 123]) {
    equal(schema.normalize({ddayDate: date}).ddayDate, "");
}
for (const [key, low] of [["habitCount", 0], ["habitGoal", 1]]) {
    equal(schema.normalize({[key]: -3})[key], low);
    equal(schema.normalize({[key]: 100})[key], 99);
    equal(schema.normalize({[key]: 3.6})[key], 4);
}
const oldOrder = ["weather", "tasks", "calendar", "media", "memo", "timer", "clock"];
equal(schema.importProfile(JSON.stringify({format: "marshmallow-customization", version: 1, settings: {widgetOrder: oldOrder}})).widgetOrder,
    oldOrder);

const legacy = schema.normalize({animationScale: 0, useSystemFont: true, desktopWidget: false, memo: "보관할 메모"});
equal(legacy.animationsEnabled, false);
equal(legacy.fontChoice, "system");
equal(legacy.desktopWidget, false);
equal(legacy.memo, "보관할 메모");
equal(schema.normalize({animationScale: 2, useSystemFont: false}).speed, 0.5);
const versionTwo = schema.normalize({schemaVersion: 2, flavour: "Mint", material: "translucent", opacityPercent: 88,
    reducedMotion: true, widgetEnabled: ["memo"], islandEnabled: false});
equal(versionTwo.schemaVersion, 5);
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
    equal(versionThree[key], key === "schemaVersion" ? 5 : previousLook[key]);
}
equal(versionThree.effectLayers, []);
equal(versionThree.surfaceMaterials, plain(defaults.surfaceMaterials));
equal(versionThree.pressResponse, "classic");

const hostile = schema.normalize({widgetOrder: ["media", "bad", "media", {}, "memo"], widgetEnabled: ["memo", "memo", "bad"],
    islandWidth: Infinity, islandAutoCollapseSeconds: -20, focusMinutes: 600, breakMinutes: 0,
    nightStartHour: 99, nightEndHour: "6", shellNotifications: "yes", memo: "a".repeat(3000),
    pinnedApps: ["valid.app", "valid.app", "bad;command", "../path"], customProfiles: null});
equal(hostile.widgetOrder, ["media", "memo", "clock", "timer", "calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"]);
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

equal(schema.isNightHour(23, 19, 7), true);
equal(schema.isNightHour(6, 19, 7), true);
equal(schema.isNightHour(7, 19, 7), false);
equal(schema.isNightHour(19, 19, 7), true);
equal(schema.isNightHour(12, 9, 17), true);
equal(schema.isNightHour(18, 9, 17), false);
equal(schema.isNightHour(12, 7, 7), false);

const current = schema.normalize({flavour: "Mint", memo: "private", recentApps: ["private.app"], pinnedApps: ["secret.app"],
    doNotDisturb: true, shellNotifications: true, tipsSeen: true, startHintShown: true, favoriteThemes: ["moon-pearl"],
    pressResponse: "tilt", widgetOrder: ["memo", "clock", "timer", "media"]});
// The first-start hint is remembered once shown: default not shown, kept on
// load, only an exact true counts, and a profile can never carry or set it.
equal(schema.normalize({}).startHintShown, false);
equal(current.startHintShown, true);
equal(schema.normalize({schemaVersion: 5, startHintShown: "yes"}).startHintShown, false);
equal(schema.normalize({schemaVersion: 5, tipsSeen: true}).startHintShown, false, "tips seen and hint shown stay separate");
equal(schema.profileKeys.includes("startHintShown"), false);
assert.throws(() => schema.importProfile(JSON.stringify({format: "marshmallow-customization", version: 1,
    settings: {startHintShown: true}})), /지원하지 않는 설정/);
const backup = JSON.parse(schema.exportProfile(current));
equal(backup.format, "marshmallow-customization");
for (const key of ["memo", "tasks", "recentApps", "pinnedApps", "doNotDisturb", "shellNotifications", "tipsSeen", "startHintShown", "customProfiles", "favoriteThemes",
                  "weatherEnabled", "weatherLocationName", "weatherLatitude", "weatherLongitude"]) {
    equal(Object.hasOwn(backup.settings, key), false);
}
equal(schema.importProfile(JSON.stringify(backup)), backup.settings);
equal(schema.importProfile(JSON.stringify({format: backup.format, version: 1, settings: {flavour: "Cream"}})), {flavour: "Cream"});
equal(schema.importProfile(JSON.stringify({...backup, settings: {customAccent: "#aBcDeF", customTint: "#f1e2d3"}})),
    {customAccent: "#ABCDEF", customTint: "#F1E2D3"});
// Older four- and six-widget orders gain the weather widget at the end; it stays disabled.
equal(schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["media", "memo", "timer", "clock"]}})),
    {widgetOrder: ["media", "memo", "timer", "clock", "calendar", "tasks", "weather"]});
equal(schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["tasks", "calendar", "clock", "timer", "memo", "media"]}})),
    {widgetOrder: ["tasks", "calendar", "clock", "timer", "memo", "media", "weather"]});
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["clock", "clock", "memo", "media"]}})), /설정|범위/);
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {widgetOrder: ["clock", "timer", "memo", "calendar"]}})), /설정|범위/);
equal(defaults.widgetEnabled.includes("weather"), false);
// Weather never reaches the network without an explicit, valid saved location.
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
for (const values of [{weatherEnabled: true}, {weatherLatitude: 37}, {weatherIntensity: 101}, {weatherSceneMode: "tornado"},
    {weatherUnits: "kelvin"}]) {
    rejects(() => schema.importProfile(JSON.stringify({...backup, settings: values})), /설정|범위/);
}
rejects(() => schema.importProfile("{"), /JSON/);
for (const value of [null, [], {version: 1, settings: {}}, {...backup, version: 999}, {...backup, settings: []},
    {...backup, version: "1"}, {...backup, extra: "unknown"}]) {
    rejects(() => schema.importProfile(JSON.stringify(value)), /버전 1/);
}
for (const values of [{}, {memo: "do not import"}, {islandWidth: 900}, {islandEnabled: "false"},
    {widgetOrder: ["clock"]}, {widgetEnabled: ["clock", "clock"]}, {nightStartHour: 1.5}, {flavour: null}]) {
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

const customLook = schema.normalize({...current, ...schema.normalizePatch({material: "jelly", decoration: "hearts", surfaceRoundness: 36,
    glossStrength: 84, textureStrength: 62, decorationStrength: 31, shadowStrength: 72,
    customColorsEnabled: true, customAccent: "#ac4772", customTint: "#f2b8ce", effectLayers: ["prism", "sugar"],
    effectStrength: 72, surfaceMaterials: {panel: "glass", dock: "honey", widget: "knit", control: "pearl"}})});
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
equal(Object.hasOwn(presets.customProfiles[1].settings, "customProfiles"), false);
equal(schema.normalize({customProfiles: Array.from({length: 20}, (_, i) => ({name: String(i), settings: {}}))}).customProfiles.length, 8);
for (const id of ["soft", "focus", "evening", "minimal", "planner", "listening"]) {
    const preset = schema.preset(id);
    assert(preset && Object.keys(preset).length >= 8); assertions++;
    equal(schema.importProfile(JSON.stringify({...backup, settings: preset})), plain(preset));
}
// Presets change the look only; accessibility and behaviour stay the user's (P5).
for (const id of ["soft", "focus", "evening", "minimal", "planner", "listening"])
    for (const key of schema.behaviourKeys) equal(Object.hasOwn(schema.preset(id), key), false);
equal(Object.keys(schema.lookOnly({reducedMotion: true, dockAutoHide: false, flavour: "Mint", weatherUnits: "fahrenheit"})), ["flavour"]);

// Deciding whether a settings file may ever be written over (P2/C1).
const inspect = (text, state) => schema.inspectStoreText(text, state).problem;
equal(inspect("", "missing"), "");
equal(inspect("", ""), "");
equal(inspect("", "loaded"), "empty");
equal(inspect(" \n", "loaded"), "empty");
equal(inspect("{}", "error"), "unreadable");
equal(inspect('{"memo": "x",}', "loaded"), "invalid");
equal(inspect('{"memo": "x"', "loaded"), "invalid");
for (const text of ["[]", "null", "1", '"x"', "true"]) equal(inspect(text, "loaded"), "invalid");
equal(inspect('{"schemaVersion": 6}', "loaded"), "newer");
equal(inspect('{"schemaVersion": "5"}', "loaded"), "version");
equal(inspect('{"schemaVersion": -1}', "loaded"), "version");
equal(inspect('{"schemaVersion": 5, "memo": "x"}', "loaded"), "");
equal(schema.inspectStoreText('{"memo": "x"}', "loaded").data, {memo: "x"});

// A running countdown is private, bounded, and absent by default (P3/P4/C5).
equal(defaults.timerSession, null);
equal(Object.hasOwn(schema.profile(defaults), "timerSession"), false);
equal(schema.normalize({timerSession: {endsAt: 1e12, total: 600, focus: true, quietOwned: true, quietBefore: true}}).timerSession,
      {endsAt: 1e12, total: 600, paused: false, pausedMilliseconds: 0, focus: true, rest: false, quietOwned: true, quietBefore: false});
equal(schema.normalize({timerSession: {total: 600, paused: true, pausedMilliseconds: 1000, quietOwned: true}}).timerSession,
      {endsAt: 0, total: 600, paused: true, pausedMilliseconds: 1000, focus: false, rest: false, quietOwned: false, quietBefore: false});
// A break is remembered as a break; a focus is never also a break.
equal(schema.normalize({timerSession: {endsAt: 1e12, total: 300, rest: true}}).timerSession.rest, true);
equal(schema.normalize({timerSession: {endsAt: 1e12, total: 300, focus: true, rest: true}}).timerSession.rest, false);
for (const bad of [[], "x", {total: 0, endsAt: 1}, {total: 99999, endsAt: 1}, {total: 60, endsAt: -1},
                   {total: 60, paused: true, pausedMilliseconds: 61000}, {total: 1.5, endsAt: 5}])
    equal(schema.normalize({timerSession: bad}).timerSession, null);
// Standalone wallpaper (Wave 4A): legacy files without the keys load as the
// theme wallpaper; the mode is part of the look, the photo path stays private.
equal(defaults.wallpaperMode, "theme");
equal([defaults.wallpaperScene, defaults.wallpaperMascot, defaults.wallpaperDrift], ["hills", "right", true]);
for (const bad of ["", 8, null, false, ["ribbon"], "unknown"]) {
    const normalized = schema.normalize({wallpaperScene: bad, wallpaperMascot: bad});
    equal([normalized.wallpaperScene, normalized.wallpaperMascot], ["hills", "right"]);
}
for (const scene of ["hills", "ribbon", "solid"]) {
    for (const side of ["left", "right", "hidden"]) {
        const art = {wallpaperScene: scene, wallpaperMascot: side, wallpaperDrift: false};
        const options = schema.normalize({...art, wallpaperMediaPath: "/tmp/private.png"});
        const look = schema.importProfile(schema.exportProfile(options, true, "appearance"));
        for (const key of Object.keys(art)) equal(look[key], art[key]);
        equal(Object.hasOwn(look, "wallpaperMediaPath"), false);
    }
}
equal(defaults.wallpaperMediaPath, "");
equal(schema.normalize({schemaVersion: 5, flavour: "Mint"}).wallpaperMode, "theme");
for (const mode of ["theme", "weather", "media"]) equal(schema.normalize({wallpaperMode: mode}).wallpaperMode, mode);
for (const mode of ["artwork", "animation", "", null, 3, ["media"]]) equal(schema.normalize({wallpaperMode: mode}).wallpaperMode, "theme");
equal(schema.normalize({wallpaperMediaPath: "/home/me/사진/봄 #1.png"}).wallpaperMediaPath, "/home/me/사진/봄 #1.png");
equal(schema.normalize({wallpaperMediaPath: "file:///home/me/a%20b.gif"}).wallpaperMediaPath, "/home/me/a b.gif");
equal(schema.normalize({wallpaperMediaPath: "  /tmp/x.jpg\n"}).wallpaperMediaPath, "/tmp/x.jpg");
for (const bad of ["relative/x.png", "//server/x.png", "https://example.com/x.png", "file://host/x.png", "file:///x.png?y",
                   "/tmp/a\u0000b.png", "/tmp/a\\b.png", "/" + "a".repeat(5000), 42, null, ["/x.png"]])
    equal(schema.normalize({wallpaperMediaPath: bad}).wallpaperMediaPath, "");
const wallpaperSettings = schema.normalize({wallpaperMode: "media", wallpaperMediaPath: "/home/me/private.png"});
equal(schema.normalize(wallpaperSettings).wallpaperMediaPath, "/home/me/private.png");
equal(schema.profileKeys.includes("wallpaperMode"), true);
equal(schema.profileKeys.includes("wallpaperMediaPath"), false);
equal(JSON.parse(schema.exportProfile(wallpaperSettings)).settings.wallpaperMode, "media");
equal(Object.hasOwn(JSON.parse(schema.exportProfile(wallpaperSettings)).settings, "wallpaperMediaPath"), false);
equal(schema.importProfile(JSON.stringify({...backup, settings: {wallpaperMode: "weather"}})), {wallpaperMode: "weather"});
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {wallpaperMode: "video"}})), /설정|범위/);
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {wallpaperMediaPath: "/tmp/x.png"}})), /지원하지 않는 설정/);
// Night light: files from before the feature load with it off; values are
// clamped, unknown schedules fall back, and none of it leaves in a profile.
equal([defaults.nightLightEnabled, defaults.nightLightSchedule, defaults.nightLightTemperature,
       defaults.nightLightStartMinute, defaults.nightLightEndMinute], [false, "off", 4000, 1260, 420]);
equal(schema.normalize({schemaVersion: 5, flavour: "Mint"}).nightLightEnabled, false);
for (const value of ["off", "custom", "sun"]) equal(schema.normalize({nightLightSchedule: value}).nightLightSchedule, value);
for (const value of ["auto", "", null, 1, ["sun"]]) equal(schema.normalize({nightLightSchedule: value}).nightLightSchedule, "off");
equal(schema.normalize({nightLightEnabled: "true"}).nightLightEnabled, false);
equal(schema.normalize({nightLightTemperature: 1000}).nightLightTemperature, 2500);
equal(schema.normalize({nightLightTemperature: 12000}).nightLightTemperature, 6500);
equal(schema.normalize({nightLightTemperature: 3333.6}).nightLightTemperature, 3334);
equal(schema.normalize({nightLightTemperature: "3000"}).nightLightTemperature, 4000);
equal(schema.normalize({nightLightStartMinute: -5, nightLightEndMinute: 99999}).nightLightStartMinute, 0);
equal(schema.normalize({nightLightEndMinute: 99999}).nightLightEndMinute, 1439);
equal(schema.normalize({nightLightStartMinute: NaN}).nightLightStartMinute, 1260);
const nightSettings = schema.normalize({nightLightEnabled: true, nightLightSchedule: "sun", nightLightTemperature: 3000});
equal(schema.normalize(nightSettings).nightLightSchedule, "sun");
for (const key of ["nightLightEnabled", "nightLightSchedule", "nightLightTemperature", "nightLightStartMinute", "nightLightEndMinute"]) {
    equal(schema.profileKeys.includes(key), false);
    equal(Object.hasOwn(JSON.parse(schema.exportProfile(nightSettings)).settings, key), false);
}
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {nightLightEnabled: true}})), /지원하지 않는 설정/);
// Standalone lock provider: swaylock by default; the Marshmallow lock is an
// explicit, device-local opt-in that no profile, preset or import can switch on.
equal(defaults.lockProvider, "swaylock");
equal(schema.normalize({schemaVersion: 5}).lockProvider, "swaylock");
equal(schema.normalize({lockProvider: "native"}).lockProvider, "native");
for (const bad of ["auto", "Native", "", null, true, ["native"]]) equal(schema.normalize({lockProvider: bad}).lockProvider, "swaylock");
equal(schema.profileKeys.includes("lockProvider"), false);
equal(Object.hasOwn(JSON.parse(schema.exportProfile(schema.normalize({lockProvider: "native"}))).settings, "lockProvider"), false);
rejects(() => schema.importProfile(JSON.stringify({...backup, settings: {lockProvider: "native"}})), /지원하지 않는 설정/);
for (const id of ["soft", "focus", "evening", "minimal"]) equal(Object.hasOwn(schema.preset(id) || {}, "lockProvider"), false);
equal(schema.preset("__proto__"), null);
equal(schema.preset("unknown"), null);
// Config's snapshot copy shares exactly the task array. Every other
// mutable option remains private, including special JSON property names.
{
    const rows = [{id:"task-a",text:"작업",done:false}];
    const source = JSON.parse('{"__proto__":{"owned":true},"motionOverrides":{"x":2},"list":[{"a":3}]}');
    source.tasks = rows;
    const copy = schema.copyOptions(source);
    equal(copy, plain(source));
    assert.equal(copy.tasks, rows);
    assert.notEqual(copy.motionOverrides, source.motionOverrides);
    assert.notEqual(copy.list, source.list);
    assert.notEqual(copy.list[0], source.list[0]);
    equal(Object.hasOwn(copy,"__proto__"),true);
    equal(Object.getPrototypeOf(copy) === Object.getPrototypeOf(schema.clone(source)),true);
    copy.motionOverrides.x=8;
    copy.list[0].a=9;
    equal(source.motionOverrides.x,2);
    equal(source.list[0].a,3);
    const next=schema.copyOptions(copy);
    next.tasks=[{id:"task-b",text:"next",done:true}];
    equal(copy.tasks[0].id,"task-a");
    equal(schema.copyOptions({tasks:null}),{tasks:null});
}
// Per-app notification popup choices survive a restart as normalized,
// bounded display-name keys. Older files without the key load with none.
{
    equal(defaults.notificationMutedApps, []);
    equal(schema.normalize({flavour:"Mint"}).notificationMutedApps, []);
    equal(schema.normalize({notificationMutedApps:[" 메일   앱 ","메일 앱","메신저"]}).notificationMutedApps, ["메일 앱","메신저"]);
    for (const invalid of [null, true, "메일", {0:"메일"}, 32])
        equal(schema.normalize({notificationMutedApps:invalid}).notificationMutedApps, []);
    equal(schema.normalize({notificationMutedApps:[1,null,"",{},["메일"],"bad\u0000name","탭\t이름","a".repeat(129),"  ","좋은 앱"]})
        .notificationMutedApps, ["좋은 앱"]);
    const many = Array.from({length:40}, (_, i) => "앱 " + i);
    const kept = schema.normalize({notificationMutedApps:["앱 0"].concat(many)}).notificationMutedApps;
    equal(kept.length, 32);
    equal(kept[0], "앱 0");
    equal(kept[31], "앱 31");
    equal(schema.normalize({notificationMutedApps:["__proto__","constructor"]}).notificationMutedApps, ["__proto__","constructor"]);
    const saved = schema.normalize({notificationMutedApps:["메일"]});
    equal(schema.normalize(JSON.parse(JSON.stringify(saved))).notificationMutedApps, ["메일"]);
    equal(schema.profileKeys.includes("notificationMutedApps"), false);
    equal(Object.hasOwn(JSON.parse(schema.exportProfile(saved)).settings, "notificationMutedApps"), false);
    for (const id of ["soft", "focus", "evening", "minimal"])
        equal(Object.hasOwn(schema.preset(id) || {}, "notificationMutedApps"), false);
}
// Notification retention and lock-screen privacy: older files keep the
// session-only history and hide notification text while locked.
{
    equal(defaults.notificationRetentionMinutes, 0);
    equal(defaults.notificationLockPrivacy, true);
    for (const minutes of [0, 60, 1440, 10080])
        equal(schema.normalize({notificationRetentionMinutes:minutes}).notificationRetentionMinutes, minutes);
    for (const invalid of [-1, 30, 43200, "60", null, true, 60.5, Infinity])
        equal(schema.normalize({notificationRetentionMinutes:invalid}).notificationRetentionMinutes, 0);
    equal(schema.normalize({notificationLockPrivacy:false}).notificationLockPrivacy, false);
    for (const invalid of [0, "false", null, {}])
        equal(schema.normalize({notificationLockPrivacy:invalid}).notificationLockPrivacy, true);
    const saved = schema.normalize({notificationRetentionMinutes:1440, notificationLockPrivacy:false});
    for (const key of ["notificationRetentionMinutes", "notificationLockPrivacy"]) {
        equal(schema.profileKeys.includes(key), false);
        equal(Object.hasOwn(JSON.parse(schema.exportProfile(saved)).settings, key), false);
        for (const id of ["soft", "focus", "evening", "minimal"])
            equal(Object.hasOwn(schema.preset(id) || {}, key), false);
    }
}
console.log(`PASS settings schema: ${assertions} migration, validation, privacy, schedule, and preset assertions`);
