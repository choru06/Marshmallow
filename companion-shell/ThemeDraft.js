.pragma library
.import "ThemeCatalog.js" as Catalog
.import "SettingsSchema.js" as Schema

// One normalization boundary for hand edits and recipe ingredients. A draft
// can never stage a private setting or a policy outside the appearance keys.
function stage(draft, current, input) {
    if (!Schema.isObject(input)) return null;
    const keys = Object.keys(input);
    if (!keys.length || keys.some(key => !Catalog.appearanceKeys.includes(key))) return null;
    const plan = Catalog.draftPlan(draft, current);
    if (!plan.valid) return null;
    const requested = Schema.normalize(Object.assign({}, Catalog.appearance(current),
        plan.patch, Schema.normalizePatch(input)));
    const patch = {};
    const canonical = Schema.normalizePatch(input);
    Object.keys(canonical).forEach(key => { patch[key] = requested[key]; });
    return Catalog.stageAppearance(draft, current, patch);
}
// Only the conflicting scalar groups / surface roles are abandoned. All
// independent staged edits stay in the workspace, never on disk.
function keepCurrentOnConflicts(draft, current) {
    return Catalog.keepCurrentOnConflicts(draft,current);
}
// History is deliberately small, immutable and appearance-only; a rebase
// starts a new history so old conflict baselines cannot be revived silently.
function pushHistory(stack, draft) {
    return stack.concat([draft]).slice(-20);
}
function record(before, next, current) {
    if (!Catalog.validDraft(next) || !Catalog.validDraft(before)) return false;
    const a = Catalog.draftPlan(before,current), b = Catalog.draftPlan(next,current);
    return a.valid && b.valid && (!Catalog.sameValue(a.patch,b.patch) || !Catalog.sameValue(a.conflicts,b.conflicts));
}


// A shell-session workspace: multiple/recreated editors observe one immutable
// state. Only Config acknowledges the write; a view's lifetime is irrelevant.
function emptySession() { return {draft:null,undo:[],redo:[],applying:null}; }
function beginSession(session,current) {
    if (session.draft || session.applying) return null;
    return Object.assign(emptySession(),{draft:Catalog.startDraft(current)});
}
function recordSession(session,next,current) {
    if (!session.draft || session.applying || !Catalog.validDraft(next)) return null;
    if (!record(session.draft,next,current)) return session;
    return {draft:next,undo:pushHistory(session.undo,session.draft),redo:[],applying:null};
}
function stepSession(session,redo) {
    if (!session.draft || session.applying) return null;
    const stack = redo ? session.redo : session.undo;
    if (!stack.length) return null;
    return {draft:stack[stack.length-1],
        undo:redo ? pushHistory(session.undo,session.draft) : stack.slice(0,-1),
        redo:redo ? stack.slice(0,-1) : pushHistory(session.redo,session.draft),applying:null};
}
function resolveSession(session,current,keepStaged) {
    if (!session.draft || session.applying) return null;
    const next = keepStaged ? Catalog.rebaseDraft(session.draft,current) : keepCurrentOnConflicts(session.draft,current);
    return next ? Object.assign(emptySession(),{draft:next}) : null;
}
function discardSession(session) {
    return session.draft && !session.applying ? emptySession() : null;
}
function prepareSession(session,current) {
    if (!session.draft || session.applying) return null;
    const plan = Catalog.draftPlan(session.draft,current);
    return plan.valid && plan.count && !plan.conflicts.length
        ? Object.assign({},session,{applying:plan.patch}) : null;
}
// Capture a profile from the same conflict-checked plan as Apply, without
// advancing the draft, changing the desktop or retaining private settings.
function profileSnapshot(session,current) {
    const prepared = prepareSession(session,current);
    return prepared ? Schema.profile(Object.assign({},current,prepared.applying)) : null;
}
function settleSession(session,snapshot) {
    if (!session.applying) return session;
    const match = snapshot && Object.keys(session.applying).every(key => Schema.sameValue(session.applying[key],snapshot[key]));
    return match ? emptySession() : Object.assign({},session,{applying:null});
}

// Human-readable review of exactly the groups represented by draftPlan.
// No private values, policy options, or opaque compatibility duplicates.
var groupLabels = {flavour:"색 조합",surfaceRoundness:"둥글기",pressColorMode:"눌림 색",
    material:"기본 재질",opacityPercent:"불투명도",glossStrength:"광택",
    textureStrength:"결",decoration:"장식",decorationStrength:"장식 농도",
    shadowStrength:"그림자",effectLayers:"효과",effectStrength:"효과 농도"};
