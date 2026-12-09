// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"),fs=require("node:fs"),path=require("node:path"),test=require("node:test");
const {load,samples}=require("./text_cursor_fixture");
const api=load(fs.readFileSync(path.join(__dirname,"../companion-shell/TextTools.js"),"utf8"));
test("complex scans and UTF-8 byte counts do not construct string iterators",()=>{
    let calls=0;
    const original=String.prototype[Symbol.iterator];
    let stats,bytes;
    try {
        String.prototype[Symbol.iterator]=function(){++calls;return original.call(this);};
        stats=api.scan("한글 👩🏻‍💻 café");
        bytes=api.utf8Bytes("한글 👩🏻‍💻 café");
    }finally{String.prototype[Symbol.iterator]=original;}
    assert.equal(stats.bytes,bytes);
    assert.equal(calls,0);
});
test("ECMAScript whitespace classification holds for every code point",()=>{
    for(let cp=0;cp<0x110000;cp++){
        const value=String.fromCodePoint(cp);
        assert.equal(api.scan(value).nonSpace===0,/\s/.test(value),"U+"+cp.toString(16));
    }
});
test("UTF-16 cursor handles all sample boundaries, lone surrogates and byte counts",()=>{
    for(const text of samples()){
        const expected=Buffer.byteLength(text,"utf8");
        assert.equal(api.utf8Bytes(text),expected);
        const stats=api.scan(text);
        assert.equal(stats.bytes,expected);
        assert.equal(stats.words,text.split(/\s+/).filter(Boolean).length);
        assert.equal(stats.lines,text?text.split(/\r\n|\r|\n/).length:0);
    }
    for(const [s,n] of [["\ud800",3],["\udfff",3],["\ud800\udfff",4],["\ud800A",4],["\udfff\ud800",6]])
        assert.equal(api.utf8Bytes(s),n);
});
