// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Qt = { Key_Return: 1, Key_Enter: 2, Key_Select: 3, Key_Space: 4,
    Key_Left: 5, KeypadModifier: 1 << 20, NoModifier: 0 };
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/mallow-kit/SemanticKeys.js"), "utf8").replace(/^\.pragma library\s*/m, "");
const K = new Function("Qt", source + "\nreturn {activation,press,release,searchPress};")(Qt);
test("semantic activation matches every key/modifier/enabled/repeat combination", () => {
    let cases = 0;
    for (const key of [Qt.Key_Return,Qt.Key_Enter,Qt.Key_Select,Qt.Key_Space,Qt.Key_Left,999])
    for (const modifiers of [0,Qt.KeypadModifier,1,2,3,Qt.KeypadModifier|1])
    for (const enabled of [true,false]) for (const isAutoRepeat of [true,false]) {
        const event={key,modifiers,isAutoRepeat,accepted:false};
        let count=0;
        const recognized=key<=3 && (modifiers===0 || modifiers===Qt.KeypadModifier);
        assert.equal(K.press(event,enabled,()=>count++),recognized);
        assert.equal(event.accepted,recognized);
        assert.equal(count,recognized&&enabled&&!isAutoRepeat?1:0);
        event.accepted=false;
        assert.equal(K.release(event),recognized);
        assert.equal(event.accepted,recognized);
        cases++;
    }
    assert.equal(cases,144);
});
test("text entry keeps IME and native Enter while Select and repeats are explicit", () => {
    let cases=0;
    for (const key of [Qt.Key_Return,Qt.Key_Enter,Qt.Key_Select,Qt.Key_Space,Qt.Key_Left])
    for (const modifiers of [0,Qt.KeypadModifier,1,Qt.KeypadModifier|2])
    for (const composing of [true,false]) for (const isAutoRepeat of [true,false]) {
        const event={key,modifiers,isAutoRepeat,accepted:false};
        let count=0;
        const eligible=!composing && key<=3 && (modifiers===0||modifiers===Qt.KeypadModifier);
        const expected=eligible && (isAutoRepeat||key===Qt.Key_Select);
        assert.equal(K.searchPress(event,composing,()=>count++),expected);
        assert.equal(event.accepted,expected);
        assert.equal(count,eligible&&key===Qt.Key_Select&&!isAutoRepeat?1:0);
        cases++;
    }
    assert.equal(cases,80);
});
test("a held activation is not repeated after moving to a different control", () => {
    let first=0,second=0;
    K.press({key:Qt.Key_Return,modifiers:0,isAutoRepeat:false},true,()=>first++);
    for(let i=0;i<100;i++)
        K.press({key:Qt.Key_Return,modifiers:0,isAutoRepeat:true},true,()=>second++);
    K.release({key:Qt.Key_Return,modifiers:0});
    assert.equal(first,1); assert.equal(second,0);
});
