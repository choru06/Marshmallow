const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/CaptureHistory.js"), "utf8").replace(/^\.pragma library\s*$/m, "");
const logic = vm.runInNewContext(source + "\n({remember, find, limit, forget, sameTarget})");
function shot(i, folder = "/pictures/Screenshots") {
    const file = "marshmallow-20261205-123456-" + i + ".png";
    return {file, folder, path: folder + "/" + file, url: "file://" + folder + "/" + file};
}
test("recent captures are newest first and bounded", () => {
    let history = [];
    for (let i = 0; i < 20; i++) history = logic.remember(history, shot(i));
    assert.equal(history.length, 8);
    assert.equal(logic.limit, 8);
    assert.deepEqual(Array.from(history, row => row.path), Array.from({length: 8}, (_, i) => shot(19 - i).path));
});
test("same path moves to the front without changing the old list", () => {
    const old = [shot(1), shot(2)];
    const next = logic.remember(old, shot(2));
    assert.deepEqual(Array.from(next, row => row.path), [shot(2).path, shot(1).path]);
    assert.deepEqual(old, [shot(1), shot(2)]);
});
test("same basename in different folders remains distinct", () => {
    const first = shot(1), second = shot(1, "/other/Screenshots");
    const history = logic.remember([first], second);
    assert.equal(logic.find(history, first.path), first);
    assert.equal(logic.find(history, second.path), second);
    assert.equal(logic.find(history, first.file), null);
});
test("unknown, expired or empty selection never becomes the latest capture", () => {
    const history = [shot(1)];
    for (const key of ["", null, undefined, shot(0).path, {}, 1]) assert.equal(logic.find(history, key), null);
    assert.equal(logic.find([], shot(1).path), null);
});
const timed = vm.runInNewContext(source + "\n({capturedAt, relativeTime, countdownNotice})");
const at = (y, mo, d, h, mi, s = 0) => new Date(y, mo - 1, d, h, mi, s);
const FILE = "marshmallow-20261205-123456-a.png";
test("capture time comes from the helper's local file name", () => {
    assert.equal(timed.capturedAt(FILE).getTime(), at(2026, 12, 5, 12, 34, 56).getTime());
    for (const bad of ["", null, 3, "shot.png", "marshmallow-20261305-123456-a.png",
                       "marshmallow-20260230-123456-a.png", "marshmallow-20261205-246000-a.png"])
        assert.equal(timed.capturedAt(bad), null, String(bad));
});
test("relative capture time follows the shared clock", () => {
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 12, 34, 56)), "방금");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 12, 35, 40)), "방금");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 12, 35, 56)), "1분 전");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 12, 40, 0)), "5분 전");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 13, 34, 0)), "59분 전");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 14, 40, 0)), "2시간 전");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 6, 12, 34, 0)), "23시간 전");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 6, 12, 35, 0)), "12월 5일 12:34");
});
test("relative capture time never claims a future or unknown age", () => {
    // A minute clock that has not ticked yet, or a clock moved back.
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 12, 34, 0)), "방금");
    assert.equal(timed.relativeTime(FILE, at(2026, 12, 5, 11, 0, 0)), "12월 5일 12:34");
    assert.equal(timed.relativeTime(FILE, null), "12월 5일 12:34");
    assert.equal(timed.relativeTime(FILE, new Date(NaN)), "12월 5일 12:34");
    assert.equal(timed.relativeTime("other.png", at(2026, 12, 5, 12, 40, 0)), "");
    assert.equal(timed.relativeTime("marshmallow-20260105-090502-a.png", at(2026, 12, 5, 12, 40, 0)), "1월 5일 09:05");
});
test("countdown is announced at the start, every ten seconds and the last five", () => {
    assert.equal(timed.countdownNotice(17, 17), "17초 뒤 캡처합니다.");
    for (const s of [16, 15, 11, 9, 6]) assert.equal(timed.countdownNotice(s, 17), "", String(s));
    for (const s of [10, 5, 4, 3, 2, 1]) assert.equal(timed.countdownNotice(s, 17), s + "초 뒤 캡처합니다.");
    assert.equal(timed.countdownNotice(60, 60), "60초 뒤 캡처합니다.");
    for (const s of [0, -1, 2.5, NaN]) assert.equal(timed.countdownNotice(s, 5), "", String(s));
});


test("forgetting one capture preserves other paths, files and list identity on a no-op", () => {
    const first = shot(1), second = shot(1, "/other/Screenshots"), third = shot(3);
    const history = [first,second,third];
    assert.deepEqual(Array.from(logic.forget(history,second.path)),[first,third]);
    assert.deepEqual(Array.from(logic.forget(history,first.path)),[second,third]);
    assert.equal(logic.forget(history,"missing"),history);
    assert.equal(logic.forget(history,null),history);
    assert.equal(logic.forget(history,first.file),history);
    assert.equal(history.length,3);
});
test("result action targets must still be the exact selected record", () => {
    const first=shot(1), second=shot(2), samePath=shot(1);
    assert.equal(logic.sameTarget([first],first,first),true);
    assert.equal(logic.sameTarget([second,first],first,first),true);
    assert.equal(logic.sameTarget([second,first],second,first),false);
    assert.equal(logic.sameTarget([samePath],samePath,first),false);
    assert.equal(logic.sameTarget([second],first,first),false);
    assert.equal(logic.sameTarget([],null,null),false);
});

