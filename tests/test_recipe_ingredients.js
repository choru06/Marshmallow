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
    assert.deepEqual(plain(keys).sort(), plain(catalog.appearanceKeys).filter(k => k !== "surfaceMaterials" && k !== "surfaceOptics" && k !== "surfaceRadii").sort());
    for (const invalid of ["unknown", "__proto__", "constructor", null, [], ["color"]]) {
        assert.equal(catalog.recipePatch(catalog.recipes[0].id, invalid), null);
    }
    assert.equal(catalog.recipePatch("missing", "color"), null);
});
test("all recipes across six scopes preserve every unselected normalized setting", () => {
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

test("each material can be borrowed for one role without changing other axes", () => {
    for (const entry of catalog.recipes) for (const role of catalog.surfaceRoles) {
        const patch = catalog.recipePatch(entry.id, "material", options, role);
        assert.deepEqual(Object.keys(patch), ["surfaceMaterials"]);
        assert.deepEqual(plain(patch.surfaceMaterials), {...plain(options.surfaceMaterials), [role]: entry.settings.material});
        const merged = schema.normalize({...options, ...patch});
        assert.deepEqual(plain(merged), {...plain(options), ...plain(patch)});
        assert.equal(catalog.scopeMatches(merged, entry.id, "material", role), true);
        const base = catalog.previewContext(options, "material", role);
        assert.ok(!Object.hasOwn(base.surfaceMaterials, role));
        const preview = {...base, ...catalog.recipePatch(entry.id, "material", base, role)};
        assert.deepEqual(plain(preview), plain(catalog.previewContext(merged)));
    }
    assert.equal(catalog.recipePatch("grape-jelly", "material", options, "__proto__"), null);
    assert.equal(catalog.recipePatch("grape-jelly", "color", options, "dock"), null);
});
test("preview keys exclude overwritten settings while preserving relevant policies", () => {
    for (const scope of catalog.recipeScopes) {
        const id = "grape-jelly";
        const base = catalog.previewContext(options, scope.id);
        const patch = catalog.recipePatch(id, scope.id);
        const merged = schema.normalize({...options, ...patch});
        assert.deepEqual(plain(base), plain(catalog.previewContext(merged, scope.id)));
        assert.deepEqual(plain({...base, ...patch}), plain(catalog.previewContext(merged)));
        assert.notEqual(JSON.stringify(base), JSON.stringify(catalog.previewContext({...options, highContrast: false}, scope.id)));
        assert.equal(JSON.stringify(base), JSON.stringify(catalog.previewContext({...options, memo:"new memo"}, scope.id)));
    }
});

test("mixed recipe colors and materials retain normal and high contrast across both brightness families", () => {
    const day = require("../source/palettes.json");
    const night = require("../source/dark-palettes.json");
    const wallpapers = {Strawberry:"#F5C6CD", Cream:"#F6D69E", Lavender:"#D5CBEA", Mint:"#C7E1CE"};
    for (const dark of [false, true]) for (const highContrast of [false, true]) {
        for (const a of catalog.recipes) for (const b of catalog.recipes) {
            const colors = catalog.recipePatch(a.id, "color");
            const material = catalog.recipePatch(b.id, "material");
            const mixed = schema.normalize({...options, ...colors, ...material, opacityPercent: 82,
                highContrast, reduceTransparency: false,
                surfaceMaterials: {panel:"glass", dock:"jelly", widget:"pearl", control:"porcelain"}});
            const src = (dark ? night : day)[mixed.flavour];
            const base = {wallpaper: dark ? src.window : wallpapers[mixed.flavour], paper:src.view,
                card:src.card, tint:src.tint, berry:src.accent, ink:src.ink, secondary:src.muted};
            const resolved = catalog.resolvePalette(base, mixed, dark);
            for (const bg of catalog.textBackgrounds(resolved, mixed))
                for (const fg of ["ink", "secondary", "berry"])
                    assert.ok(catalog.contrast(resolved[fg], bg) >= (highContrast ? 7 : 4.5),
                        [a.id, b.id, dark, highContrast, fg, bg].join("/"));
        }
    }
});

// Every child is an independent ingredient and the parent is their exact union.
test("material and finish subscopes preserve all unselected settings and preview parity", () => {
    for (const parent of ["material", "finish"]) {
        const children = catalog.recipeScopeOptions(parent).slice(1);
        assert.equal(catalog.recipeScopeOptions("color").length, 0);
        for (const entry of catalog.recipes) {
            const whole = catalog.recipePatch(entry.id, parent);
            const combined = {};
            let draft = catalog.startDraft(options);
            for (const child of children) {
                assert.equal(catalog.recipeParentScope(child.id), parent);
                assert.equal(catalog.recipeScopeInfo(child.id).id, child.id);
                const patch = catalog.recipePatch(entry.id, child.id);
                for (const key of Object.keys(patch)) assert.ok(!Object.hasOwn(combined, key));
                Object.assign(combined, patch);
                const merged = schema.normalize({...options, ...patch});
                assert.deepEqual(plain(merged), {...plain(options), ...plain(patch)});
                const base = catalog.previewContext(options, child.id);
                assert.deepEqual(plain(base), plain(catalog.previewContext(merged, child.id)));
                assert.deepEqual(plain({...base, ...patch}), plain(catalog.previewContext(merged)));
                assert.ok(catalog.scopeMatches(merged, entry.id, child.id));
                const rolePatch = catalog.recipePatch(entry.id, child.id, options, "dock");
                const opticalKey = catalog.opticalRecipeKey(child.id);
                if (opticalKey) {
                    const expected = plain(options.surfaceOptics);
                    expected.dock[opticalKey] = entry.settings[opticalKey];
                    assert.deepEqual(plain(rolePatch), {surfaceOptics:expected});
                } else assert.equal(rolePatch, null);
                draft = catalog.stageRecipe(draft, options, entry.id, child.id);
            }
            assert.deepEqual(plain(combined), plain(whole));
            assert.deepEqual(plain({...options, ...catalog.draftPlan(draft, options).patch}),
                plain(schema.normalize({...options, ...whole})));
        }
    }
});

test("ingredient descriptions expose exact scoped values, not unrelated recipe decorations", () => {
    for (const entry of catalog.recipes) {
        const id=entry.id, v=entry.settings;
        assert.equal(catalog.ingredientSummary(catalog.recipePatch(id,"all"),"all"),"");
        const label=(scope,role)=>catalog.ingredientSummary(catalog.recipePatch(id,scope,options,role),scope,role);
        assert.equal(label("shape"),"둥글기 "+v.surfaceRoundness+" px");
        assert.equal(label("opacity"),"불투명도 "+v.opacityPercent+"%");
        assert.equal(label("gloss"),"광택 "+v.glossStrength+"%");
        assert.equal(label("texture"),"질감 "+v.textureStrength+"%");
        assert.equal(label("shadow"),"그림자 "+v.shadowStrength+"%");
        assert.equal(label("body"),catalog.materials.find(m=>m.id===v.material).name);
        assert.ok(label("color").includes(v.customAccent) && label("color").includes(v.customTint));
        assert.ok(label("ornament").includes(v.decorationStrength+"%"));
        assert.ok(label("effects").includes(v.effectStrength+"%"));
        assert.ok(label("material").includes(v.glossStrength+"%") && label("material").includes(v.opacityPercent+"%"));
        assert.ok(label("finish").includes(v.shadowStrength+"%") && label("finish").includes(v.effectStrength+"%"));
        for (const role of catalog.surfaceRoles) {
            assert.equal(label("material",role),catalog.recipeMaterialTargets.find(r=>r.id===role).name+" · "+label("body"));
            assert.ok(!label("material",role).includes("%"));
        }
        assert.equal(label("press"),v.pressColorMode==="custom"?"직접 "+v.customPressColor:"자동");
    }
    assert.equal(catalog.ingredientSummary(null,"gloss"),"");
});
