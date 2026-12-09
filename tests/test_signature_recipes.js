// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");
const catalog = load("ThemeCatalog.js"), schema = load("SettingsSchema.js");
const day = require("../source/palettes.json"), night = require("../source/dark-palettes.json");
const plain = v => JSON.parse(JSON.stringify(v));
const signatures = catalog.recipes.filter(r => r.category === "signature");
const wallpapers = {Strawberry:"#F5C6CD", Cream:"#F6D69E", Lavender:"#D5CBEA", Mint:"#C7E1CE"};

test("signature looks are restrained, complete, editable and shareable", () => {
    assert.equal(signatures.length, 4);
    assert.equal(new Set(signatures.map(r => r.settings.material)).size, 4);
    for (const entry of signatures) {
        const v = catalog.recipe(entry.id);
        assert.equal(v.decoration, "none");
        assert.equal(v.decorationStrength, 0);
        assert.deepEqual(plain(v.effectLayers), []);
        assert.equal(v.effectStrength, 0);
        assert.equal(v.opacityPercent, 96);
        assert.ok(v.glossStrength <= 40 && v.textureStrength <= 50 && v.shadowStrength <= 35);
        assert.deepEqual(plain(schema.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,settings:v}))), plain(v));
        const options = schema.normalize({...v, reducedMotion:true, highContrast:true, motionDessert:"mochi", memo:"private", favoriteThemes:[entry.id]});
        assert.equal(catalog.matchRecipe(options), entry.id);
        assert.deepEqual(plain(options.favoriteThemes), [entry.id]);
        assert.equal(options.memo, "private");
        assert.equal(options.motionDessert, "mochi");
        assert.equal(options.reducedMotion, true);
        assert.equal(options.highContrast, true);
        assert.equal(catalog.searchRecipes(signatures, entry.name)[0].id, entry.id);
    }
});

test("signature colors and materials mix with every recipe under day/night and accessibility policies", () => {
    for (const signature of signatures) for (const other of catalog.recipes) {
        for (const [color, material] of [[signature, other], [other, signature]]) {
            for (const dark of [false, true]) for (const highContrast of [false, true]) {
                const options = schema.normalize({...catalog.recipePatch(color.id, "color"),
                    ...catalog.recipePatch(material.id, "material"), highContrast, reduceTransparency:highContrast});
                const src = (dark ? night : day)[options.flavour];
                const base = {wallpaper:dark ? src.window : wallpapers[options.flavour],paper:src.view,
                    card:src.card,tint:src.tint,berry:src.accent,ink:src.ink,secondary:src.muted};
                const palette = catalog.resolvePalette(base, options, dark);
                for (const bg of catalog.textBackgrounds(palette, options))
                    for (const fg of ["ink","secondary","berry"])
                        assert.ok(catalog.contrast(palette[fg],bg) >= (highContrast ? 7 : 4.5),
                            [color.id,material.id,dark,highContrast,fg,bg].join("/"));
            }
        }
    }
});