const mark = vm.runInNewContext(source + "\n({validMarkPreview, markRect, dragMark})");
const preview={width:800,height:400,png:"iVBORw0KGgo=",token:"a".repeat(64)};
const plain=x=>JSON.parse(JSON.stringify(x));
test("mark preview bounds and token",()=>{
    assert.equal(mark.validMarkPreview(preview),true);
    for(const value of [null,{...preview,width:0},{...preview,width:50000,height:50000},{...preview,token:"a"},{...preview,png:"https://example.org"},{...preview,png:"iVBORw0KGgo=\n"}])
        assert.equal(mark.validMarkPreview(value),false);
});
test("pixel rectangle is half-open and validates keyboard input",()=>{
    assert.deepEqual(plain(mark.markRect(["0","0","800","400"],preview)),{left:0,top:0,right:800,bottom:400});
    for(const values of [["0","0","0","1"],["0","0","801","400"],["00","0","1","1"],["0","-1","1","1"],["0","0","1.5","2"],["0","0","1","1\n"]])
        assert.equal(mark.markRect(values,preview),null);
});
test("drag reverses, clips and rounds outward at fractional pixels",()=>{
    assert.deepEqual(plain(mark.dragMark(200,100,0,0,200,100,preview)),["0","0","800","400"]);
    assert.deepEqual(plain(mark.dragMark(10.1,10.1,20.1,20.1,200,100,preview)),["40","40","81","81"]);
    assert.deepEqual(plain(mark.dragMark(-20,-20,300,200,200,100,preview)),["0","0","800","400"]);
    assert.equal(mark.dragMark(20,20,20,30,200,100,preview),null);
    assert.equal(mark.dragMark(0,0,20,30,0,100,preview),null);
});

const undo = vm.runInNewContext(source + "\n({forgetSnapshot, restoreForgotten})");
test("undo restores only the exact prior order, including the last remaining record", () => {
    const first=shot(1), second=shot(2), third=shot(3);
    const before=[first,second,third], snapshot=undo.forgetSnapshot(before,second.path,1000);
    assert.deepEqual(Array.from(snapshot.after),[first,third]);
    assert.equal(snapshot.path,second.path);
    assert.equal(undo.restoreForgotten(snapshot.after,snapshot,1000),before);
    assert.equal(undo.restoreForgotten(snapshot.after,snapshot,30999),before);
    const last=undo.forgetSnapshot([first],first.path,1000);
    assert.equal(last.after.length,0);
    assert.equal(undo.restoreForgotten(last.after,last,1001)[0],first);
    assert.equal(undo.forgetSnapshot(before,"absent",1000),null);
    assert.equal(undo.forgetSnapshot(before,second.path,NaN),null);
});
test("undo never overwrites a changed or reordered history, and expires across clock changes", () => {
    const first=shot(1),second=shot(2),third=shot(3);
    const snapshot=undo.forgetSnapshot([first,second,third],second.path,1000);
    for (const history of [[third,first],[first,shot(3)],[first],[shot(4),first,third],[]])
        assert.equal(undo.restoreForgotten(history,snapshot,1001),null);
    for (const now of [999,31000,Infinity,NaN])
        assert.equal(undo.restoreForgotten(snapshot.after,snapshot,now),null);
    assert.equal(undo.restoreForgotten(snapshot.after,null,1001),null);
});

test("mark drag owns preview lease, kind and exact painted plane",()=>{
    const H=vm.runInNewContext(source+"\n({sameMarkDrag})");
    const owner={}, preview={width:800,height:400}, plane=[200,100,10,20,210,20,10,120];
    const snapshot={owner,preview,kind:"redact",plane:plane.slice()};
    assert.equal(H.sameMarkDrag(snapshot,owner,preview,"redact",plane),true);
    for (let i=0;i<plane.length;i++) {
        for (const delta of [-100,-1,0.01,1,100,NaN,Infinity]) {
            const changed=plane.slice(); changed[i]+=delta;
            assert.equal(H.sameMarkDrag(snapshot,owner,preview,"redact",changed),false);
        }
    }
    assert.equal(H.sameMarkDrag(snapshot,{},preview,"redact",plane),false);
    assert.equal(H.sameMarkDrag(snapshot,owner,{...preview},"redact",plane),false);
    assert.equal(H.sameMarkDrag(snapshot,owner,preview,"outline",plane),false);
    assert.equal(H.sameMarkDrag(null,owner,preview,"redact",plane),false);
});
