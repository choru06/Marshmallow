const test = require("node:test");
const assert = require("node:assert/strict");
const logic = require("./qml_js_loader.js")("TasksLogic.js");

test("progress counts only tasks marked done and tolerates bad input", () => {
    const items = [{done: true}, {done: false}, {done: true}, {done: "yes"}, null, {done: false}, {}];
    const summary = logic.progress(items);
    assert.equal(summary.done, 2);
    assert.equal(summary.total, 7);
    assert.equal(summary.remaining, 5);
    assert.equal(summary.ratio, 2 / 7);
    for (const empty of [[], null, undefined, "tasks", 3]) {
        const none = logic.progress(empty);
        assert.equal(none.total, 0);
        assert.equal(none.ratio, 0);
    }
});

test("progress label reads done/total and what is left", () => {
    assert.equal(logic.progressLabel(logic.progress([{done: true}, {done: true}, {done: true},
        {done: false}, {done: false}, {done: false}, {done: false}])), "3/7 완료 · 남은 4개");
    assert.equal(logic.progressLabel(logic.progress([{done: true}, {done: true}])), "2/2 완료");
    assert.equal(logic.progressLabel(logic.progress([{done: false}])), "0/1 완료 · 남은 1개");
    assert.equal(logic.progressLabel(logic.progress([])), "");
    assert.equal(logic.progressLabel(null), "");
});

test("empty message explains the next step only when nothing is shown", () => {
    assert.equal(logic.emptyMessage(3, 1), "");
    assert.match(logic.emptyMessage(0, 0), /할 일이 없습니다\. .*추가/);
    assert.match(logic.emptyMessage(undefined, 0), /할 일이 없습니다/);
    assert.match(logic.emptyMessage(2, 0), /남은 할 일이 없습니다\. .*전체/);
});

test("row keys map to edit, delete and movement; modifiers are left alone", () => {
    const k = logic.keys;
    assert.equal(logic.rowKeyAction(k.f2, 0), "edit");
    assert.equal(logic.rowKeyAction(k.returnKey, 0), "edit");
    assert.equal(logic.rowKeyAction(k.enter, logic.keypadModifier), "edit");
    assert.equal(logic.rowKeyAction(k.deleteKey, 0), "remove");
    assert.equal(logic.rowKeyAction(k.up, 0), "previous");
    assert.equal(logic.rowKeyAction(k.down, logic.keypadModifier), "next");
    assert.equal(logic.rowKeyAction(k.home, 0), "first");
    assert.equal(logic.rowKeyAction(k.end, 0), "last");
    assert.equal(logic.rowKeyAction(0x20, 0), "", "Space stays with the button");
    assert.equal(logic.rowKeyAction(k.deleteKey, 0x04000000), "", "Ctrl+Delete is not a delete");
    assert.equal(logic.rowKeyAction(k.down, 0x02000000), "", "Shift+Down is not a move");
    assert.equal(logic.rowKeyAction(0x41, 0), "");
});

test("focus movement stays inside the list", () => {
    assert.equal(logic.focusIndex("next", 0, 3), 1);
    assert.equal(logic.focusIndex("next", 2, 3), 2);
    assert.equal(logic.focusIndex("previous", 0, 3), 0);
    assert.equal(logic.focusIndex("previous", 2, 3), 1);
    assert.equal(logic.focusIndex("first", 2, 3), 0);
    assert.equal(logic.focusIndex("last", 0, 3), 2);
    assert.equal(logic.focusIndex("edit", 0, 3), -1);
    assert.equal(logic.focusIndex("next", 0, 0), -1);
    assert.equal(logic.focusIndex("next", 5, 3), -1);
    assert.equal(logic.focusIndex("next", -1, 3), -1);
});


test("task search matches all normalized terms without changing order or text", () => {
    const items = [{id:"a",text:"Blender 캐릭터 리깅",done:false},
        {id:"b",text:"ＢＬＥＮＤＥＲ 렌더링",done:true},
        {id:"c",text:"캐릭터 텍스처",done:false},
        {id:"d",text:"캐릭터 BLENDER 리깅",done:false}];
    const ids = list => Array.from(list, item => item.id);
    assert.deepEqual(ids(logic.searchTasks(items, "리깅 blender")), ["a","d"]);
    assert.deepEqual(ids(logic.searchTasks(items, "ＢＬＥＮＤＥＲ")), ["a","b","d"]);
    assert.deepEqual(ids(logic.searchTasks(items, "캐릭터".normalize("NFD"))), ["a","c","d"]);
    assert.deepEqual(ids(logic.searchTasks(items.filter(item => !item.done), "blender")), ["a","d"]);
    assert.deepEqual(ids(logic.searchTasks(items, "blender 없는 단어")), []);
    assert.equal(logic.searchTasks(items, " \t "), items);
    assert.equal(logic.searchTasks(items, "리깅")[0], items[0]);
    assert.equal(items[1].text, "ＢＬＥＮＤＥＲ 렌더링");
    assert.equal(items[1].done, true);
    assert.deepEqual(ids(logic.searchTasks(null, "blender")), []);
    assert.deepEqual(ids(logic.searchTasks([null,{id:"x",text:7}], "7")), []);
});


