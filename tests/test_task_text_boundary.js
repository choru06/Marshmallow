// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const load = require("./qml_js_loader.js");
const Schema = load("SettingsSchema.js");
const Logic = load("TasksLogic.js");
const stateSource = fs.readFileSync(path.join(__dirname, "../companion-shell/TasksState.qml"), "utf8");
const widgetSource = fs.readFileSync(path.join(__dirname, "../companion-shell/TasksWidget.qml"), "utf8");

// Run production methods with just the settings, field and IME boundaries
// stubbed. The actual Qt controls and save flow are covered by PlannerWidgets.
function methods(source, state) {
    const starts = [...source.matchAll(/^    function (\w+)\(/gm)];
    const bodies = starts.map(m => {
        const i = m.index, e = source.indexOf("\n", i);
        return source.slice(i, source.slice(i,e).trimEnd().endsWith("}") ? e : source.indexOf("\n    }",i)+6);
    });
    Object.assign(state, new Function("state", "with(state){\n"+bodies.join("\n")+
        "\nreturn {"+starts.map(m=>m[1]).join(",")+"};}")(state));
}
function fixture(initial = []) {
    const theme = {tasks: initial, setOption(key, value) { this.tasks = value; return true; }};
    const tasks = {theme, Schema, Logic, textLimit:160, limit:100, nextSequence:0, writable:true, message:""};
    methods(stateSource, tasks);
    const entry = {text:"", preeditText:"", cursorPosition:0, inputMethodComposing:false, activeFocus:true};
    const events = [];
    const widget = {tasks, entry, submitting:false, editId:"", editOriginal:"", pendingEditText:"",
        pendingAdd:"", submittedDraft:"", submittedBase:"", submissionMessage:"",
        Qt:{inputMethod:{commit(){events.push("commit");}},callLater(){} }};
    widget.widget = widget;
    methods(widgetSource, widget);
    return {theme,tasks,entry,widget,events};
}
test("legacy settings truncate at complete characters and repair malformed units",()=>{
    const rows=Schema.normalizeTasks([
        {id:"a",text:"가".repeat(159)+"🙂",done:true},
        {id:"b",text:"가\uD83D나\uDC00",done:false},
        {id:"c",text:"가".repeat(158)+"🙂",done:false}
    ]);
    assert.equal(rows[0].text,"가".repeat(159));
    assert.equal(rows[0].done,true);
    assert.equal(rows[1].text,"가\uFFFD나\uFFFD");
    assert.equal(rows[2].text,"가".repeat(158)+"🙂");
    assert.equal(JSON.stringify(Schema.normalizeTasks(rows)),JSON.stringify(rows));
});
test("add and rename reject malformed Unicode without touching the queued tasks",()=>{
    const f=fixture([{id:"a",text:"원래",done:true}]);
    const prior=f.theme.tasks;
    for(const bad of ["가".repeat(159)+"\uD83D","가\uDC00나","가".repeat(161)]){
        assert.equal(f.tasks.add(bad),"");
        assert.equal(f.tasks.rename("a","원래",bad),false);
        assert.equal(f.theme.tasks,prior);
    }
});
test("an oversized visible IME draft is rejected before committing or saving",()=>{
    const f=fixture();
    Object.assign(f.entry,{text:"가".repeat(159),cursorPosition:159,preeditText:"🙂",inputMethodComposing:true});
    f.widget.submit();
    assert.equal(f.theme.tasks.length,0);
    assert.equal(f.events.length,0);
    assert.equal(f.entry.preeditText,"🙂");
    assert.equal(f.widget.pendingAdd,"");
    assert.ok(f.tasks.message);
});
test("an oversized IME rename leaves the existing task unchanged",()=>{
    const f=fixture([{id:"a",text:"원래",done:true}]);
    Object.assign(f.widget,{editId:"a",editOriginal:"원래"});
    Object.assign(f.entry,{text:"가".repeat(160),cursorPosition:80,preeditText:"나",inputMethodComposing:true});
    f.widget.submit();
    assert.equal(f.theme.tasks[0].text,"원래");
    assert.equal(f.theme.tasks[0].done,true);
    assert.equal(f.events.length,0);
    assert.equal(f.widget.pendingEditText,"");
});
test("valid boundary input including composition preserves exact characters",()=>{
    const f=fixture();
    Object.assign(f.entry,{text:"가".repeat(158),cursorPosition:158,preeditText:"🙂",inputMethodComposing:true});
    f.widget.submit();
    assert.equal(f.theme.tasks[0].text,"가".repeat(158)+"🙂");
    assert.equal(f.events.length,1);
    assert.ok(f.widget.pendingAdd);
});
test("undo refuses malformed data rather than reporting a repaired task as restored",()=>{
    const f=fixture();
    assert.equal(f.tasks.restore({id:"a",text:"가\uD83D",done:false},0,"",""),false);
    assert.equal(f.theme.tasks.length,0);
});

test("valid undo keeps text and completion at the original position",()=>{
    const f=fixture([{id:"b",text:"다음",done:false}]);
    assert.equal(f.tasks.restore({id:"a",text:"🙂",done:true},0,"","b"),true);
    assert.equal(JSON.stringify(f.theme.tasks),JSON.stringify([{id:"a",text:"🙂",done:true},{id:"b",text:"다음",done:false}]));
});
