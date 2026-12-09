// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const read=name=>fs.readFileSync(path.join(__dirname,"qml",name),"utf8");
test("habit fixture exposes queued goals in editingOptions and the saving predicate",()=>{
    const source=read("tst_widgets.qml");
    assert.match(source,/property int queuedHabitGoal: -1/);
    const goal=source.match(/habitTitle: habitTitle, habitGoal: ([^,]+),/)[1];
    const saving=source.match(/readonly property bool optionsSaving: (.*)/)[1];
    const scope={habitGoal:8,queuedHabitGoal:4,queuedHabitCount:-1,queuedDdayDate:null};
    const evaluate=expr=>new Function("s","with(s){return "+expr+"}")(scope);
    assert.equal(evaluate(goal),4);assert.equal(evaluate(saving),true);
    scope.queuedHabitGoal=-1;
    assert.equal(evaluate(goal),8);assert.equal(evaluate(saving),false);
});
test("notification fixture exposes live transient flag and its signal through the double",()=>{
    const source=read("tst_notify_center.qml");
    assert.match(source,/property bool transientValue: false/);
    assert.match(source,/signal transientChanged\(\)/);
    assert.match(source,/onTransientValueChanged: transientChanged\(\)/);
    assert.match(source,/if \(key === "transient"\) return target\.transientValue;/);
    assert.doesNotMatch(source,/property bool transient\b/);
});
test("notifications fixture keeps the reserved name out of identifiers",()=>{
    const source=read("tst_notifications.qml");
    assert.doesNotMatch(source,/property bool transient\b/);
    assert.match(source,/get \["transient"\]\(\)/);
    assert.doesNotMatch(source,/get transient\(\)/);
});
test("settings fixture resets the writable history owner, not a read-only projection",()=>{
    const source=read("tst_settings_migration.qml");
    assert.doesNotMatch(source,/config\.themeUndoOptions\s*=(?!=)/);
    assert.match(source,/config\.clearThemeUndo\(\)/);
});
