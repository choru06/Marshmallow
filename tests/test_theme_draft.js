// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load=require("./qml_js_loader"), C=load("ThemeCatalog.js"), S=load("SettingsSchema.js");
const D=load("ThemeDraft.js");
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

test("manual editing normalizes aliases and limits without persisting private state",()=>{
    let draft=C.startDraft(baseline);
    const actions=[{colorMode:"accent",customAccent:"#aabbcc"},{surfaceRadius:34},
        {effectLayers:["prism","sugar","foil"]},{glossStrength:200},{textureStrength:-20},
        {surfaceMaterials:{...baseline.surfaceMaterials,dock:"jelly"}},{pressColorMode:"custom",customPressColor:"#123456"}];
    let direct=baseline;
    for(const patch of actions) {
        draft=D.stage(draft,baseline,patch);
        direct=S.normalize({...direct,...S.normalizePatch(patch)});
        const plan=C.draftPlan(draft,baseline);
        assert.equal(plan.conflicts.length,0);
        assert.deepEqual(plain(S.normalize({...baseline,...plan.patch})),plain(direct));
        assert.equal(Object.hasOwn(plan.patch,"memo"),false);
    }
    assert.equal(D.stage(draft,baseline,{memo:"leak"}),null);
    assert.equal(D.stage(draft,baseline,{glossStrength:10,motionDessert:"mochi"}),null);
    assert.equal(D.stage(draft,baseline,{}),null);
});
test("drop only conflicting role and color groups; keep independent manual edits",()=>{
    let draft=C.startDraft(baseline);
    draft=D.stage(draft,baseline,{colorMode:"accent",customAccent:"#aabbcc"});
    draft=D.stage(draft,baseline,{surfaceMaterials:{...baseline.surfaceMaterials,dock:"jelly"}});
    draft=D.stage(draft,baseline,{glossStrength:20});
    draft=D.stage(draft,baseline,{surfaceRadius:36});
    const current=S.normalize({...baseline,customAccent:"#224466",
        surfaceMaterials:{...baseline.surfaceMaterials,dock:"glass",widget:"pearl"}});
    assert.deepEqual(plain(C.draftPlan(draft,current).conflicts),["flavour","surface:dock"]);
    const clean=D.keepCurrentOnConflicts(draft,current);
    const plan=C.draftPlan(clean,current);
    assert.equal(plan.conflicts.length,0);
    assert.equal(plan.patch.customAccent,undefined);
    assert.equal(plan.patch.surfaceMaterials,undefined);
    assert.equal(plan.patch.surfaceRoundness,36);
    assert.equal(plan.patch.glossStrength,20);
    const applied=S.normalize({...current,...plan.patch});
    assert.equal(applied.surfaceMaterials.widget,"pearl");
    assert.equal(applied.surfaceMaterials.dock,"glass");
    assert.equal(applied.customAccent,"#224466");
});
test("history records effective changes only, retains immutable snapshots, and caps at 20",()=>{
    let draft=C.startDraft(baseline), history=[];
    assert.equal(D.record(draft,D.stage(draft,baseline,{glossStrength:baseline.glossStrength}),baseline),false);
    for(let i=0;i<30;i++){
        const next=D.stage(draft,baseline,{glossStrength:i});
        assert.equal(D.record(draft,next,baseline),true);
        history=D.pushHistory(history,draft);
        draft=next;
    }
    assert.equal(history.length,20);
    assert.equal(history[0].values.glossStrength,9);
    assert.equal(history[19].values.glossStrength,28);
    assert.equal(draft.values.glossStrength,29);
    assert.equal(C.draftPlan(history[19],baseline).patch.glossStrength,28);
});

test("theme undo restores only the durable action's still-matching groups",()=>{
    const next=S.normalize({...baseline,...C.recipePatch("grape-jelly","material",baseline,"dock")});
    const record={before:C.appearance(baseline),after:C.appearance(next)};
    const unrelated=S.normalize({...next,glossStrength:11,surfaceMaterials:{...next.surfaceMaterials,widget:"pearl"}});
    const patch=C.themeUndoPatch(record,unrelated);
    assert.deepEqual(plain(patch),{surfaceMaterials:{panel:"inherit",dock:"paper",widget:"pearl",control:"honey"}});
    assert.equal(C.themeUndoPatch(record,S.normalize({...unrelated,...patch})).surfaceMaterials,undefined);
    assert.deepEqual(plain(C.themeUndoPatch(record,S.normalize({...next,surfaceMaterials:{...next.surfaceMaterials,dock:"glass"}}))),{});
    assert.deepEqual(plain(C.themeUndoPatch(null,next)),{});
    const full=S.normalize({...baseline,...C.recipePatch("custard-pudding","all",baseline)});
    const fullRecord={before:C.appearance(baseline),after:C.appearance(full)};
    const modified=S.normalize({...full,colorMode:"accent",customAccent:"#112233",
        surfaceMaterials:{...full.surfaceMaterials,dock:"glass"}});
    const restored=S.normalize({...modified,...C.themeUndoPatch(fullRecord,modified)});
    assert.equal(restored.colorMode,"accent");
    assert.equal(restored.customAccent,"#112233");
    assert.equal(restored.material,baseline.material);
    assert.equal(restored.surfaceMaterials.dock,"glass");
    assert.equal(restored.surfaceMaterials.widget,"knit");
});

