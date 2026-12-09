// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const {test} = require('node:test');
const load = require('./qml_js_loader');

test('short and simple text does not build the Unicode lookup pages', () => {
    const api = load('TextTools.js');
    api.scan('한글 ascii\r\n'.repeat(10000));
    api.scan('👩🏻‍💻 café');
    assert.equal(api.unicodePages, null);
    api.scan('👩🏻‍💻 café'.repeat(1000));
    assert.equal(api.unicodePages.filter(Boolean).length, 114);
    assert.equal(api.unicodePages.filter(Boolean).reduce((sum,page)=>sum+page.byteLength,0), 29184);
});

test('every scalar has identical membership to the existing Unicode 16 ranges', () => {
    const api = load('TextTools.js');
    api.buildUnicodePages();
    const tables = [
        ['isExtend','extendRanges'], ['isSpacing','spacingRanges'],
        ['isPrepend','prependRanges'], ['isIndicConsonant','consonantRanges'],
        ['isIndicLinker','linkerRanges'], ['isControl','controlRanges'],
        ['isPictographic','pictographicRanges']
    ];
    for(const [name,range] of tables) {
        for(let cp=0;cp<=0x10ffff;cp++) {
            const expected=(name==='isControl'&&(cp===10||cp===13))||api.inRanges(cp,api[range]);
            if(api[name](cp)!==expected) assert.fail(name+' differs at U+'+cp.toString(16));
        }
    }
});

test('large mixed input preserves statistics and bypasses range searches', () => {
    const api = load('TextTools.js');
    const unit='漢字 ภาษาไทย हिंदी 👩🏻‍💻 한 é ';
    const value=unit.repeat(3000);
    // Run the independent original-range path with a short unit before warmup.
    const one=api.scan(unit);
    const original=api.inRanges;
    let calls=0;
    api.inRanges=(cp,ranges)=>{++calls;return original(cp,ranges);};
    const result=api.scan(value);
    assert.equal(calls,0);
    assert.equal(result.characters,one.characters*3000);
    assert.equal(result.nonSpace,one.nonSpace*3000);
    assert.equal(result.words,one.words*3000);
    assert.equal(result.lines,1);
    assert.equal(result.bytes,Buffer.byteLength(value));
    const pages=api.unicodePages;
    assert.equal(JSON.stringify(api.scan(value)),JSON.stringify(result));
    assert.equal(api.unicodePages,pages);
});
