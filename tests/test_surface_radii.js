// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const {test}=require("node:test");
const load=require("./qml_js_loader");
const C=load("ThemeCatalog.js"), S=load("SettingsSchema.js"), D=load("ThemeDraft.js");
const plain=x=>JSON.parse(JSON.stringify(x));
const baseline=S.normalize({surfaceRoundness:24,material:"porcelain",surfaceMaterials:{panel:"glass",control:"jelly"}});
const edit=(o,role,value)=>S.normalize({...o,surfaceRadii:{...o.surfaceRadii,[role]:value}});
test("role radius inherits each existing geometry and bounds untrusted inputs",()=>{
    assert.deepEqual(plain(baseline.surfaceRadii),plain(C.inheritedRadii()));
    for(const role of C.surfaceRoles) {
        for(const v of [null,NaN,Infinity,-3,-1,0,8,12.6,24,40,900,"20",{}]) {
            const o=S.normalize({...baseline,surfaceRadii:{[role]:v,unknown:32}});
            const expected=typeof v==="number"&&Number.isFinite(v)&&v>=0?Math.round(Math.max(8,Math.min(40,v))):-1;
            assert.equal(o.surfaceRadii[role],expected);
            for(const fallback of [0,12,16,24,36,48])
                assert.equal(C.roleRadius(o,role,fallback),expected===-1?fallback:expected);
            for(const other of C.surfaceRoles.filter(x=>x!==role))
                assert.equal(C.roleRadius(o,other,24),24);
            assert.equal(C.roleRadius(o,"unknown",12),12);
            assert.equal(Object.keys(o.surfaceRadii).length,4);
        }
    }
});
test("role shape changes commute, conflict only on the edited role and support profile undo",()=>{
    for(const role of C.surfaceRoles)for(const other of C.surfaceRoles.filter(x=>x!==role)){
        const local=edit(baseline,role,8), remote=edit(baseline,other,40);
        const draft=D.stage(C.startDraft(baseline),baseline,{surfaceRadii:local.surfaceRadii});
        const plan=C.draftPlan(draft,remote);
        assert.equal(plan.valid,true);
        assert.equal(plan.count,1);
        assert.equal(plan.conflicts.length,0);
        assert.equal(plan.patch.surfaceRadii[role],8);
        assert.equal(plan.patch.surfaceRadii[other],40);
        const conflict=edit(remote,role,18), id="radius:"+role;
        assert.deepEqual(plain(C.draftPlan(draft,conflict).conflicts),[id]);
        assert.equal(D.review(draft,conflict)[0].id,id);
        assert.equal(C.draftPlan(D.resetGroup(draft,conflict,id),conflict).count,0);
        assert.equal(C.draftPlan(C.keepCurrentOnConflicts(draft,conflict),conflict).count,0);
        assert.equal(C.draftPlan(C.rebaseDraft(draft,conflict),conflict).conflicts.length,0);
        const applied=S.normalize({...remote,...plan.patch}), later=edit(applied,other,10);
        for(const patch of [C.themeUndoPatch({before:C.appearance(remote),after:C.appearance(applied)},later),
            S.profileUndoPatch(remote,applied,later)]) {
            assert.equal(patch.surfaceRadii[role],-1);
            assert.equal(patch.surfaceRadii[other],10);
        }
        assert.deepEqual(plain(applied.surfaceMaterials),plain(baseline.surfaceMaterials));
        assert.deepEqual(plain(applied.surfaceOptics),plain(baseline.surfaceOptics));
    }
});
test("whole recipe resets role shape; independent partial shape and legacy profiles preserve it",()=>{
    const current=edit(baseline,"dock",8);
    for(const recipe of C.recipes) {
        for(const scope of C.recipeScopes.filter(s=>s.id!=="all"))
            assert.equal(Object.hasOwn(C.recipePatch(recipe.id,scope.id,current),"surfaceRadii"),false);
        assert.deepEqual(plain(C.recipePatch(recipe.id,"all").surfaceRadii),plain(C.inheritedRadii()));
        assert.equal(C.matchRecipe(S.normalize({...recipe.settings,surfaceRadii:current.surfaceRadii})),"");
    }
    const exported=S.exportProfile(current);
    assert.deepEqual(plain(S.importProfile(exported).surfaceRadii),plain(current.surfaceRadii));
    const wrap=v=>JSON.stringify({format:"marshmallow-customization",version:1,settings:v});
    assert.equal(Object.hasOwn(S.importProfile(wrap({surfaceRoundness:18})),"surfaceRadii"),false);
    for(const v of [{},{dock:8},null,[],{...current.surfaceRadii,dock:0},{...current.surfaceRadii,unknown:20}])
        assert.throws(()=>S.importProfile(wrap({surfaceRadii:v})));
});
