#!/usr/bin/env node
// Exercise recipe composition and the exact colour resolver used by Config.qml.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const root = path.join(__dirname, "..");
const load = require("./qml_js_loader");
const catalog = load("ThemeCatalog.js"), schema = load("SettingsSchema.js");
// Native acrylic must stay inside the contrast envelope used by legacy themes.
for (const [material, alpha] of [["glass", 0.82], ["translucent", 0.84]]) {
    assert.ok(Math.abs(catalog.backdropOpacity({opacityPercent: 90}, material) - alpha) < 1e-9);
    for (const opacityPercent of [82, 84, 90, 94, 96]) {
      for (const colors of [{}, {colorMode: "accent", customAccent: "#FFFFFF"},
            {colorMode: "custom", customAccent: "#FFFF00", customTint: "#000000"},
            {colorMode: "custom", customAccent: "#FFFFFF", customTint: "#FFFFFF"}]) {
        const options = {material, opacityPercent, ...colors};
        const effective = catalog.backdropOpacity(options, material);
        assert.ok(effective >= 0.82 && effective <= 0.84);
        for (const [file, dark] of [["palettes.json", false], ["dark-palettes.json", true]]) {
            const palettes = JSON.parse(fs.readFileSync(path.join(root, "source", file), "utf8"));
            for (const p of Object.values(palettes)) {
                const base = {paper: p.view, wallpaper: p.window, card: p.card, tint: p.tint,
                    berry: p.accent, ink: p.ink, secondary: p.muted};
                const palette = catalog.resolvePalette(base, options, dark);
                const body = catalog.surfaceTone(palette, material);
                for (const desktop of ["#000000", "#FFFFFF"])
                    for (const ink of [palette.ink, palette.secondary, palette.berry])
                        assert.ok(catalog.contrast(ink, catalog.mix(desktop, body, effective)) >= 4.5);
            }
        }
      }
    }
}
const plain = value => JSON.parse(JSON.stringify(value));
let assertions = 0;
function equal(actual, expected, message) { assert.deepEqual(plain(actual), expected, message); assertions++; }
function check(value, message) { assert.ok(value, message); assertions++; }

equal(catalog.materials.length, 14);
equal(catalog.decorations.length, 10);
equal(catalog.effects.length, 6);
equal(catalog.categories.length, 5);
equal(catalog.recipes.length, 28, "twenty-eight complete recipes");
const spacing = load("design.js").spacing;
equal(catalog.controlStroke(spacing, false), 1);
equal(catalog.controlStroke(spacing, true), 2);
equal(catalog.controlStroke([6], false), 1.5);
equal(catalog.controlStroke([6], true), 3);
const customScale = [5, 9, 15];
equal(catalog.controlRadius({spacing: customScale}), load("design.js").radius - customScale[0]);
equal(catalog.controlRadius({spacing: customScale, radius: 8}), customScale[1]);
equal(catalog.controlRadius({spacing: customScale, surfaceRoundness: 40}), customScale[2]);
equal(catalog.controlRadius({spacing: customScale, surfaceRadii: {control: 29}}), 29);
for (const bad of [null, [], [0, 8, 12], [5, 12, 9], [4, "9", 15], [5, 9, NaN]])
    equal(catalog.controlRadius({spacing: bad, radius: 14}), 10);
