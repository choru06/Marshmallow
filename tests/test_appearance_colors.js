// SPDX-License-Identifier: MIT
const test = require('node:test');
const assert = require('node:assert/strict');
const colors = require('./qml_js_loader.js')('AppearanceColors.js');

test('minimum contrast retains the exact WCAG result and invalid color behavior', () => {
    const values = ['#000000','#FFFFFF','#808080','#abcdef',' #AaBbCc ','invalid',null];
    function reference(a,b) {
        if (!colors.channels(a) || !colors.channels(b)) return 1;
        const x = colors.luminance(a), y = colors.luminance(b);
        return (Math.max(x,y)+0.05)/(Math.min(x,y)+0.05);
    }
    for (const a of values) for (const b of values) {
        assert.equal(colors.contrast(a,b),reference(a,b));
        assert.equal(colors.minimumContrast(a,[b,'#123456']),Math.min(reference(a,b),reference(a,'#123456')));
    }
    assert.equal(colors.contrast('#000000','#FFFFFF'),21);
    assert.equal(colors.minimumContrast('invalid',[]),Infinity);
    assert.equal(colors.minimumContrast('#123456',Array(1)),NaN);
});
