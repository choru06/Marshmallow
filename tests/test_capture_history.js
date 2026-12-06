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