equal(catalog.controlRadius({radius: 16}), 12);
equal(catalog.controlRadius({surfaceRoundness: 8}), 8);
equal(catalog.controlRadius({surfaceRoundness: 14}), 10);
equal(catalog.controlRadius({surfaceRoundness: 40}), 12);
equal(catalog.controlRadius({surfaceRoundness: 14, surfaceRadii: {control: 26}}), 26);
equal(catalog.controlFaceRadius({radius: 14}, 100, 48), 10);
equal(catalog.controlFaceRadius({radius: 14}, 100, 60, 6), 16);
equal(catalog.controlFaceRadius({surfaceRadii: {control: 40}}, 48, 80), 24);
equal(catalog.controlFaceRadius({surfaceRadii: {control: 40}}, 80, 56, 4), 28);
equal(catalog.controlFaceRadius({radius: 8}, -1, 60), 0);
const search = (query, entries = catalog.recipes) => catalog.searchRecipes(entries, query);
check(search("  ") === catalog.recipes, "blank search keeps the original model");
equal(search("푸딩").map(entry => entry.id), ["custard-pudding", "strawberry-pudding", "matcha-mousse"]);
equal(search("하트 푸딩").map(entry => entry.id), ["strawberry-pudding"]);
equal(search("푸딩 하트").map(entry => entry.id), ["strawberry-pudding"]);
equal(search("ＣＵＳＴＡＲＤ").map(entry => entry.id), ["custard-pudding"]);
equal(search("스티커 프리즘").map(entry => entry.id), ["cherry-sticker"]);
equal(search("보랏빛 반짝별").map(entry => entry.id), ["aurora-glass"]);
equal(search("유리", catalog.recipes.filter(entry => entry.category === "cozy")), []);
equal(search("푸딩", catalog.recipes.filter(entry => entry.id === "strawberry-pudding")).map(entry => entry.id), ["strawberry-pudding"]);
equal(search(".*"), []);
equal(search("없는테마"), []);
for (const [key, entries] of [["material", catalog.materials], ["decoration", catalog.decorations]]) {
    equal(new Set(entries.map(entry => entry.id)).size, entries.length, "catalog IDs are unique");
    for (const entry of entries) {
        check(entry.name && entry.note, "every option has a name and description");
        equal(schema.normalize({[key]: entry.id})[key], entry.id, "every visible option survives persistence");
    }
}
equal(plain(catalog.materials.map(entry => entry.id)), plain(schema.materialIds));
equal(plain(catalog.decorations.map(entry => entry.id)), plain(schema.decorationIds));
equal(plain(catalog.effects.map(entry => entry.id)), plain(schema.effectIds));
for (const effect of catalog.effects) {
    check(effect.name && effect.note, "effects explain their visual layer");
    equal(schema.normalize({effectLayers: [effect.id]}).effectLayers, [effect.id]);
}
equal(new Set(catalog.categories.map(entry => entry.id)).size, 5);
equal(catalog.recipe("__proto__"), null);
equal(catalog.recipe("missing"), null);
equal(catalog.matchRecipe(null), "");

const personalized = schema.normalize({appearanceMode: "dark", nightStartHour: 22, nightEndHour: 6,
    reducedMotion: true, animationsEnabled: false, fontChoice: "system", motionStrength: 0, speed: 0.5,
    widgetEnabled: ["memo", "media"], widgetOrder: ["media", "memo", "timer", "clock"],
    islandEnabled: false, islandWidth: 420, focusMinutes: 50, shellNotifications: true,
    memo: "개인 메모", pinnedApps: ["private.app"], recentApps: ["recent.app"], pressResponse: "tilt",
    favoriteThemes: ["moon-pearl", "honey-toast"], effectLayers: ["sugar", "foil"],
    surfaceMaterials: {panel: "glass", dock: "sticker", widget: "knit", control: "honey"}});
