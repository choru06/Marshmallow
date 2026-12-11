const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");
const S=load("SettingsSchema.js"), C=load("ThemeCatalog.js"), D=load("ThemeDraft.js");
const plain = x => JSON.parse(JSON.stringify(x));
const baseline = S.normalize({glossStrength:60,textureStrength:45});
const changed = (options,role,key,value) => {
    const next=plain(options.surfaceOptics); next[role][key]=value;
    return S.normalize({...options,surfaceOptics:next});
};
test("inherited optical channels normalize, clamp and stay independent",()=>{
    for(const role of C.surfaceRoles) for(const key of C.opticalKeys) {
        assert.equal(baseline.surfaceOptics[role][key],-1);
        assert.equal(C.opticalStrength(baseline,role,key,10),baseline[key]);
        for(const value of [0,1,25,100,150,-5,null,NaN,"60"]) {
            const input={...baseline,surfaceOptics:{[role]:{[key]:value,unknown:80},unknown:{[key]:90}}};
            const normalized=S.normalize(input);
            const expected=typeof value==="number"&&Number.isFinite(value)&&value>=0?Math.min(100,value):-1;
            assert.equal(normalized.surfaceOptics[role][key],expected);
            assert.equal(C.opticalStrength(normalized,role,key,10),expected===-1?baseline[key]:expected);
            assert.equal(Object.keys(normalized.surfaceOptics).length,4);
            for(const other of C.surfaceRoles) for(const channel of C.opticalKeys)
                if(other!==role||channel!==key) assert.equal(normalized.surfaceOptics[other][channel],-1);
        }
    }
});
test("draft conflicts, resolution, review and undo are per role and channel",()=>{
    for(const role of C.surfaceRoles) for(const key of C.opticalKeys) {
        const local=changed(baseline,role,key,0), otherKey=C.opticalKeys.find(k=>k!==key);
        const draft=C.stageAppearance(C.startDraft(baseline),baseline,{surfaceOptics:local.surfaceOptics});
        const external=changed(baseline,role,otherKey,33);
        const plan=C.draftPlan(draft,external);
        assert.equal(plan.valid,true); assert.equal(plan.conflicts.length,0); assert.equal(plan.count,1);
        assert.equal(plan.patch.surfaceOptics[role][otherKey],33);
        assert.equal(plan.patch.surfaceOptics[role][key],0);
        const conflict=changed(external,role,key,77);
        const id="optic:"+role+":"+key;
        assert.deepEqual(plain(C.draftPlan(draft,conflict).conflicts),[id]);
        assert.equal(D.review(draft,conflict)[0].id,id);
        assert.equal(C.draftPlan(D.resetGroup(draft,conflict,id),conflict).count,0);
        assert.equal(C.draftPlan(C.keepCurrentOnConflicts(draft,conflict),conflict).count,0);
        assert.equal(C.draftPlan(C.rebaseDraft(draft,conflict),conflict).conflicts.length,0);
        const applied=S.normalize({...external,...plan.patch}), edited=changed(applied,role,otherKey,55);
        const patch=C.themeUndoPatch({before:C.appearance(external),after:C.appearance(applied)},edited);
        assert.equal(patch.surfaceOptics[role][key],-1);
        assert.equal(patch.surfaceOptics[role][otherKey],55);
        const profilePatch=S.profileUndoPatch(external,applied,edited);
        assert.equal(profilePatch.surfaceOptics[role][key],-1);
        assert.equal(profilePatch.surfaceOptics[role][otherKey],55);
    }
});
test("partial recipes preserve role optics, complete recipes restore inheritance",()=>{
    const current=changed(baseline,"dock","glossStrength",0);
    for(const entry of C.recipes) {
        for(const scope of C.recipeScopes.filter(s=>s.id!=="all")) {
            const patch=C.recipePatch(entry.id,scope.id,current);
            assert.equal(Object.hasOwn(patch,"surfaceOptics"),false);
        }
        const full=C.recipePatch(entry.id,"all",current);
        assert.deepEqual(plain(full.surfaceOptics),plain(C.inheritedOptics()));
    }
    assert.deepEqual(plain(S.normalize({}).surfaceOptics),plain(C.inheritedOptics()));
});

