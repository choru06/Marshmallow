// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const load=require("./qml_js_loader");
const C=load("ThemeCatalog.js");
const day=require("../source/palettes.json"),night=require("../source/dark-palettes.json");
const wp={Strawberry:"#F5C6CD",Cream:"#F6D69E",Lavender:"#D5CBEA",Mint:"#C7E1CE"};
const plain=v=>JSON.parse(JSON.stringify(v));
const base=(flavour,dark)=>{const p=(dark?night:day)[flavour];return {
    wallpaper:dark?p.window:wp[flavour],paper:p.view,card:p.card,tint:p.tint,
    berry:p.accent,ink:p.ink,secondary:p.muted};};
function uncached(b,o,dark) {const v=C.computePalette(b,o,dark);C.resolveInteractionColors(v,b,o,dark);return v;}
test("cache shares role permutations and dormant settings without losing active differences",()=>{
    const b=base("Strawberry",false);
    const o={colorMode:"palette",material:"milk",surfaceMaterials:{panel:"paper",dock:"jelly",widget:"knit",control:"paper"},
        customAccent:"#112233",customTint:"#445566",pressColorMode:"auto",customPressColor:"#123456",opacityPercent:82};
    C.paletteCache.length=0;
    const first=C.resolvePalette(b,o,false);
    const changed={...o,customAccent:"#FFFFFF",customTint:"#000000",customPressColor:"#FF0000",opacityPercent:96,
        surfaceMaterials:{control:"knit",widget:"paper",dock:"paper",panel:"jelly"}};
    assert.equal(C.resolvePalette(b,changed,false),first);
    assert.equal(C.paletteCache.length,1);
    assert.deepEqual(plain(first),plain(uncached(b,changed,false)));
    const glass={...o,material:"glass",opacityPercent:82};
    const a=C.resolvePalette(b,glass,false);
    const z=C.resolvePalette(b,{...glass,opacityPercent:96},false);
    assert.notEqual(a,z);
    assert.equal(C.resolvePalette(b,{...glass,reduceTransparency:true,opacityPercent:82},false),
        C.resolvePalette(b,{...glass,reduceTransparency:true,opacityPercent:96},false));
    const accent={...o,colorMode:"accent",customAccent:"#aabbcc"};
    const resolved=C.resolvePalette(b,accent,false);
    assert.equal(C.resolvePalette(b,{...accent,customAccent:"#AABBCC",customTint:"#FFFFFF"},false),resolved);
    assert.notEqual(C.resolvePalette(b,{...accent,pressColorMode:"custom"},false),resolved);
    assert.notEqual(C.resolvePalette(b,{...accent,customAccent:"#123456"},false),resolved);
    assert.notEqual(C.resolvePalette(b,{...accent,highContrast:true},false),resolved);
    assert.notEqual(C.resolvePalette(b,accent,true),resolved);
    assert.deepEqual(plain(C.resolvePalette(b,{...glass,opacityPercent:NaN},false)),
        plain(C.resolvePalette(b,{...glass,opacityPercent:90},false)));
});
test("semantic cache is bit-identical to uncached solver across material, brightness and policy matrix",()=>{
    const colors=["#000000","#FFFFFF","#FF0000","#00FF00","#0000FF","#808080","#FFFF00","#FF00FF","#00FFFF","#123456","#F5CEDB"];
    for(const dark of [false,true]) for(const highContrast of [false,true])
    for(const flavour of Object.keys(day)) for(const colorMode of ["palette","accent","custom"])
    for(const [i,customAccent] of colors.entries()) for(const reduceTransparency of [false,true]) {
        const b=base(flavour,dark), customTint=colors[(i+3)%colors.length];
        const material=C.materials[i%C.materials.length].id;
        const o={colorMode,customAccent,customTint,pressColorMode:i%2?"custom":"auto",
            customPressColor:colors[(i+5)%colors.length],highContrast,reduceTransparency,material,opacityPercent:82+i,
            surfaceMaterials:{panel:"glass",dock:"jelly",widget:"pearl",control:"porcelain"}};
        const variants=[o,{...o,surfaceMaterials:{control:"glass",widget:"jelly",dock:"pearl",panel:"porcelain"}},
            {...o,customPressColor:i%2?o.customPressColor.toLowerCase():"#ABABAB",customAccent:customAccent.toLowerCase(),
                customTint:customTint.toLowerCase(),opacityPercent:reduceTransparency?96:o.opacityPercent}];
        for(const v of variants){
            const actual=C.resolvePalette(b,v,dark);
            assert.deepEqual(plain(actual),plain(uncached(b,v,dark)));
            assert.ok(C.contrastReport(actual,v).pass);
        }
    }
    assert.ok(C.paletteCache.length<=24);
});