const privateKeys = ["memo", "pinnedApps", "recentApps", "shellNotifications", "doNotDisturb", "tipsSeen", "startHintShown", "favoriteThemes"];
const nativeFlavours = ["Strawberry", "Cream", "Lavender", "Mint"];
const uniqueIds = new Set();
for (const entry of catalog.recipes) {
    check(!uniqueIds.has(entry.id), "unique recipe: " + entry.id);
    uniqueIds.add(entry.id);
    check(entry.name && entry.note, "recipe description");
    check(catalog.categories.some(category => category.id === entry.category), "known recipe category");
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
    equal(catalog.matchRecipe({...normalized, surfaceMaterials: {control: "inherit", widget: "inherit", dock: "inherit", panel: "inherit"}}), entry.id,
        "object insertion order does not change a matching recipe");
    equal(catalog.matchRecipe({...normalized, surfaceMaterials: {...plain(normalized.surfaceMaterials), panel: "honey"}}), "");
    equal(settings.surfaceMaterials, {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"}, "a whole recipe clears role overrides");
    const originalLayers = plain(settings.effectLayers);
    settings.glossStrength = -999;
    settings.effectLayers.push("foil");
    settings.surfaceMaterials.panel = "sticker";
    check(catalog.recipe(entry.id).glossStrength >= 0, "callers cannot mutate a saved recipe");
    equal(catalog.recipe(entry.id).effectLayers, originalLayers, "nested effect arrays belong to the caller");
    equal(catalog.recipe(entry.id).surfaceMaterials.panel, "inherit", "nested role overrides belong to the caller");
}
for (const entry of catalog.recipes.slice(0, 12)) {
    equal(entry.settings.effectLayers, [], "the original twelve recipes acquire no new effect");
    equal(entry.settings.effectStrength, 55);
}
for (const key of ["pressResponse", "favoriteThemes", "reducedMotion", "animationsEnabled"]) {
    check(!catalog.appearanceKeys.includes(key), "appearance does not override " + key);
}
equal(catalog.effectiveMaterial(null, "panel"), "milk");
equal(catalog.effectiveMaterial({material: "jelly"}, "panel"), "jelly");
equal(catalog.effectiveMaterial(personalized, "panel"), "glass");
equal(catalog.effectiveMaterial(personalized, "dock"), "sticker");
equal(catalog.effectiveMaterial(personalized), personalized.material);
equal(catalog.effectiveMaterial(personalized, "unknown"), personalized.material);
equal(catalog.effectiveMaterial({material: "pearl", surfaceMaterials: {panel: "inherit"}}, "panel"), "pearl");
equal(catalog.effectiveMaterial({material: "pearl", surfaceMaterials: {panel: "unknown"}}, "panel"), "pearl");
equal(catalog.effectiveMaterial({material: "unknown", surfaceMaterials: {panel: "unknown"}}, "panel"), "milk");
// All material suggestions name valid modifiers; never mutate options or
// make appearance recipes implicitly change the motion selection.
const motion = load("motion.js");
for (const material of catalog.materials) {
    const options = schema.normalize({material: material.id, motionDessert: "mochi", reducedMotion:true});
    const before = JSON.stringify(options);
    const pair = catalog.motionPair(options);
    equal(pair.material, material.id);
    check(motion.desserts.some(item => item.id === pair.dessert), "valid dessert " + material.id);
    check(!!pair.note, "explained suggestion");
    equal(JSON.stringify(options), before);
    for (const entry of catalog.materials) {
        const override = catalog.motionPair({...options, surfaceMaterials: {control: entry.id, panel: "paper"}});
        equal(override.material, entry.id);
        equal(override.dessert, catalog.motionPair({material: entry.id}).dessert);
    }
}
equal(catalog.motionPair({material:"honey"}).dessert, "caramel");
equal(catalog.motionPair({material:"jelly"}).dessert, "jelly");
equal(catalog.motionPair({material:"invalid",surfaceMaterials:{control:"__proto__"}}).dessert,"marshmallow");
equal(catalog.isTranslucent("glass"), true);
equal(catalog.isTranslucent("translucent"), true);
equal(catalog.isTranslucent("pearl"), false);

// Surprises are reproducible, stay in the same validated appearance format,
// and can be merged into settings without changing personal preferences.
const originalPersonalized = JSON.stringify(personalized);
const surpriseSignatures = new Set(), surpriseMaterials = new Set(), surpriseLayers = new Set();
for (const seed of [0, 1, -123, 4294967295, "a shared seed"]) {
    equal(catalog.surprise(personalized, seed, false), plain(catalog.surprise(personalized, seed, false)), "same seed gives same result");
}
for (let seed = 0; seed < 128; ++seed) {
    const mixed = catalog.surprise(personalized, seed, false);
    equal(Object.keys(mixed).sort(), plain(catalog.appearanceKeys).sort(), "shuffle changes appearance only");
    equal(schema.importProfile(JSON.stringify({format: "marshmallow-customization", version: 1, settings: mixed})), plain(mixed));
    equal(mixed.surfaceMaterials, {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"});
    const merged = schema.normalize({...personalized, ...mixed});
    for (const key of Object.keys(personalized)) {
        if (!catalog.appearanceKeys.includes(key)) equal(merged[key], plain(personalized[key]), "shuffle preserves " + key);
    }
    const kept = catalog.surprise(personalized, seed, true);
    for (const key of ["flavour", "customColorsEnabled", "customAccent", "customTint"]) equal(kept[key], personalized[key], "keep colours preserves " + key);
    surpriseSignatures.add(JSON.stringify(mixed));
    surpriseMaterials.add(mixed.material);
    mixed.effectLayers.forEach(layer => surpriseLayers.add(layer));
}
check(surpriseSignatures.size > 100, "different seeds produce varied combinations");
check(surpriseMaterials.size >= 10, "surprises cover the different material families");
equal(surpriseLayers.size, 6, "surprises can include every effect");
equal(JSON.stringify(personalized), originalPersonalized, "shuffle does not mutate the user's settings");
const copiedAppearance = catalog.appearance(personalized);
copiedAppearance.effectLayers.push("aurora");
copiedAppearance.surfaceMaterials.panel = "milk";
equal(JSON.stringify(personalized), originalPersonalized, "undo snapshots own their nested values");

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
const daySource = JSON.parse(fs.readFileSync(path.join(root, "source/palettes.json"), "utf8"));
const dayWallpapers = {Strawberry: "#F5C6CD", Cream: "#F6D69E", Lavender: "#D5CBEA", Mint: "#C7E1CE"};
function nativePalette(flavour, dark) {
    const source = (dark ? nightSource : daySource)[flavour];
    return {name: source.ko || flavour, wallpaper: dark ? source.window : dayWallpapers[flavour], paper: source.view,
        card: source.card, tint: source.tint, berry: source.accent, ink: source.ink, secondary: source.muted};
}
const n = nightSource.Strawberry;
const night = {name: "딸기우유", wallpaper: n.window, paper: n.view, card: n.card, tint: n.tint,
    berry: n.accent, ink: n.ink, secondary: n.muted};
for (const dark of [false, true]) {
    const base = dark ? night : day;
    const native = catalog.resolvePalette(base, {customColorsEnabled: false, customAccent: "#000000"}, dark);
    // The hue seeds stay intact; actual semantic ink must be readable.
    for (const key of ["name","paper","card","tint","wallpaper"]) equal(native[key], base[key]);
    for (const bg of catalog.textBackgrounds(native,{}))
        for (const fg of ["ink","secondary","berry"]) check(catalog.contrast(native[fg],bg) >= 4.5);
    for (const highContrast of [false, true]) {
        for (const colorMode of ["palette", "accent", "custom"]) {
            for (const customPressColor of ["#000000", "#FFFFFF", "#FA2078", "#106AFF"]) {
                const options = {highContrast, colorMode, material: "glass", opacityPercent: 82,
                    customAccent: "#00FFBB", customTint: "#FFFFFF", pressColorMode: "custom", customPressColor};
                const p = catalog.resolvePalette(base, options, dark);
                const minimum = highContrast ? 7 : 4.5;
                check(catalog.contrast(p.ink, p.pressed) >= minimum);
                check(catalog.contrast(p.paper, p.pressedStrong) >= minimum);
                check(catalog.contrast(p.pressRippleColor, p.pressed) >= minimum);
                check(p.pressedStrong !== p.berry);
                if (highContrast) {
                    for (const bg of [...catalog.textBackgrounds(p, options), p.pressed]) {
                        for (const fg of [p.ink, p.secondary, p.berry]) check(catalog.contrast(fg, bg) >= 7, JSON.stringify({dark, colorMode, bg, fg, p}));
                    }
                }
            }
        }
    }
    const before = JSON.stringify(base);
    const overrideSets = [null, {panel: "glass", dock: "honey", widget: "knit", control: "sticker"},
        {panel: "pearl", dock: "translucent", widget: "sorbet", control: "jelly"}];
    for (const entry of catalog.recipes) {
        for (const overrides of overrideSets) {
            const options = {...entry.settings, opacityPercent: 82,
                surfaceMaterials: overrides || plain(entry.settings.surfaceMaterials)};
            const resolved = catalog.resolvePalette(nativePalette(entry.settings.flavour, dark), options, dark);
            const backgrounds = catalog.textBackgrounds(resolved, options);
            for (const role of catalog.surfaceRoles) {
                const material = catalog.effectiveMaterial(options, role), body = catalog.surfaceTone(resolved, material);
                check(backgrounds.includes(body), "contrast checks include the " + role + " body");
                if (catalog.isTranslucent(material)) {
                    check(backgrounds.includes(catalog.mix("#FFFFFF", body, 0.82)), "contrast checks include glass over a white desktop");
                    check(backgrounds.includes(catalog.mix("#000000", body, 0.82)), "contrast checks include glass over a black desktop");
                }
            }
            for (const background of backgrounds) {
                for (const foreground of ["ink", "secondary", "berry"]) {
                    check(catalog.contrast(resolved[foreground], background) >= 4.5,
                        `${entry.id} ${dark ? "night" : "day"} ${foreground} on ${background}`);
                }
            }
        }
    }
    // Extremes cover invisible matching colours, saturated choices, and the
    // lowest supported glass opacity on both black and white desktops.
    for (const accent of ["#000000", "#FFFFFF", "#FF0000", "#00FF00", "#0000FF", "#808080"]) {
        for (const tint of ["#000000", "#FFFFFF", "#FF00FF", "#00FFFF", "#FFFF00", "#0000FF"]) {
            const options = {customColorsEnabled: true, customAccent: accent, customTint: tint, material: "honey", opacityPercent: 82,
                surfaceMaterials: {panel: "glass", dock: "pearl", widget: "sorbet", control: "sticker"}};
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
    // Accent-only keeps the native backgrounds, derives a matching tint, and
    // remains readable with every actual material body and glass extreme.
    for (const flavour of nativeFlavours) {
        const native = nativePalette(flavour, dark);
        for (const accent of ["#000000", "#FFFFFF", "#FFFF00", "#00FFFF", "#FF0000", "#0000FF", "#00FF00", "#777777", "#934358"]) {
            const options = {colorMode: "accent", accentMode: "custom", customColorsEnabled: false, customAccent: accent, customTint: "#123456",
                material: "honey", opacityPercent: 82, surfaceMaterials: {panel: "glass", dock: "pearl", widget: "sorbet", control: "jelly"}};
            const resolved = catalog.resolvePalette(native, options, dark);
            equal(catalog.resolvePalette(native, {...options, colorMode: undefined}, dark), plain(resolved),
                "legacy accent flags and the canonical mode produce the same readable palette");
            for (const key of ["paper", "card", "wallpaper"]) equal(resolved[key], native[key], "accent-only preserves native " + key);
            equal(resolved.tint, catalog.mix(native.paper, accent, catalog.luminance(native.paper) < 0.35 ? 0.20 : 0.16));
            for (const background of catalog.textBackgrounds(resolved, options)) {
                for (const foreground of ["ink", "secondary", "berry"]) {
                    check(catalog.contrast(resolved[foreground], background) >= 4.5,
                        `accent-only ${flavour} ${dark ? "night" : "day"}: ${accent}, ${foreground} on ${background}`);
                }
            }
            const full = {...options, colorMode: "custom", customColorsEnabled: true};
            equal(catalog.resolvePalette(native, full, dark), plain(catalog.resolvePalette(native, {...full, accentMode: "palette"}, dark)),
                "full custom colour mode takes priority over accent-only selection");
        }
    }
}
console.log(`PASS theme catalog: ${catalog.recipes.length} recipes; ${assertions} composition, round-trip, privacy and colour assertions`);