var roleLabels = {panel:"패널 재질",dock:"독 재질",widget:"위젯 재질",control:"버튼 재질"};
function catalogueLabel(list,id) {
    const entry = list.find(item => item.id === id);
    return entry ? entry.name : String(id);
}
function groupSummary(values,key) {
    if (key === "flavour") {
        const names = {Strawberry:"딸기",Cream:"크림",Mint:"민트",Lavender:"라벤더"};
        const modes = {palette:"팔레트",accent:"강조색 직접",custom:"두 색 직접"};
        return (names[values.flavour] || values.flavour) + " · " + (modes[values.colorMode] || values.colorMode)
            + " · " + (values.customAccent || "기본") + " / " + (values.customTint || "기본");
    }
    if (key === "pressColorMode") return (values.pressColorMode === "auto" ? "자동" : "직접 선택")
        + (values.customPressColor ? " · " + values.customPressColor : "");
    if (key === "material") return catalogueLabel(Catalog.materials,values.material);
    if (key === "decoration") return catalogueLabel(Catalog.decorations,values.decoration);
    if (key === "effectLayers") return values.effectLayers.length
        ? values.effectLayers.map(id => catalogueLabel(Catalog.effects,id)).join(" + ") : "없음";
    if (key === "surfaceRoundness") return values[key] + " px";
    return values[key] + "%";
}
function roleSummary(value) {
    return value === "inherit" ? "전체와 같게" : catalogueLabel(Catalog.materials,value);
}
function review(draft,current) {
    const plan = Catalog.draftPlan(draft,current);
    if (!plan.valid) return [];
    const rows = [];
    Catalog.draftChanges(draft,group => {
        const key = group[0];
        if (!Object.prototype.hasOwnProperty.call(plan.patch,key)) return;
        rows.push({id:key,label:groupLabels[key] || key,before:groupSummary(current,key),
            after:groupSummary(draft.values,key),conflict:plan.conflicts.includes(key)});
    },role => {
        const key = "surface:" + role;
        if (current.surfaceMaterials[role] === draft.values.surfaceMaterials[role]) return;
        rows.push({id:key,label:roleLabels[role],before:roleSummary(current.surfaceMaterials[role]),
            after:roleSummary(draft.values.surfaceMaterials[role]),conflict:plan.conflicts.includes(key)});
    }, (role,channel) => {
        const key = "optic:" + role + ":" + channel;
        const before = current.surfaceOptics[role][channel], after = draft.values.surfaceOptics[role][channel];
        if (before === after) return;
        const describe = n => n < 0 ? "전체와 같게" : n + "%";
        rows.push({id:key,label:roleLabels[role] + " " + (channel === "glossStrength" ? "광택" : "질감"),
            before:describe(before),after:describe(after),conflict:plan.conflicts.includes(key)});
    }, role => {
        const key = "radius:" + role, before = current.surfaceRadii[role], after = draft.values.surfaceRadii[role];
        if (before === after) return;
        const describe = n => n < 0 ? "전체와 같게" : n + " px";
        rows.push({id:key,label:roleLabels[role].replace(" 재질","") + " 둥글기",
            before:describe(before),after:describe(after),conflict:plan.conflicts.includes(key)});
    });
    return rows;
}
function resetGroup(draft,current,id) {
    const row = review(draft,current).find(item => item.id === id);
    if (!row) return null;
    const next = Catalog.stageAppearance(draft,current,{});
    if (id.startsWith("surface:")) {
        const role = id.slice(8);
        next.base.surfaceMaterials[role] = current.surfaceMaterials[role];
        next.values.surfaceMaterials[role] = current.surfaceMaterials[role];
    } else if (id.startsWith("optic:")) {
        const [prefix,role,key] = id.split(":");
        next.base.surfaceOptics[role][key] = current.surfaceOptics[role][key];
        next.values.surfaceOptics[role][key] = current.surfaceOptics[role][key];
    } else if (id.startsWith("radius:")) {
        const role = id.slice(7);
        next.base.surfaceRadii[role] = current.surfaceRadii[role];
        next.values.surfaceRadii[role] = current.surfaceRadii[role];
    } else {
        const group = Catalog.draftGroups().find(keys => keys[0] === id);
        group.forEach(key => {
            next.base[key] = Catalog.copy(current[key]);
            next.values[key] = Catalog.copy(current[key]);
        });
    }
    return next;
}