test("reordering moves only adjacent IDs while preserving original task records", () => {
    const items = [{id:"a",text:"first",done:false},{id:"b",text:"second",done:true},{id:"c",text:"third",done:false}];
    const ids = list => Array.from(list, item => item.id);
    const moved = logic.moveTask(items,"c",-1,"b");
    assert.deepEqual(ids(moved),["a","c","b"]);
    assert.equal(moved[1],items[2]);
    assert.equal(moved[2],items[1]);
    assert.equal(moved[2].done,true);
    assert.deepEqual(ids(items),["a","b","c"]);
    assert.deepEqual(ids(logic.moveTask(moved,"c",1,"b")),["a","b","c"]);
    assert.equal(logic.moveConfirmed(moved,"c",-1,"b"),true);
    assert.equal(logic.moveConfirmed(items,"c",-1,"b"),false);
    assert.equal(logic.moveConfirmed(moved.filter(item=>item.id!=="b"),"c",-1,"b"),false);
});

test("reordering refuses stale neighbours, missing IDs and out-of-range moves", () => {
    const items = [{id:"a"},{id:"b"},{id:"c"}];
    for (const [id,step,neighbor] of [["a",-1,"b"],["c",1,"b"],["b",2,"c"],["b",0,"c"],
        ["b",1,"a"],["missing",1,"b"],["a",1,"missing"],["a",1,"a"]])
        assert.equal(logic.moveTask(items,id,step,neighbor),null);
    assert.equal(logic.moveTask(null,"a",1,"b"),null);
    assert.equal(logic.moveConfirmed(items,"a",0,"b"),false);
});

test("reopen only the confirmed completed snapshot and preserve order and unrelated edits", () => {
    const items = [{id:"a",text:"렌더",done:true},{id:"b",text:"진행",done:false},{id:"c",text:"검수",done:true}];
    const snapshot = [{id:"a",text:"렌더"},{id:"c",text:"검수"}];
    const edited = [items[0],{id:"b",text:"새 진행",done:false},items[2],{id:"d",text:"추가",done:false}];
    const next = logic.reopenCompleted(edited,snapshot);
    assert.deepEqual(Array.from(next,x=>x.id),["a","b","c","d"]);
    assert.deepEqual(Array.from(next,x=>x.done),[false,false,false,false]);
    assert.equal(next[0].text,"렌더");
    assert.equal(next[1],edited[1]);
    assert.equal(next[3],edited[3]);
    assert.equal(items[0].done,true);
    assert.equal(logic.reopenConfirmed(next,snapshot),true);
    for (const stale of [[],[snapshot[0]],snapshot.slice().reverse(),[{id:"a",text:"다른 내용"},snapshot[1]], [snapshot[0],{id:"missing",text:"검수"}]])
        assert.equal(logic.reopenCompleted(items,stale),null);
    assert.equal(logic.reopenCompleted(items.map(x=>({...x,done:true})),snapshot),null);
    assert.equal(logic.reopenCompleted(items.filter(x=>x.id!=="c"),snapshot),null);
    assert.equal(logic.reopenCompleted(null,snapshot),null);
    assert.equal(logic.reopenConfirmed(items,snapshot),false);
    assert.equal(logic.reopenConfirmed(next.filter(x=>x.id!=="c"),snapshot),false);
    assert.equal(logic.reopenConfirmed(next,[]),false);
    assert.equal(logic.reopenConfirmed(next.map(x=>x.id==="a"?{...x,text:"새 제목"}:x),snapshot),true);
});

test("undo uses surviving neighbours rather than an obsolete numeric position", () => {
    const record = {index:1, beforeId:"a", afterId:"c"};
    const items = (...ids) => ids.map(id => ({id}));
    assert.equal(logic.restoreIndex(items("c","d"),record),0);
    assert.equal(logic.restoreIndex(items("d","a"),record),2);
    assert.equal(logic.restoreIndex(items("x","a","c","d"),record),2);
    assert.equal(logic.restoreIndex(items("c","a","d"),record),0,"following neighbour wins after a reorder");
    assert.equal(logic.restoreIndex(items("x","d"),record),1);
    assert.equal(logic.restoreIndex([],record),0);
    assert.equal(logic.restoreIndex(items("x"),{index:9,beforeId:"a",afterId:"c"}),1);
    assert.equal(logic.restoreIndex(items("x"),{index:-1}),0);
    assert.equal(logic.restoreIndex(items("x"),{}),1);
});

