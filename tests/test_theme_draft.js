// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load=require("./qml_js_loader"), C=load("ThemeCatalog.js"), S=load("SettingsSchema.js");
const plain=v=>JSON.parse(JSON.stringify(v));
const baseline=S.normalize({material:"porcelain",surfaceMaterials:{panel:"inherit",dock:"paper",widget:"knit",control:"honey"},
    colorMode:"custom",customAccent:"#426B80",customTint:"#D7D4EA",motionDessert:"mochi",highContrast:true,
    reducedMotion:true,memo:"private"});
test("every recipe scope and role stages the same patch as direct application",()=>{
    for(const recipe of C.recipes) {
        const targets=plain(C.recipeScopes).map(scope=>[scope.id,"global"]).concat(plain(C.surfaceRoles).map(role=>["material",role]));
        for(const [scope,role] of targets) {
            const original=C.startDraft(baseline), snap=JSON.stringify(original);
            const next=C.stageRecipe(original,baseline,recipe.id,scope,role);
            const plan=C.draftPlan(next,baseline);
            assert.equal(plan.valid,true); assert.equal(plan.conflicts.length,0);
            const direct=S.normalize({...baseline,...C.recipePatch(recipe.id,scope,baseline,role)});
            assert.deepEqual(plain(S.normalize({...baseline,...plan.patch})),plain(direct),recipe.id+"/"+scope+"/"+role);
            assert.equal(JSON.stringify(original),snap);
            assert.equal(Object.hasOwn(next.base,"memo"),false);
            assert.equal(Object.hasOwn(plan.patch,"motionDessert"),false);
        }
    }
    assert.equal(C.stageRecipe(C.startDraft(baseline),baseline,"unknown","all"),null);
    assert.equal(C.draftPlan(null,baseline).valid,false);
});
test("multi-recipe order commutes for independent axes; single-role edits do not overwrite other roles",()=>{
    for(const color of C.recipes) for(const material of C.recipes) {
        let a=C.startDraft(baseline),b=C.startDraft(baseline);
        a=C.stageRecipe(a,baseline,color.id,"color"); a=C.stageRecipe(a,baseline,material.id,"material","dock");
        b=C.stageRecipe(b,baseline,material.id,"material","dock"); b=C.stageRecipe(b,baseline,color.id,"color");
        assert.deepEqual(plain(C.draftPlan(a,baseline).patch),plain(C.draftPlan(b,baseline).patch));
    }
    let d=C.startDraft(baseline);
    d=C.stageRecipe(d,baseline,"grape-jelly","material","dock");
    const current=S.normalize({...baseline,surfaceMaterials:{...baseline.surfaceMaterials,widget:"pearl"},fontChoice:"system"});
    const plan=C.draftPlan(d,current);
    assert.equal(plan.conflicts.length,0);
    assert.deepEqual(plain(plan.patch.surfaceMaterials),{panel:"inherit",dock:"jelly",widget:"pearl",control:"honey"});
    d=C.stageRecipe(d,current,"custard-pudding","material","panel");
    assert.deepEqual(plain(C.draftPlan(d,current).patch.surfaceMaterials),{panel:"pudding",dock:"jelly",widget:"pearl",control:"honey"});
});
test("conflict checks use first touched baselines; explicit rebase preserves staged and newest untouched values",()=>{
    let d=C.startDraft(baseline);
    d=C.stageRecipe(d,baseline,"grape-jelly","material","dock");
    const changed=S.normalize({...baseline,surfaceMaterials:{...baseline.surfaceMaterials,dock:"glass",widget:"pearl"}});
    assert.deepEqual(plain(C.draftPlan(d,changed).conflicts),["surface:dock"]);
    d=C.stageRecipe(d,changed,"custard-pudding","shape");
    assert.deepEqual(plain(C.draftPlan(d,changed).conflicts),["surface:dock"]);
    const rebased=C.rebaseDraft(d,changed);
    const plan=C.draftPlan(rebased,changed);
    assert.equal(plan.conflicts.length,0);
    assert.equal(plan.patch.surfaceMaterials.dock,"jelly");
    assert.equal(plan.patch.surfaceMaterials.widget,"pearl");
    const applied=S.normalize({...changed,...plan.patch});
    assert.equal(C.draftPlan(rebased,applied).count,0);
    assert.equal(applied.highContrast,true); assert.equal(applied.reducedMotion,true);
    assert.equal(applied.memo,"private"); assert.equal(applied.motionDessert,"mochi");
});
