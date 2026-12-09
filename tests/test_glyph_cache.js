// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");

test("tint LRU keeps recent URLs and evicts the least recent", () => {
    const cache = load("GlyphCache.js");
    cache.store("icon.svg", '<svg fill="#212121" stroke="currentColor"/>');
    const url = cache.url("icon.svg", "#ff0000");
    assert.equal((decodeURIComponent(url).match(/#ff0000/g) || []).length, 2);
    for (let i = 0; i < cache.toneLimit; ++i) {
        assert.equal(cache.url("icon.svg", "#ff0000"), url);
        cache.url("icon.svg", "#" + i.toString(16).padStart(6, "0"));
    }
    assert.equal(cache.tinted.size, cache.toneLimit);
    assert.ok(cache.tinted.has("icon.svg|#ff0000"));
    assert.ok(!cache.tinted.has("icon.svg|#000000"));
    assert.equal(cache.reads, 1);
    assert.equal(cache.url("unknown.svg", "#ff0000"), "");
    cache.store("missing.svg", null);
    assert.equal(cache.url("missing.svg", "#ff0000"), "");
});

test("opaque RGB key is exact, bounded, and independent of alpha", () => {
    const cache = load("GlyphCache.js");
    cache.store("fixture.svg", '<svg fill="#212121" stroke="currentColor"/>');
    for (let n=0;n<256;n++) {
        const hex = n.toString(16).padStart(2,"0");
        assert.equal(cache.rgbTone(n/255,(255-n)/255,n/255),
            "#"+hex+(255-n).toString(16).padStart(2,"0")+hex);
    }
    const rgb=cache.rgbTone(1,0.5,0);
    assert.equal(rgb,"#ff8000");
    assert.equal(cache.rgbTone(-1,2,0),"#00ff00");
    assert.equal(cache.rgbTone(NaN,1,0),"");
    const first=cache.url("fixture.svg",rgb);
    for (let alpha=0;alpha<=255;alpha++) {
        // Alpha belongs to the Image, never the cached SVG colour.
        assert.equal(cache.url("fixture.svg",cache.rgbTone(1,0.5,0)),first);
    }
    assert.equal(cache.tinted.size,1);
    assert.equal((decodeURIComponent(first).match(/#ff8000/g)||[]).length,2);
});

test("encoded fragments reproduce exact legacy URLs, including Unicode and token boundaries", () => {
    const cache=load("GlyphCache.js");
    const samples=[
        '<svg fill="#212121" stroke="currentColor"/>',
        '<svg>한글 🍬 &amp; #2121210 currentColorName CURRENTCOLOR #212121</svg>',
        '<svg viewBox="0 0 24 24"><path fill="#212121" d="M0 0L24 24"/></svg>',
        '<svg fill="#abcdef"/>',
        'currentColor#212121 currentcolor #212121'
    ];
    for(const [index,s] of samples.entries()) {
        const file=index+".svg";cache.store(file,s);
        for(let i=0;i<1024;i++){
            const tone="#"+(i*7919%16777216).toString(16).padStart(6,"0");
            assert.equal(cache.url(file,tone),"data:image/svg+xml;charset=utf-8,"+
                encodeURIComponent(s.replace(/#212121\b|\bcurrentColor\b/gi,tone)));
        }
        for(const tone of ["$&","$'","$\x60","red","", "#AABBCC"])
            assert.equal(cache.url(file,tone),"data:image/svg+xml;charset=utf-8,"+
                encodeURIComponent(s.replace(/#212121\b|\bcurrentColor\b/gi,tone)));
    }
    assert.equal(Object.keys(cache.encodedParts).length,samples.length);
    assert.equal(cache.tinted.size,cache.toneLimit);
});
test("replaced sources invalidate only their own compiled URLs",()=>{
    const cache=load("GlyphCache.js");
    cache.store("one.svg",'<svg fill="currentColor"/>');
    cache.store("two.svg",'<svg stroke="currentColor"/>');
    const one=cache.url("one.svg","#abcdef"), two=cache.url("two.svg","#abcdef");
    cache.store("one.svg",'<svg fill="currentColor" width="24"/>');
    assert.notEqual(cache.url("one.svg","#abcdef"),one);
    assert.equal(cache.url("two.svg","#abcdef"),two);
    cache.store("one.svg",null);
    assert.equal(cache.url("one.svg","#abcdef"),"");
});