test("profile import roundtrips optics and rejects invalid channel payloads",()=>{
    const edited=changed(baseline,"widget","textureStrength",0);
    const serialized=JSON.stringify({format:"marshmallow-customization",version:1,settings:{surfaceOptics:edited.surfaceOptics}});
    assert.deepEqual(plain(S.importProfile(serialized).surfaceOptics),plain(edited.surfaceOptics));
    for(const value of [null,[],{}, {widget:{textureStrength:0}}, {...edited.surfaceOptics, extra:{}}]) {
        assert.throws(()=>S.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,settings:{surfaceOptics:value}})));
    }
    const legacy=S.importProfile(JSON.stringify({format:"marshmallow-customization",version:1,settings:{glossStrength:35}}));
    assert.equal(Object.hasOwn(legacy,"surfaceOptics"),false);
    const staged=D.stage(C.startDraft(baseline),baseline,{surfaceOptics:edited.surfaceOptics});
    assert.equal(C.draftPlan(staged,baseline).patch.surfaceOptics.widget.textureStrength,0);
});

test("borrow one optical channel for a role, keep gallery keys stable and preserve independent values",()=>{
    const current=S.normalize({...baseline,material:"pudding",highContrast:true,memo:"private",
        surfaceOptics:{panel:{glossStrength:0,textureStrength:24},dock:{glossStrength:30,textureStrength:77},
            widget:{glossStrength:15},control:{textureStrength:95}}});
    for(const entry of C.recipes) for(const scope of ["gloss","texture"]) for(const role of C.surfaceRoles) {
        const key=C.opticalRecipeKey(scope), value=entry.settings[key];
        const patch=C.recipePatch(entry.id,scope,current,role);
        assert.deepEqual(Object.keys(patch),["surfaceOptics"]);
        const expected=plain(current.surfaceOptics); expected[role][key]=value;
        assert.deepEqual(plain(patch.surfaceOptics),expected);
        const merged=S.normalize({...current,...patch});
        assert.deepEqual(plain(merged),{...plain(current),surfaceOptics:expected});
        assert.equal(C.opticalStrength(merged,role,key,0),value);
        assert.equal(C.scopeMatches(merged,entry.id,scope,role),true);
        assert.equal(C.ingredientSummary(patch,scope,role),C.recipeMaterialTargets.find(t=>t.id===role).name+
            " · "+(scope==="gloss"?"광택":"질감")+" "+value+"%");
        const base=C.previewContext(current,scope,role);
        assert.equal(Object.hasOwn(base.surfaceOptics[role],key),false);
        assert.deepEqual(plain(base),plain(C.previewContext(merged,scope,role)));
        assert.deepEqual(plain({...base,...C.recipePatch(entry.id,scope,base,role)}),plain(C.previewContext(merged)));
        const draft=C.stageRecipe(C.startDraft(current),current,entry.id,scope,role);
        const plan=C.draftPlan(draft,current);
        assert.equal(plan.count,current.surfaceOptics[role][key]===value?0:1);
        assert.equal(plan.conflicts.length,0);
        assert.deepEqual(plain(S.normalize({...current,...plan.patch})),plain(merged));
        patch.surfaceOptics[role][key]=999;
        assert.notEqual(current.surfaceOptics[role][key],999);
        assert.equal(C.recipePatch(entry.id,scope,current,"unknown"),null);
    }
});

// Lightweight control rims must resolve the same role as the full Canvas.
const Tile=load("ControlTileFinish.js");
test("control rim optical channels and panel glaze remain independent",()=>{
    const values=[-1,0,25,100];
    for(const g of values) for(const t of values) for(const panel of values) {
        const o=S.normalize({glossStrength:60,textureStrength:45,surfaceOptics:{control:{glossStrength:g,textureStrength:t},panel:{glossStrength:panel}}});
        const a=C.opticalStrength(o,"control","glossStrength",60), b=C.opticalStrength(o,"control","textureStrength",45);
        for(const restricted of [false,true]) for(const hovered of [false,true]) {
            const actual=Tile.profile(140,60,34,a,b,restricted,hovered);
            const expected=Tile.profile(140,60,34,g<0?60:g,t<0?45:t,restricted,hovered);
            assert.deepEqual(plain(actual),plain(expected));
            assert.equal(actual.enabled,!restricted && (a>0||b>0));
        }
        assert.equal(C.opticalStrength(o,"panel","glossStrength",60),panel<0?60:panel);
        assert.equal(C.opticalStrength(o,"widget","glossStrength",60),60);
    }
});
