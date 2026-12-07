// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/LauncherLogic.js'), 'utf8').replace(/^\.pragma library\s*/m, '');
function context() {
    const ctx = vm.createContext({});
    vm.runInContext(source, ctx);
    return ctx;
}

test('non-Hangul metadata and queries avoid per-character conversion', () => {
    const ctx = context();
    vm.runInContext('var calls = 0; var original = String.prototype.codePointAt; String.prototype.codePointAt = function(i) { calls++; return original.call(this,i); };', ctx);
    for (const text of ['Blender 4.5', 'Ｃａｆé 😀 Ελληνικά', '映像編集', 'a'.repeat(10000), '\u1113\u1176\u11c3', null]) {
        assert.equal(ctx.initials(text), '');
        assert.equal(ctx.keyboardText(text), '');
    }
    assert.equal(ctx.isInitialsQuery('blender'), false);
    const records = ctx.buildIndex([{id:'org.blender.Blender',name:'Blender',genericName:'3D Modeler',keywords:['render','animation','mesh']}]);
    assert.equal(records[0].nameInitials, '');
    assert.equal(records[0].searchInitials, '');
    assert.equal(records[0].keyboardName, '');
    assert.equal(ctx.calls, 0);
});

test('all modern Hangul syllables and jamo retain their conversion', () => {
    const ctx = context();
    const leading = ['r','R','s','e','E','f','a','q','Q','t','T','d','w','W','c','z','x','v','g'];
    const vowel = ['k','o','i','O','j','p','u','P','h','hk','ho','hl','y','n','nj','np','nl','b','m','ml','l'];
    const trailing = ['r','R','rt','s','sw','sg','e','f','fr','fa','fq','ft','fx','fv','fg','a','q','qt','t','T','d','w','c','z','x','v','g'];
    for (let code = 0xac00; code <= 0xd7a3; ++code) {
        const text = String.fromCharCode(code), offset = code - 0xac00, tail = offset % 28;
        assert.equal(ctx.initials(text), String.fromCharCode(0x1100 + Math.floor(offset/588)));
        assert.equal(ctx.keyboardText(text), (leading[Math.floor(offset/588)] + vowel[Math.floor(offset%588/28)] + (tail ? trailing[tail-1] : '')).toLowerCase());
    }
    for (const [start, keys] of [[0x1100,leading],[0x1161,vowel],[0x11a8,trailing]]) {
        for (let i = 0; i < keys.length; ++i) {
            const text = String.fromCharCode(start+i);
            assert.equal(ctx.initials(text), start === 0x1100 ? text : '');
            assert.equal(ctx.keyboardText(text), keys[i].toLowerCase());
        }
    }
});

test('NFKC compatibility and mixed-script input use the original conversion rules', () => {
    const ctx = context();
    assert.equal(ctx.initials('ㄱ'), ''); // initials itself does not normalize
    assert.equal(ctx.keyboardText('ㄱ'), 'r');
    assert.equal(ctx.keyboardText('㉮'), 'rk');
    assert.equal(ctx.keyboardText(' Ａ😀한글 '), 'a😀gksrmf');
    assert.equal(ctx.keyboardText('한글'), 'gksrmf');
    assert.equal(ctx.initials('a한😀ᄀ글'), 'ᄒᄀᄀ');
    assert.equal(ctx.isInitialsQuery('ㄱ ㅎ'), true);
    const records = ctx.buildIndex([{id:'app',name:'한글 Blender',keywords:['편집','ＣＡＤ']}]);
    assert.equal(records[0].nameInitials, 'ᄒᄀ');
    assert.equal(records[0].searchInitials, 'ᄒᄀᄑᄌ');
    assert.equal(records[0].keyboardName, 'gksrmf blender');
});