test("shared composition session survives view lifetime, rejects edits during commit, and retains failed drafts",()=>{
    let session=D.beginSession(D.emptySession(),baseline);
    const empty=session;
    session=D.recordSession(session,D.stage(session.draft,baseline,{glossStrength:10}),baseline);
    session=D.recordSession(session,C.stageRecipe(session.draft,baseline,"grape-jelly","material","dock"),baseline);
    assert.equal(session.undo.length,2);
    assert.equal(empty.undo.length,0);
    const reopened=JSON.parse(JSON.stringify(session));
    let prepared=D.prepareSession(reopened,baseline);
    assert.equal(prepared.applying.glossStrength,10);
    assert.equal(prepared.applying.surfaceMaterials.dock,"jelly");
    assert.equal(D.beginSession(prepared,baseline),null);
    assert.equal(D.recordSession(prepared,D.stage(prepared.draft,baseline,{glossStrength:20}),baseline),null);
    assert.equal(D.stepSession(prepared,false),null);
    assert.equal(D.discardSession(prepared),null);
    assert.equal(D.resolveSession(prepared,baseline,true),null);
    assert.equal(D.prepareSession(prepared,baseline),null);
    const failed=D.settleSession(prepared,null);
    assert.deepEqual(plain(failed),plain(reopened));
    assert.deepEqual(plain(D.settleSession(prepared,baseline)),plain(reopened));
    const saved=S.normalize({...baseline,...prepared.applying});
    assert.deepEqual(plain(D.settleSession(prepared,saved)),plain(D.emptySession()));
    const undo=D.stepSession(failed,false);
    assert.equal(C.draftPlan(undo.draft,baseline).patch.surfaceMaterials,undefined);
    assert.equal(C.draftPlan(undo.draft,baseline).patch.glossStrength,10);
    assert.deepEqual(plain(D.stepSession(undo,true).draft),plain(failed.draft));
    assert.equal(Object.hasOwn(prepared.draft.base,"memo"),false);
});
test("review counts agree with plans across all recipes and each row can be removed independently",()=>{
    for(const recipe of C.recipes) {
        const d=C.stageRecipe(C.startDraft(baseline),baseline,recipe.id,"all");
        const rows=D.review(d,baseline),plan=C.draftPlan(d,baseline);
        assert.equal(rows.length,plan.count);
        assert.equal(new Set(rows.map(r=>r.id)).size,rows.length);
        for(const row of rows) {
            assert.equal(typeof row.before,"string");
            assert.equal(typeof row.after,"string");
            assert.equal(row.conflict,false);
            const removed=D.resetGroup(d,baseline,row.id);
            const remaining=D.review(removed,baseline);
            assert.deepEqual(plain(remaining),plain(rows.filter(x=>x.id!==row.id)));
        }
    }
    let draft=D.stage(C.startDraft(baseline),baseline,{glossStrength:10,surfaceRadius:34});
    draft=C.stageRecipe(draft,baseline,"grape-jelly","material","dock");
    const current=S.normalize({...baseline,surfaceMaterials:{...baseline.surfaceMaterials,dock:"glass",widget:"pearl"}});
    const rows=D.review(draft,current);
    assert.equal(rows.find(r=>r.id==="surface:dock").conflict,true);
    const clean=D.resetGroup(draft,current,"surface:dock");
    assert.equal(C.draftPlan(clean,current).conflicts.length,0);
    assert.equal(C.draftPlan(clean,current).patch.surfaceMaterials,undefined);
    assert.equal(C.draftPlan(clean,current).patch.glossStrength,10);
    assert.equal(C.draftPlan(clean,current).patch.surfaceRoundness,34);
    assert.equal(D.resetGroup(clean,current,"memo"),null);
    assert.equal(D.resetGroup(clean,current,"surface:dock"),null);
    assert.equal(D.prepareSession({draft,undo:[],redo:[],applying:null},current),null);
});

test("save a composed profile without applying or mutating the workspace",()=>{
    let session=D.beginSession(D.emptySession(),baseline);
    assert.equal(D.profileSnapshot(session,baseline),null);
    session=D.recordSession(session,D.stage(session.draft,baseline,{glossStrength:17}),baseline);
    session=D.recordSession(session,C.stageRecipe(session.draft,baseline,"grape-jelly","material","dock"),baseline);
    const current=S.normalize({...baseline,surfaceMaterials:{...baseline.surfaceMaterials,widget:"pearl"},
        motionDessert:"jelly",fontChoice:"system",memo:"new private"});
    const before=JSON.stringify(session);
    const saved=D.profileSnapshot(session,current);
    assert.deepEqual(plain(saved),plain(S.profile({...current,...C.draftPlan(session.draft,current).patch})));
    assert.equal(saved.glossStrength,17);
    assert.equal(saved.surfaceMaterials.dock,"jelly");
    assert.equal(saved.surfaceMaterials.widget,"pearl");
    assert.equal(saved.motionDessert,"jelly");
    assert.equal(saved.fontChoice,"system");
    assert.equal(saved.highContrast,true);
    assert.equal(Object.hasOwn(saved,"memo"),false);
    assert.equal(Object.hasOwn(saved,"customProfiles"),false);
    assert.equal(JSON.stringify(session),before);
    assert.equal(current.glossStrength,baseline.glossStrength);
    assert.equal(current.surfaceMaterials.dock,"paper");
    saved.surfaceMaterials.dock="milk";
    assert.equal(session.draft.values.surfaceMaterials.dock,"jelly");
    const conflicting=S.normalize({...current,glossStrength:22});
    assert.equal(D.profileSnapshot(session,conflicting),null);
    assert.equal(D.profileSnapshot(D.prepareSession(session,current),current),null);
    assert.equal(D.profileSnapshot(D.emptySession(),current),null);
    const rebased=D.resolveSession(session,conflicting,true);
    assert.equal(D.profileSnapshot(rebased,conflicting).glossStrength,17);
});
