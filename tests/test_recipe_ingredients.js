// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");
const catalog = load("ThemeCatalog.js");
const schema = load("SettingsSchema.js");
const plain = v => JSON.parse(JSON.stringify(v));
const options = schema.normalize({
    appearanceMode: "dark", highContrast: true, reduceTransparency: true,
    motionDessert: "mochi", reducedMotion: true, memo: "private",
    colorMode: "custom", customAccent: "#426B80", customTint: "#D7D4EA",
    pressColorMode: "custom", customPressColor: "#123456",
    surfaceMaterials: {panel: "glass", dock: "paper", widget: "knit", control: "honey"},
    widgetEnabled: ["clock", "memo"], graphicsQuality: "simple"
});
test("scope keys are disjoint and cover all appearance except explicit role overrides", () => {
    const keys = catalog.recipeScopes.filter(s => s.id !== "all")
        .flatMap(s => Object.keys(catalog.recipePatch(catalog.recipes[0].id, s.id)));
    assert.equal(new Set(keys).size, keys.length);
    assert.deepEqual(keys.slice().sort(), plain(catalog.appearanceKeys).filter(k => k !== "surfaceMaterials").sort());
    for (const invalid of ["unknown", "__proto__", "constructor", null, []]) {
        assert.equal(catalog.recipePatch(catalog.recipes[0].id, invalid), null);
    }
    assert.equal(catalog.recipePatch("missing", "color"), null);
});
test("all 24 recipes across six scopes preserve every unselected normalized setting", () => {
    const snapshot = plain(options);
    for (const entry of catalog.recipes) {
        assert.deepEqual(plain(catalog.recipePatch(entry.id)), plain(catalog.recipe(entry.id)));
        for (const scope of catalog.recipeScopes) {
            const patch = catalog.recipePatch(entry.id, scope.id);
            const merged = schema.normalize({...options, ...patch});
            for (const key of Object.keys(snapshot)) {
                assert.deepEqual(plain(merged[key]), Object.hasOwn(patch, key) ? plain(patch[key]) : snapshot[key],
                    entry.id + "/" + scope.id + "/" + key);
            }
            assert.equal(catalog.scopeMatches(merged, entry.id, scope.id), true);
            assert.deepEqual(plain(catalog.previewContext(merged)), plain({...catalog.previewContext(options), ...patch}));
        }
    }
    assert.deepEqual(plain(options), snapshot);
});
test("ingredient edits commute, clone nested arrays, and survive profile export", () => {
    for (const a of catalog.recipes) for (const b of catalog.recipes) {
        const color = catalog.recipePatch(a.id, "color");
        const material = catalog.recipePatch(b.id, "material");
        const first = schema.normalize({...options, ...color, ...material});
        const second = schema.normalize({...options, ...material, ...color});
        assert.deepEqual(plain(first), plain(second));
        assert.deepEqual(plain(first.surfaceMaterials), plain(options.surfaceMaterials));
    }
    const finish = catalog.recipePatch("aurora-glass", "finish");
    const saved = schema.normalize({...options, ...finish});
    finish.effectLayers.push("invalid");
    assert.ok(!catalog.recipePatch("aurora-glass", "finish").effectLayers.includes("invalid"));
    const exported = JSON.parse(schema.exportProfile(saved));
    assert.deepEqual(plain(schema.importProfile(JSON.stringify(exported))), exported.settings);
    assert.ok(!Object.hasOwn(catalog.previewContext(saved), "memo"));
});
