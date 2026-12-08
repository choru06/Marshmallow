// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const launcher = fs.readFileSync(path.join(__dirname, "../companion-shell/Launcher.qml"), "utf8");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/LauncherLogic.js"), "utf8");

// Run the production search action block and its dependency-free helpers.
// Model Qt's live state at action creation and again at activation.
const start = launcher.indexOf("        const minutes = /");
const end = launcher.indexOf('        offer(["바탕 화면 카드"', start);
assert.ok(start >= 0 && end > start);
const names = ["timerHasSession", "timerSearchAction"];
const functions = names.map(name => {
    const at = source.indexOf("function " + name + "(");
    return at < 0 ? "" : source.slice(at, source.indexOf("\n}", at) + 2);
});
const Logic = new Function(functions.join("\n") + "\nreturn {"
    + names.filter((_, i) => functions[i]).join(",") + "};")();
const actions = new Function("s", "theme", "typed", "Logic", `
    const found = [];
    const add = (exact, label, hint, symbol, run) => found.push({exact,label,hint,symbol,run});
    const change = (words, label, hint, symbol, run) => { if (words.includes(typed)) add(true,label,hint,symbol,run); };
    ${launcher.slice(start,end)}
    return found;
`);
function fixture() {
    const writes = [], targets = [], scene = {page:"apps", refuse:false,
        shellTimer:{active:false,running:false,paused:false,finished:false,
            start(n) {writes.push(["timer",n]);return true;},
            startFocus(){writes.push(["focus"]);return true;},
            startBreak(){writes.push(["break"]);return true;}},
        openPage(page){if(this.refuse)return false;this.page=page;return true;},
        focusSetting(name){targets.push(name);}
    };
    const theme = {focusMinutes:25,breakMinutes:5,shellNotifications:true};
    return {scene,writes,targets,search: text => actions(scene,theme,text,Logic)};
}
test("idle timer commands start their requested duration or kind", () => {
    for (const [query,expected] of [["10m",["timer",10]],["타이머",["timer",5]],["집중",["focus"]],["휴식",["break"]]]) {
        const f=fixture(), a=f.search(query)[0];
        assert.ok(a.exact); assert.ok(a.label.includes("시작"));
        a.run(); assert.deepEqual(f.writes,[expected]); assert.equal(f.scene.page,"");
    }
});
test("running, paused and unacknowledged completion are navigation, not replacement", () => {
    for (const status of ["running","paused","finished"]) for (const query of ["10m","집중","휴식"]) {
        const f=fixture(); f.scene.shellTimer[status]=true;
        const a=f.search(query)[0];
        assert.equal(a.label,"현재 타이머 보기");
        a.run(); assert.deepEqual(f.writes,[]); assert.equal(f.scene.page,"controls");
        assert.deepEqual(f.targets,["timerCurrent"]);
    }
});
test("a stale start row cannot replace a timer started on another screen", () => {
    const f=fixture(), a=f.search("10m")[0];
    f.scene.shellTimer.active=true;
    a.run(); assert.deepEqual(f.writes,[]); assert.equal(f.scene.page,"controls");
});
test("a stale view row never starts a new timer after another screen clears it", () => {
    const f=fixture(); f.scene.shellTimer.finished=true;
    const a=f.search("집중")[0]; f.scene.shellTimer.finished=false;
    a.run(); assert.deepEqual(f.writes,[]); assert.equal(f.scene.page,"controls");
});
test("refused navigation preserves the launcher and leaves the timer alone", () => {
    const f=fixture(); f.scene.shellTimer.running=true; f.scene.refuse=true;
    f.search("휴식")[0].run(); assert.deepEqual(f.writes,[]); assert.deepEqual(f.targets,[]);
    assert.equal(f.scene.page,"apps");
});
test("a refused start does not close the launcher", () => {
    const f=fixture(); f.scene.shellTimer.start=()=>false;
    f.search("10m")[0].run(); assert.equal(f.scene.page,"apps");
});


test("quiet-mode words never start or replace a focus timer", () => {
    for (const query of ["방해 금지", "방해금지", "dnd", "do not disturb", "알림 일시 중지"]) {
        const f = fixture();
        assert.equal(f.search(query).length, 0);
        f.scene.shellTimer.running = true;
        assert.equal(f.search(query).length, 0);
        assert.deepEqual(f.writes, []);
    }
});
