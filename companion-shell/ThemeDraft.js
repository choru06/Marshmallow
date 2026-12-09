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
    const plan = Catalog.draftPlan(draft, current);
    if (!plan.valid) return null;
    const next = Catalog.startDraft(current);
    Catalog.draftChanges(draft, group => {
        if (!plan.conflicts.includes(group[0]))
            group.forEach(key => { next.values[key] = Catalog.copy(draft.values[key]); });
    }, role => {
        if (!plan.conflicts.includes("surface:" + role))
            next.values.surfaceMaterials[role] = draft.values.surfaceMaterials[role];
    });
    return next;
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
