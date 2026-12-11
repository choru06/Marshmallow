// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const load = require("./qml_js_loader");
const P = load("PreviewPolicy.js");
test("partial recipe retains accessibility and explicit complete draft wins", () => {
    for (const high of [false,true])
        for (const reduce of [false,true])
            for (const draftHigh of [undefined,false,true])
                for (const draftReduce of [undefined,false,true]) {
                    const source={highContrast:draftHigh,reduceTransparency:draftReduce,material:"glass"};
                    const next=P.options(source,high,reduce);
                    assert.equal(next.highContrast,draftHigh===undefined?high:draftHigh);
                    assert.equal(next.reduceTransparency,draftReduce===undefined?reduce:draftReduce);
                    assert.equal(source.highContrast,draftHigh);
                    assert.equal(source.reduceTransparency,draftReduce);
                }
});
test("glass adjustment is restricted to normal palette ink and respects role overrides", () => {
    for (const high of [false,true])
        for (const mode of ["palette","accent","custom"])
            for (const material of ["glass","milk"])
                for (const override of ["glass","milk"]) {
                    const v={highContrast:high,colorMode:mode,material,surfaceMaterials:{panel:override}};
                    assert.equal(P.glassInk(v),!high && mode==="palette" && (material==="glass" || override==="glass"));
                }
    assert.equal(P.mode({customColorsEnabled:true}),"custom");
    assert.equal(P.mode({accentMode:"custom"}),"accent");
    assert.equal(P.mode({}),"palette");
});

test("staged motion specimen preserves independent timing and policy without private values", () => {
    const C=load("ThemeCatalog.js"), S=load("SettingsSchema.js");
    const plain=v=>JSON.parse(JSON.stringify(v));
    const current=S.normalize({material:"porcelain",motionBase:"fluent",motionDessert:"mochi",
        motionOverrides:{stretch:1.5},speed:0.7,motionStrength:0,motionDistance:8,
        highContrast:true,reduceTransparency:true,reducedMotion:true,animationsEnabled:false,
        fades:false,pressResponse:"tilt",memo:"private",favoriteThemes:["grape-jelly"]});
    for(const recipe of C.recipes) for(const role of C.surfaceRoles) {
        const appearance={...C.previewContext(current),...C.recipePatch(recipe.id,"material",current,role)};
        const values=P.motionSpecimenOptions(appearance,current);
        assert.equal(C.effectiveMaterial(values,role),recipe.settings.material);
        for(const key of ["motionBase","motionDessert","motionOverrides","speed","motionStrength","motionDistance",
            "highContrast","reduceTransparency","reducedMotion","animationsEnabled","fades","pressResponse"])
            assert.deepEqual(plain(values[key]),plain(current[key]),key);
        assert.equal(Object.hasOwn(values,"memo"),false);
        assert.equal(Object.hasOwn(values,"favoriteThemes"),false);
        assert.deepEqual(plain(values),plain(P.motionSpecimenOptions(appearance,{...current,memo:"changed"})));
        values.motionOverrides.stretch=9;
        assert.equal(current.motionOverrides.stretch,1.5);
    }
});

test("backdrop alpha matches surface policy and contrast endpoints without affecting opaque fallback",()=>{
    const C=load("ThemeCatalog.js");
    for(const material of C.materials.map(m=>m.id))
    for(const opacityPercent of [undefined,NaN,0,82,90,96,100])
    for(const reduceTransparency of [true,false])
    for(const highContrast of [true,false]) {
        const values={material,opacityPercent,reduceTransparency,highContrast};
        const expected= !reduceTransparency && C.isTranslucent(material)
            ? (Number.isFinite(opacityPercent)?Math.min(96,Math.max(82,opacityPercent))/100:0.9):1;
        assert.equal(C.surfaceAlpha(material,values,true),expected);
        assert.equal(C.surfaceAlpha(material,values,false),1);
        assert.equal(C.surfaceAlpha(material,values,undefined),1);
        const base={paper:"#F6E8EC",wallpaper:"#C5C1CF",card:"#FFFFFF",tint:"#F8D9DC",berry:"#934962",ink:"#302129",secondary:"#644B56"};
        const grounds=C.staticTextBackgrounds(base,values),tone=C.surfaceTone(base,material);
        if(expected<1) {
            assert.ok(grounds.includes(C.mix("#000000",tone,expected)));
            assert.ok(grounds.includes(C.mix("#FFFFFF",tone,expected)));
        }
    }
});
