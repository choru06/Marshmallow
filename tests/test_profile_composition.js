// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const schema = require("./qml_js_loader")("SettingsSchema.js");
const plain = v => JSON.parse(JSON.stringify(v));
const donor = schema.normalize({flavour:"Lavender",colorMode:"custom",customAccent:"#593E91",customTint:"#E6D5F0",
    material:"glass",surfaceMaterials:{panel:"glass",dock:"paper",widget:"knit",control:"jelly"},surfaceRoundness:36,
    effectLayers:["sugar","foil"],motionDessert:"mochi",motionBase:"fluent",speed:0.7,motionOverrides:{stretch:1.5},
    widgetEnabled:["memo","tasks"],widgetPosition:"bottom-right",fontChoice:"system",focusMinutes:45,mediaSeekStep:30});
const receiver = schema.normalize({flavour:"Mint",colorMode:"palette",material:"porcelain",motionDessert:"jelly",
    fontChoice:"rounded",widgetEnabled:["clock"],widgetPosition:"top-left",memo:"private",reducedMotion:true,
    highContrast:true,reduceTransparency:true,textScale:1.3,graphicsQuality:"simple",graphicsOnBattery:true,
    weatherUnits:"fahrenheit",dockAutoHide:false,autoLockMinutes:5,recentApps:["private.app"]});
const ids=plain(schema.profileScopes).map(s=>s.id).filter(id=>id!=="all");
test("scopes partition every look key and preserve protected or unrelated settings",()=>{
    const keys=ids.flatMap(id=>Object.keys(schema.scopedProfile(donor,id)));
    assert.equal(new Set(keys).size,keys.length);
    assert.deepEqual(keys.sort(),plain(schema.profileKeys).filter(k=>!schema.behaviourKeys.includes(k)).sort());
    for(const id of ids) {
        const patch=schema.scopedProfile(donor,id,true);
        assert.deepEqual(plain(schema.importProfile(schema.exportProfile(donor,false,id))),plain(patch));
        for(const key of ["memo","recentApps","highContrast","reducedMotion","autoLockMinutes","graphicsQuality","textScale"])
            assert.equal(Object.hasOwn(patch,key),false);
        const merged=schema.normalize({...receiver,...patch});
        for(const key of Object.keys(receiver)) {
            const expected=key==="useSystemFont" && id==="font" ? patch.fontChoice==="system"
                : Object.hasOwn(patch,key)?patch[key]:receiver[key];
            assert.deepEqual(plain(merged[key]),plain(expected),id+"/"+key);
        }
        assert.deepEqual(plain(schema.scopedProfile(merged,id)),plain(patch));
    }
    for(const bad of [null,"__proto__","constructor","unknown",[],["motion"]]) {
        assert.equal(schema.scopedProfile(donor,bad),null);
        assert.equal(schema.exportProfile(donor,false,bad),"");
    }
    assert.equal(schema.exportProfile({},false,"motion"),"");
    assert.deepEqual(plain(schema.scopedProfile(donor,"all",true)),plain(schema.profile(donor)));
    assert.deepEqual(plain(schema.scopedProfile(donor,"all",false)),plain(schema.lookOnly(schema.profile(donor))));
});
test("independent imports commute and partial documents never inject defaults",()=>{
    for(const a of ids) for(const b of ids) {
        const A=schema.scopedProfile(donor,a),B=schema.scopedProfile(donor,b);
        assert.deepEqual(plain(schema.normalize({...receiver,...A,...B})),plain(schema.normalize({...receiver,...B,...A})));
    }
    const partial=schema.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,
        settings:{motionDessert:"mochi",fontChoice:"system",reducedMotion:false}}));
    assert.deepEqual(plain(schema.scopedProfile(partial,"motion",true)),{motionDessert:"mochi"});
    assert.deepEqual(plain(schema.scopedProfile(partial,"layout",true)),{});
});
test("undo restores only changed unconflicted groups and keeps aliases atomic",()=>{
    const before=schema.profile(receiver);
    const after=schema.profile(schema.normalize({...receiver,...schema.scopedProfile(donor,"appearance"),...schema.scopedProfile(donor,"layout")}));
    const delta=schema.profileDelta(before,after);
    assert.equal(Object.hasOwn(delta.before,"motionDessert"),false);
    assert.deepEqual(plain(schema.profileUndoPatch(delta.before,delta.after,after)),plain(delta.before));
    const later=schema.normalize({...after,widgetPosition:"top-right",fontChoice:"suit",surfaceRoundness:12,
        colorMode:"accent",customAccent:"#121212"});
    const undo=schema.profileUndoPatch(delta.before,delta.after,later);
    for(const key of ["widgetPosition","fontChoice","surfaceRoundness","surfaceRadius","colorMode","accentMode","customColorsEnabled","customAccent"])
        assert.equal(Object.hasOwn(undo,key),false,key);
    const restored=schema.normalize({...later,...undo});
    assert.equal(restored.widgetPosition,"top-right");
    assert.equal(restored.fontChoice,"suit");
    assert.equal(restored.surfaceRoundness,12);
    assert.equal(restored.colorMode,"accent");
    assert.equal(restored.customAccent,"#121212");
    assert.equal(restored.material,receiver.material);
    assert.deepEqual(plain(restored.widgetEnabled),plain(receiver.widgetEnabled));
    assert.deepEqual(plain(schema.profileUndoPatch(delta.before,delta.after,restored)),{});
    assert.deepEqual(plain(schema.profileDelta(before,before)),{before:{},after:{}});
});
test("delta/undo own nested values and only profile keys enter history",()=>{
    const before=schema.profile(receiver),after=schema.profile(donor);
    const delta=schema.profileDelta({...before,memo:"old"},{...after,memo:"new"});
    assert.equal(Object.hasOwn(delta.before,"memo"),false);
    const untouched=JSON.stringify(before);
    const undo=schema.profileUndoPatch(delta.before,delta.after,after);
    undo.surfaceMaterials.panel="invalid"; undo.widgetEnabled.push("invalid");
    assert.equal(JSON.stringify(before),untouched);
    assert.notEqual(delta.before.surfaceMaterials.panel,"invalid");
    assert.ok(!delta.before.widgetEnabled.includes("invalid"));
});

test("profile undo preserves later role edits and restores each still-matching role",()=>{
    const before=schema.profile(receiver),after=schema.profile(donor);
    const delta=schema.profileDelta(before,after);
    const current=schema.normalize({...after,surfaceMaterials:{...after.surfaceMaterials,dock:"pearl"}});
    const patch=schema.profileUndoPatch(delta.before,delta.after,current);
    assert.equal(patch.surfaceMaterials.dock,"pearl");
    assert.equal(patch.surfaceMaterials.panel,before.surfaceMaterials.panel);
    assert.equal(patch.surfaceMaterials.widget,before.surfaceMaterials.widget);
    assert.equal(patch.surfaceMaterials.control,before.surfaceMaterials.control);
    const restored=schema.normalize({...current,...patch});
    assert.deepEqual(plain(schema.profileUndoPatch(delta.before,delta.after,restored)),{});
});
