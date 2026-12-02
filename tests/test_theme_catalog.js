#!/usr/bin/env node
// Exercise recipe composition and the exact colour resolver used by Config.qml.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.join(__dirname, "..");
function load(name) {
    const context = {};
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(path.join(root, "companion-shell", name), "utf8")
        .replace(/^\.pragma library\s*/m, ""), context);
    return context;
}
const catalog = load("ThemeCatalog.js"), schema = load("SettingsSchema.js");
const plain = value => JSON.parse(JSON.stringify(value));
let assertions = 0;
function equal(actual, expected, message) { assert.deepEqual(plain(actual), expected, message); assertions++; }
function check(value, message) { assert.ok(value, message); assertions++; }

equal(catalog.materials.length, 9);
equal(catalog.decorations.length, 5);
check(catalog.recipes.length >= 12, "at least twelve complete recipes");
for (const [key, entries] of [["material", catalog.materials], ["decoration", catalog.decorations]]) {
    equal(new Set(entries.map(entry => entry.id)).size, entries.length, "catalog IDs are unique");
    for (const entry of entries) {
        check(entry.name && entry.note, "every option has a name and description");
        equal(schema.normalize({[key]: entry.id})[key], entry.id, "every visible option survives persistence");
    }
}
equal(catalog.recipe("__proto__"), null);
equal(catalog.recipe("missing"), null);
equal(catalog.matchRecipe(null), "");

const personalized = schema.normalize({appearanceMode: "dark", nightStartHour: 22, nightEndHour: 6,
    reducedMotion: true, animationsEnabled: false, fontChoice: "system", motionStrength: 0, speed: 0.5,
    widgetEnabled: ["memo", "media"], widgetOrder: ["media", "memo", "timer", "clock"],
    islandEnabled: false, islandWidth: 420, focusMinutes: 50, shellNotifications: true,
    memo: "개인 메모", pinnedApps: ["private.app"], recentApps: ["recent.app"]});
const privateKeys = ["memo", "pinnedApps", "recentApps", "shellNotifications", "doNotDisturb", "tipsSeen"];
const nativeFlavours = ["Strawberry", "Cream", "Lavender", "Mint"];
const uniqueIds = new Set();
for (const entry of catalog.recipes) {
    check(!uniqueIds.has(entry.id), "unique recipe: " + entry.id);
    uniqueIds.add(entry.id);
    check(entry.name && entry.note, "recipe description");
    const settings = catalog.recipe(entry.id);
    equal(Object.keys(settings).sort(), plain(catalog.appearanceKeys).sort(), "complete appearance-only recipe");
    check(nativeFlavours.includes(settings.flavour), "native flavour remains supported");
    const normalized = schema.normalize({...personalized, ...settings});
    for (const key of Object.keys(personalized)) {
        if (!catalog.appearanceKeys.includes(key)) equal(normalized[key], plain(personalized[key]), entry.id + " preserves " + key);
    }
    equal(schema.importProfile(JSON.stringify({format: "marshmallow-customization", version: 1, settings})), plain(settings));
    const backup = JSON.parse(schema.exportProfile(normalized));
    equal(schema.importProfile(JSON.stringify(backup)), backup.settings);
    for (const key of privateKeys) check(!Object.hasOwn(backup.settings, key), "recipe export excludes " + key);
    equal(catalog.matchRecipe(normalized), entry.id);
    equal(catalog.matchRecipe({...normalized, customAccent: normalized.customAccent.toLowerCase()}), entry.id);
    equal(catalog.matchRecipe({...normalized, glossStrength: normalized.glossStrength === 100 ? 99 : normalized.glossStrength + 1}), "");
    equal(catalog.matchRecipe({...normalized, customColorsEnabled: false}), "");
    settings.glossStrength = -999;
    check(catalog.recipe(entry.id).glossStrength >= 0, "callers cannot mutate a saved recipe");
}

equal(catalog.contrast("#000000", "#FFFFFF"), 21);
equal(catalog.contrast("#123456", "#123456"), 1);
check(Math.abs(catalog.contrast("#777777", "#FFFFFF") - 4.478089) < 0.000001,
    "sRGB transfer curve: mid-grey narrowly misses 4.5 on white");
check(Math.abs(catalog.contrast("#FF0000", "#FFFFFF") - 3.998476) < 0.000001,
    "relative luminance uses red's channel weighting");
equal(catalog.mix("#000000", "#FFFFFF", 0.5), "#808080");
equal(catalog.validHex("#Aa12Ff"), true);
equal(catalog.validHex("#123456\n"), false);
const day = {name: "딸기우유", wallpaper: "#F5C6CD", paper: "#FFF8F8", card: "#FFF0F0", tint: "#F5D1D8",
    berry: "#934358", ink: "#493239", secondary: "#7B5D66"};
equal(catalog.surfaceTone(day, "milk"), day.paper, "legacy milk stays unchanged");
equal(catalog.surfaceTone(day, "paper"), day.paper);
equal(catalog.surfaceTone(day, "jelly"), "#FCEDEF", "jelly body carries more of the selected tint");
equal(catalog.surfaceTone(day, "pudding"), "#FEF4F5", "pudding keeps a lighter custard body");
equal(catalog.surfaceTone(day, "glass"), catalog.surfaceTone(day, "wallpaper"), "glass fallback matches its solid body");
equal(catalog.surfaceTone(day, "translucent"), catalog.surfaceTone(day, "wallpaper"));
const nightSource = JSON.parse(fs.readFileSync(path.join(root, "source/dark-palettes.json"), "utf8"));
const n = nightSource.Strawberry;
const night = {name: "딸기우유", wallpaper: n.window, paper: n.view, card: n.card, tint: n.tint,
    berry: n.accent, ink: n.ink, secondary: n.muted};
for (const dark of [false, true]) {
    const base = dark ? night : day;
    equal(catalog.resolvePalette(base, {customColorsEnabled: false, customAccent: "#000000"}, dark), base,
        "disabling custom colours restores the original palette");
    const before = JSON.stringify(base);
    for (const entry of catalog.recipes) {
        const options = {...entry.settings, opacityPercent: 82};
        const resolved = catalog.resolvePalette(base, options, dark);
        for (const background of catalog.textBackgrounds(resolved, options)) {
            for (const foreground of ["ink", "secondary", "berry"]) {
                check(catalog.contrast(resolved[foreground], background) >= 4.5,
                    `${entry.id} ${dark ? "night" : "day"} ${foreground} on ${background}`);
            }
        }
    }
    // Extremes cover invisible matching colours, saturated choices, and the
    // lowest supported glass opacity on both black and white desktops.
    for (const accent of ["#000000", "#FFFFFF", "#FF0000", "#00FF00", "#0000FF", "#808080"]) {
        for (const tint of ["#000000", "#FFFFFF", "#FF00FF", "#00FFFF", "#FFFF00", "#0000FF"]) {
            const options = {customColorsEnabled: true, customAccent: accent, customTint: tint, material: "glass", opacityPercent: 82};
            const resolved = catalog.resolvePalette(base, options, dark);
            for (const background of catalog.textBackgrounds(resolved, options)) {
                for (const foreground of ["ink", "secondary", "berry"]) {
                    check(catalog.contrast(resolved[foreground], background) >= 4.5,
                        `${dark ? "night" : "day"}: ${accent}/${tint}, ${foreground} on ${background}`);
                }
            }
        }
    }
    equal(JSON.stringify(base), before, "resolver does not mutate the original native palette");
}
console.log(`PASS theme catalog: ${catalog.recipes.length} recipes; ${assertions} composition, round-trip, privacy and colour assertions`);
