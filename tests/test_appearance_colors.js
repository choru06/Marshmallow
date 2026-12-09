// SPDX-License-Identifier: MIT
const test = require('node:test');
const assert = require('node:assert/strict');
const colors = require('./qml_js_loader.js')('AppearanceColors.js');

test('opaque sRGB contrast uses WCAG luminance including the linear segment', () => {
    assert.equal(colors.contrast('#000000', '#ffffff'), 21);
    assert.equal(colors.contrast('#ffffff', '#000000'), 21);
    assert.equal(colors.contrast('#123456', '#123456'), 1);
    // Every channel of #0a0a0a is below the sRGB transfer breakpoint.
    const dark = (10 / 255) / 12.92;
    assert.ok(Math.abs(colors.luminance('#0a0a0a') - dark) < 1e-15);
    assert.ok(Math.abs(colors.contrast('#0a0a0a', '#ffffff') - 1.05 / (dark + 0.05)) < 1e-12);
    assert.ok(Math.abs(colors.contrast('#808080', '#ffffff') - 3.9494396480491156) < 1e-12);
    assert.equal(colors.contrast(' #AaBbCc ', '#aabbcc'), 1);
});

test('minimum contrast selects the weakest surface and keeps empty input semantics', () => {
    assert.equal(colors.minimumContrast('#000000', ['#ffffff', '#000000', '#808080']), 1);
    assert.equal(colors.minimumContrast('#000000', ['#ffffff']), 21);
    assert.equal(colors.minimumContrast('#000000', []), Infinity);
    assert.equal(colors.minimumContrast('invalid', []), Infinity);
});

test('invalid colors and sparse surface arrays retain their existing results', () => {
    for (const value of ['invalid', '#fff', '#aabbccdd', '', null, undefined]) {
        assert.equal(colors.contrast(value, '#ffffff'), 1);
        assert.equal(colors.contrast('#ffffff', value), 1);
        assert.equal(colors.minimumContrast(value, ['#ffffff']), 1);
        assert.equal(colors.minimumContrast('#000000', ['#ffffff', value]), 1);
    }
    assert.ok(Number.isNaN(colors.minimumContrast('#123456', Array(1))));
    assert.ok(Number.isNaN(colors.minimumContrast('#123456', ['#ffffff', , '#000000'])));
});
