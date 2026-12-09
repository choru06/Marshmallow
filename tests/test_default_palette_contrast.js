// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const C=require("./qml_js_loader")("ThemeCatalog.js"),S=require("./qml_js_loader")("SettingsSchema.js");
const day=require("../source/palettes.json"),night=require("../source/dark-palettes.json");
const wallpapers={Strawberry:"#F5C6CD",Cream:"#F6D69E",Lavender:"#D5CBEA",Mint:"#C7E1CE"};
function base(flavour,dark) {
    const src=(dark?night:day)[flavour];
    return {paper:src.view,card:src.card,tint:src.tint,wallpaper:dark?src.window:wallpapers[flavour],
        berry:src.accent,ink:src.ink,secondary:src.muted};
}
test("built-in ink is readable for every material, role, opacity and accessibility policy",()=>{
    for(const dark of [false,true]) for(const flavour of Object.keys(day)) {
        const original=base(flavour,dark),before=JSON.stringify(original);
        for(const material of C.materials) for(const role of ["global",...C.surfaceRoles])
            for(const opacityPercent of [82,90,96]) for(const highContrast of [false,true])
                for(const reduceTransparency of [false,true]) {
                    const options=S.normalize({flavour,colorMode:"palette",material:role==="global"?material.id:"milk",
                        surfaceMaterials:role==="global"?{}:{[role]:material.id},opacityPercent,highContrast,reduceTransparency});
                    const p=C.resolvePalette(original,options,dark),target=highContrast?7:4.5;
                    const detail=[flavour,dark,material.id,role,opacityPercent,highContrast,reduceTransparency].join("/");
                    for(const fg of ["ink","secondary","berry"]) {
                        for(const bg of C.textBackgrounds(p,options)) assert.ok(C.contrast(p[fg],bg)>=target,detail+"/"+fg+"/"+bg);
                        assert.ok(C.contrast(p[fg],p.pressed)>=target,detail+"/pressed/"+fg);
                    }
                    assert.ok(C.contrast(p.pressRippleColor,p.pressed)>=target,detail+"/ripple");
                    assert.ok(C.contrast(p.paper,p.pressedStrong)>=target,detail+"/strong");
                    if(!highContrast) for(const key of ["paper","card","tint","wallpaper"]) assert.equal(p[key],original[key]);
                    const audit=C.contrastReport(p,options);
                    assert.equal(audit.target,target);
                    assert.equal(audit.pass,true,detail);
                    assert.equal(audit.minimum,Math.min(...audit.rows.map(x=>x.ratio)));
                    assert.equal(audit.rows.find(row=>row.id==="strong").ratio,
                        Math.min(C.contrast(p.paper,p.berry),C.contrast(p.paper,p.pressedStrong)));
                    assert.equal(C.resolvePalette(original,options,dark),p);
                }
        assert.equal(JSON.stringify(original),before);
    }
});
test("audit flags raw failing colors without rounding or mutating input",()=>{
    const p=base("Mint",false),values=S.normalize({colorMode:"palette"});
    const resolved=C.resolvePalette(p,values,false);
    const raw={...resolved,berry:p.berry,secondary:p.secondary},snapshot=JSON.stringify(raw);
    const report=C.contrastReport(raw,values);
    assert.equal(report.pass,false);
    assert.ok(report.minimum<4.5);
    assert.equal(JSON.stringify(raw),snapshot);
    assert.equal(C.contrastReport(resolved,values).pass,true);
});
