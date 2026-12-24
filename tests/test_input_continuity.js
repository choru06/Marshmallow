// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
function load(file, names, Qt) {
    const source = fs.readFileSync(path.join(__dirname, "..", file), "utf8").replace(/^\.pragma library\s*$/m, "");
    return new Function("Qt", source + "\nreturn {" + names.join(",") + "};")(Qt);
}
const nav = load("companion-shell/ShortcutsNavigation.js", ["target"]);
const geo = load("companion-shell/FocusGeometry.js", ["focusPath"]);
const check = load("companion-shell/InputCheckLogic.js", ["wheelDirections", "penPressure"]);
const Qt = {Key_Return:1, Key_Enter:2, Key_Select:3, KeypadModifier:4, NoModifier:0};
const activation = load("companion-shell/mallow-kit/SemanticKeys.js", ["buttonPress", "buttonRelease"], Qt);
test("page navigation retains the slot or clamps into the last short page, including RTL", () => {
    let cases = 0;
    for (let count=1;count<=64;count++) for (let size=1;size<=12;size++)
    for (let index=0;index<count;index++) for (const [move, direction] of [["page-up",-1],["page-down",1]]) {
        const pages = [];
        for (let first=0;first<count;first+=size) pages.push(Array.from({length:Math.min(size,count-first)},(_,j)=>first+j));
        const from = pages.findIndex(page=>page.includes(index));
        const to = pages[from+direction];
        const expected = to ? to[Math.min(pages[from].indexOf(index),to.length-1)] : -1;
        for (const rtl of [false,true]) {
            assert.equal(nav.target(move,index,count,size,3,rtl), expected);
            cases++;
        }
    }
    assert.equal(cases,99840);
});
test("only the focus ancestry inside the active canvas is observed", () => {
    const canvas={}, a={parent:canvas}, b={parent:a}, c={parent:b}, foreign={parent:{}};
    assert.deepEqual(geo.focusPath(c,canvas),[c,b,a]);
    for (const item of [null,canvas,foreign]) assert.deepEqual(geo.focusPath(item,canvas),[]);
    assert.deepEqual(geo.focusPath(c,null),[]);
    b.parent=foreign;
    assert.deepEqual(geo.focusPath(c,canvas),[]);
});
test("precision pixel wheel channel wins independently on each axis", () => {
    assert.deepEqual(check.wheelDirections(120,120,-1,0),["wheel-up","wheel-right"]);
    assert.deepEqual(check.wheelDirections(120,120,0,-1),["wheel-down","wheel-left"]);
    assert.deepEqual(check.wheelDirections(120,120,0,0),["wheel-up","wheel-left"]);
    assert.deepEqual(check.wheelDirections(0,0,0,0),[]);
    assert.deepEqual(check.wheelDirections(NaN,0,1,1),[]);
});
test("live pen pressure never fabricates invalid values", () => {
    for(let i=0;i<=1000;i++) assert.equal(check.penPressure(i/1000),Math.round(i/1000*100));
    for(const invalid of [-1,1.001,NaN,Infinity,undefined,null,"0.5"]) assert.equal(check.penPressure(invalid),null);
});
test("semantic Select, Return and Enter share one-shot activation and consume release", () => {
    for(const key of [Qt.Key_Return,Qt.Key_Enter,Qt.Key_Select,999])
    for(const mods of [0,4,8]) for(const enabled of [true,false]) for(const repeat of [true,false]) {
        let clicks=0;
        const event={key,modifiers:mods,isAutoRepeat:repeat,accepted:false};
        const recognized=key!==999&&mods!==8;
        const guarded=key!==999;
        assert.equal(activation.buttonPress(event,enabled,()=>clicks++),guarded);
        assert.equal(event.accepted,guarded);
        assert.equal(clicks,recognized&&enabled&&!repeat?1:0);
        event.accepted=false;
        assert.equal(activation.buttonRelease(event),guarded);
        assert.equal(event.accepted,guarded);
        assert.equal(clicks,recognized&&enabled&&!repeat?1:0);
    }
});
