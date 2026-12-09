// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const G=require("./qml_js_loader")("DisclosureHeaderGeometry.js");
test("header measurement reserves every visible part and switches only when needed",()=>{
    assert.equal(G.naturalWidth(16,100,80,20,20,8),276);
    assert.equal(G.stack(276,16,100,80,20,20,8),false);
    assert.equal(G.stack(275,16,100,80,20,20,8),true);
    assert.equal(G.naturalWidth(16,100,0,0,20,8),160);
    assert.equal(G.stack(160,16,100,0,0,20,8),false);
    assert.equal(G.stack(159,16,100,0,0,20,8),true);
});
test("responsive threshold remains finite and monotonic for all text scales",()=>{
    for(const padding of [0,4,12,16,24,NaN])
        for(const title of [0,12,48,200,1000,NaN])
            for(const summary of [0,12,200,1000,Infinity])
                for(const icon of [0,20])
                    for(const gap of [0,4,8,NaN]) {
                        const w=G.naturalWidth(padding,title,summary,icon,20,gap);
                        assert.ok(Number.isFinite(w)&&w>=20);
                        assert.equal(G.stack(w,padding,title,summary,icon,20,gap),false);
                        assert.equal(G.stack(w-1,padding,title,summary,icon,20,gap),true);
                    }
});
