// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/ThemeCatalog.js'), 'utf8').replace(/^\.pragma library\s*/m, '');
function context() {
    const ctx = vm.createContext({});
    vm.runInContext(source, ctx);
    return ctx;
}
const base = {paper:'#FAE8EF', card:'#FFF3F6', tint:'#EFD1DD', wallpaper:'#F0DDE8', berry:'#A34F70', ink:'#38232C', secondary:'#6C4251'};
const options = {colorMode:'custom', customAccent:'#FFFFFF', customTint:'#F5CEDB', highContrast:true,
    material:'glass', opacityPercent:82, surfaceMaterials:{panel:'glass',dock:'honey',widget:'knit',control:'translucent'}};

test('8-bit luminance uses the same transfer function without repeated powers', () => {
    const ctx = context();
    vm.runInContext('var powerCalls = 0; var originalPow = Math.pow; Math.pow = function(a,b) { powerCalls++; return originalPow(a,b); };', ctx);
    const linear = n => { const c = n / 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
    for (let i = 0; i < 256; i++) {
        const channels = [i, 255-i, (i*73)%256];
        const colour = '#' + channels.map(n=>n.toString(16).padStart(2,'0')).join('');
        assert.equal(ctx.luminance(colour), 0.2126*linear(channels[0])+0.7152*linear(channels[1])+0.0722*linear(channels[2]));
    }
    for (const colour of [null, undefined, '#xyz', 42]) assert.equal(ctx.luminance(colour), 0);
    assert.equal(ctx.powerCalls, 0);
});

test('palette searches reuse invariant material backgrounds and retain exact output', () => {
    const ctx = context();
    const original = ctx.surfaceTone;
    let calls = 0;
    ctx.surfaceTone = (...args) => { calls++; return original(...args); };
    const palette = ctx.resolvePalette(base, options, false);
    assert.equal(calls, 10, 'five material roles per custom and high-contrast phase');
    assert.equal(ctx.resolvePalette(base, options, false), palette, 'existing cache still shares result');
    assert.equal(calls, 10);
    // All backgrounds remain exposed in their existing order, including
    // berry-dependent mixes and both extremes of translucent surfaces.
    const expected = [palette.paper, palette.card, palette.tint, ctx.mix(palette.paper,palette.wallpaper,0.32),
        ctx.mix(palette.paper,palette.berry,0.08),ctx.mix(palette.tint,palette.berry,0.15)];
    for (const role of [undefined, ...ctx.surfaceRoles]) {
        const material = ctx.effectiveMaterial(options, role), body = original(palette,material);
        expected.push(body);
        if (ctx.isTranslucent(material)) expected.push(ctx.mix('#000000',body,0.82),ctx.mix('#FFFFFF',body,0.82));
    }
    assert.deepEqual(Array.from(ctx.textBackgrounds(palette, options)), Array.from(new Set(expected)));
});
