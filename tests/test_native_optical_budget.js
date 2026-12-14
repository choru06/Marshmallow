// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname,"../apps/native/qml/Marshmallow/Kit/MallowMaterialSurface.qml"),"utf8");
const Policy = require("./qml_js_loader")("mallow-kit/MaterialFinishPolicy.js");
const ctx=vm.createContext({Policy});
for(const name of ["strength","finishContributes"]){
    const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
    assert.ok(m,name);vm.runInContext(m[0],ctx);
}
test("native raster is allocated only for a visible material contribution",()=>{
    for(const material of ["milk","glass","marshmallow","unknown"])
    for(const decorative of [false,true])for(const gloss of [0,.6])
    for(const texture of [0,.45])for(const ornament of ["none","pearls"])
    for(const ornaments of [0,.4])for(const layers of [[],["sugar"]])
    for(const effects of [0,.55])for(const width of [0,99,100,200])
    for(const height of [0,71,72,150]){
        const expected=width>0 && height>0 && ((["glass","marshmallow"].includes(material)&&(gloss>0||texture>0))
            ||(decorative&&((width>=100&&height>=72&&ornament!=="none"&&ornaments>0)||(layers.length>0&&effects>0))));
        assert.equal(ctx.finishContributes(material,decorative,gloss,texture,ornament,ornaments,layers,effects,width,height),expected);
    }
});
test("invalid strengths never create excess opacity",()=>{
    for(const max of [1,100])for(const value of [-100,0,.2,1,50,100,200,NaN,Infinity,undefined,null,"1"])
        assert.equal(ctx.strength(value,max),Number.isFinite(value)?Math.max(0,Math.min(max,value))/max:0);
});

test("shell and native resolve the same runtime-neutral material painter",()=>{
    const shell=fs.readFileSync(path.join(__dirname,"../companion-shell/MaterialSurface.qml"),"utf8");
    for (const source of [shell,qml]) {
        assert.match(source, /import ".*mallow-kit" as Kit/);
        assert.match(source, /sourceComponent: Kit[.]MaterialDecoration/);
    }
    const painter=fs.readFileSync(path.join(__dirname,"../companion-shell/mallow-kit/MaterialDecoration.qml"),"utf8");
    assert.doesNotMatch(painter, /^import (?:Quickshell|".*[.][.]\/)/m);
});
