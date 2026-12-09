// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const candy = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/DockCandy.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), candy);
const plain = value => JSON.parse(JSON.stringify(value));

test("dock markers distinguish launch, foreground and multiple windows without color", () => {
    for (const [count, front, pending, width, multi, outline, opacity] of [
        [0,false,false,4,false,false,0], [0,true,true,8,false,true,1],
        [1,false,false,14,false,false,1], [1,true,true,22,false,false,1],
        [2,false,false,6,true,false,1], [2,true,false,16,true,false,1],
        [99,true,true,16,true,false,1]]) {
        assert.deepEqual(plain(candy.marker(count,front,pending)), {width,multi,outline,opacity});
    }
});

test("sugar bead separation stays centered at every interrupted split pose", () => {
    for (const width of [4, 6, 8, 14, 16, 22, 27.5]) {
        for (let i = -20; i <= 120; i++) {
            const p = candy.splitPose(width, i / 100);
            const progress = Math.max(0, Math.min(1, i / 100));
            assert.equal(p.progress, progress);
            assert.ok(Math.abs((p.secondary - p.dotWidth / 2) - (p.primary + width / 2) - 4 * progress) < 1e-9);
            assert.ok(Math.abs(p.primary - width / 2 + p.secondary + p.dotWidth / 2) < 1e-9);
            assert.ok(p.dotWidth >= 0 && p.dotWidth <= 6);
        }
        assert.equal(candy.splitPose(width, 1).primary, candy.primaryOffset(true));
        assert.equal(candy.splitPose(width, 1).secondary, candy.secondaryOffset(width));
        assert.equal(candy.splitPose(width, 0).primary, candy.primaryOffset(false));
    }
    assert.deepEqual(plain(candy.splitPose(NaN, Infinity)), {progress:0, primary:0, secondary:0, dotWidth:0});
});

test("hover rise and scale stay inside compact and wide resting icon slots", () => {
    for (const size of [44, 46, 48, 56, 64, 80]) {
        for (const presence of [0, 0.1, 0.5, 1, 1.5, -1]) {
            const p = candy.hoverPose(presence,size,size,44);
            assert.ok(p.lift >= 0 && p.lift <= 3);
            assert.ok(p.scale >= 1 && p.scale <= 1.06);
            assert.ok(p.lift + 22 * p.scale <= size / 2 + 1e-9);
            if (presence <= 0 || size === 44) assert.deepEqual(plain(p), {lift:0,scale:1});
        }
    }
    assert.deepEqual(plain(candy.hoverPose(1,0,48,44)), {lift:0,scale:1});
    assert.deepEqual(plain(candy.hoverPose(NaN,48,48,44)), {lift:0,scale:1});
    assert.ok(candy.hoverPose(1,56,56,44).lift > candy.hoverPose(1,48,48,44).lift);
});

test("multi-window marker group stays centered with a four pixel gap", () => {
    for (const width of [6, 8, 14, 16, 22]) {
        const left = candy.primaryOffset(true);
        const right = candy.secondaryOffset(width);
        assert.equal(right - 3 - (left + width / 2), 4);
        assert.equal(left - width / 2 + right + 3, 0);
        assert.ok(right + 3 <= 24);
    }
    assert.equal(candy.primaryOffset(false),0);
});

test("live preview remains active for exactly the visible horizontal intersection",()=>{
    for(const width of [1,24,80,168]) for(const viewport of [0,1,48,168,360])
    for(let x=-200;x<=400;x++) {
        const expected=viewport>0&&x<viewport&&x+width>0;
        assert.equal(candy.previewVisible(x,width,0,viewport),expected);
        assert.equal(candy.previewVisible(x+1234,width,1234,viewport),expected);
    }
    assert.equal(candy.previewVisible(0,168,167,168),true);
    assert.equal(candy.previewVisible(0,168,168,168),false);
    for(const bad of [NaN,Infinity,undefined]) assert.equal(candy.previewVisible(bad,168,0,168),false);
});
test("capture consent, eligibility, window identity and visibility are all required",()=>{
    const key="01234567-1234-1234-1234-123456789abc";
    for(const presented of [false,true])for(const consent of [false,true])
    for(const allowed of [false,true])for(const minimized of [false,true])
    for(const id of [key,"{"+key+"}","{"+key,key+"}","",null])
    for(const x of [-169,-167,0,167,168]) {
        const expected=presented&&consent&&allowed&&!minimized&&(id===key||id==="{"+key+"}")&&x<168&&x+168>0;
        assert.equal(candy.previewAllowed(presented,consent,allowed,minimized,id,x,168,0,168),expected);
    }
    const source=fs.readFileSync(path.join(__dirname,"../companion-shell/ScreenShell.qml"),"utf8");
    assert.match(source,/active: DockCandy\.previewAllowed\(/);
    assert.match(source,/onLoaded: if \(item\) item\.windowId = Qt\.binding\(\(\) => windowCard\.windowKey\)/);
});