test("task search accepts Hangul initials alongside literal search terms", () => {
    const items = [{id:"a",text:"Blender 캐릭터 리깅",done:false},
        {id:"b",text:"Blender 캐릭터 렌더링",done:true},
        {id:"c",text:"캐릭터 텍스처",done:false},
        {id:"d",text:"모델링 ㅋ",done:false}];
    const ids = query => Array.from(logic.searchTasks(items,query), item => item.id);
    assert.deepEqual(ids("ㅋㄹㅌ"),["a","b","c"]);
    assert.deepEqual(ids("ᄏᄅᄐ"),["a","b","c"]);
    assert.deepEqual(ids("ㄹㄱ blender"),["a"]);
    assert.deepEqual(ids("ㅋㄹㅌ ㅌㅅㅊ"),["c"]);
    assert.deepEqual(ids("ㅋ"),["d"]);
    assert.deepEqual(ids("ㅋㄹㅌ 없는 단어"),[]);
    assert.deepEqual(ids("Blender"),["a","b"]);
    assert.equal(logic.searchTasks(items,"ㄹㄱ")[0],items[0]);
    assert.deepEqual(Array.from(logic.searchTasks(items.filter(x=>!x.done),"ㅋㄹㅌ"),x=>x.id),["a","c"]);
    assert.equal(items[0].text,"Blender 캐릭터 리깅");
});

test("task row actions bind the viewed content and completion, not just an ID", () => {
    const a={id:"a",text:"렌더",done:false}, b={id:"b",text:"검수",done:true};
    const expected=logic.taskActionTarget(a.id,a.text,a.done);
    assert.equal(logic.taskActionItem([b,a], "a", expected, "toggle"),a);
    assert.equal(logic.taskActionItem([b,a], "a", expected, "remove"),a);
    const completed={...a,done:true};
    assert.equal(logic.taskActionItem([b,completed],"a",expected,"toggle"),null);
    assert.equal(logic.taskActionItem([b,completed],"a",expected,"remove"),null);
    assert.equal(logic.taskActionItem([b,completed],"a",expected,"edit"),completed);
    for (const action of ["toggle","remove","edit"]) {
        assert.equal(logic.taskActionItem([b,{...a,text:"교체"}],"a",expected,action),null);
        assert.equal(logic.taskActionItem([b],"a",expected,action),null);
        assert.equal(logic.taskActionItem([a,a],"a",expected,action),null);
        assert.equal(logic.taskActionItem([a],"a",null,action),null);
    }
    assert.equal(logic.taskActionTarget("a","렌더","false"),null);
    assert.equal(logic.taskActionItem([a],"a",undefined,"toggle"),a);
});

test("indexed task search matches direct search, retains original objects and drops replaced snapshots", () => {
    const items = [{id:"a", text:"한글 렌더링"}, {id:"b", text:"캐릭터 모델링"},
        {id:"c", text:"ㄱㄹ literal"}, {id:"d", text:"ＦＵＬＬ Cafe\u0301"}, null, {text:7}];
    const index = logic.buildTaskSearchIndex(items);
    assert.equal(index.items, items);
    for (const query of ["", " ", "ㅎㄱ", "ㅋㄹㅌ ㅁㄷㄹ", "렌더링 ㅎㄱ", "ㄱ", "ㄱㄹ", "full café", "missing"]) {
        const direct = logic.searchTasks(items, query);
        const indexed = logic.searchIndexedTasks(index, query);
        assert.equal(indexed.length, direct.length);
        for (let i=0; i<direct.length; i++) assert.equal(indexed[i], direct[i]);
    }
    const replacement = [{id:"a", text:"다른 항목"}];
    assert.equal(logic.searchIndexedTasks(logic.buildTaskSearchIndex(replacement), "ㅎㄱ").length, 0);
    assert.equal(logic.searchIndexedTasks(null, "ㅎㄱ").length, 0);
});

test("task search index stays lazy on first query and builds only for repeated use", () => {
    const items = [{id:"a", text:"한글 모델링"}, {id:"b", text:"영문"}];
    const index = logic.buildTaskSearchIndex(items);
    assert.equal(logic.searchIndexedTasks(index, ""), items);
    assert.equal(index.queried, false);
    assert.equal(index.records, null);
    assert.equal(logic.searchIndexedTasks(index, "한글")[0], items[0]);
    assert.equal(index.records, null);
    assert.equal(logic.searchIndexedTasks(index, "ㅎㄱ")[0], items[0]);
    assert.equal(index.records.length, 2);
    assert.equal(logic.searchIndexedTasks(index, ""), items);
});
