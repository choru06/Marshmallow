// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/ToastCard.qml"), "utf8");
function fixture() {
    const s = {bodyGeneration:0,bodyExpanded:false,collapsedBodyHeight:0,
        readingAvailable:true,canExpandBody:true,visible:true,enabled:true,
        revision:1,bodyMotionAmount:1,bodyText:{implicitHeight:45},
        bodyPose:{settles:0,replays:0,settle(){this.settles++},replayContinuous(){this.replays++}},
        expandBody:{activeFocus:false},visual:{calls:0,forceActiveFocus(){this.calls++}},
        Qt:{TabFocusReason:1},deliveryTarget(){return s.revision},
        deliveryAllowed(v){return s.readingAvailable&&(v===undefined||v===s.revision)}};
    const ctx=vm.createContext(s);
    for(const name of ["invalidateBodyIntent","resetBodySession","bodyIntent","toggleBody"]){
        const m=qml.match(new RegExp("^( +)function "+name+"\\([^]*?\\n\\1}","m"));
        assert.ok(m,name);vm.runInContext(m[0],ctx);
    }
    return s;
}
test("new delivery does not inherit the previous expanded reading session",()=>{
    const s=fixture(),a=s.bodyIntent();
    assert.equal(s.toggleBody(a),true);
    assert.equal(s.bodyExpanded,true);assert.equal(s.collapsedBodyHeight,45);
    s.expandBody.activeFocus=true;s.revision++;s.resetBodySession();
    assert.equal(s.bodyExpanded,false);assert.equal(s.collapsedBodyHeight,0);
    assert.equal(s.visual.calls,1);assert.equal(s.bodyPose.settles,1);
    assert.equal(s.toggleBody(a),false);
    assert.equal(s.toggleBody(s.bodyIntent()),true);
});
test("held intent is one-shot and invalidated by presentation loss",()=>{
    const s=fixture();
    const a=s.bodyIntent();assert.equal(s.toggleBody(a),true);
    assert.equal(s.toggleBody(a),false);
    const b=s.bodyIntent();s.readingAvailable=false;s.invalidateBodyIntent();
    s.readingAvailable=true;
    assert.equal(s.toggleBody(b),false);
    assert.equal(s.toggleBody(s.bodyIntent()),true);
    assert.equal(s.bodyExpanded,false);
});
test("unavailable or replaced delivery is never expanded",()=>{
    const s=fixture(),a=s.bodyIntent();
    s.revision++;assert.equal(s.toggleBody(a),false);
    s.readingAvailable=false;assert.equal(s.toggleBody(s.bodyIntent()),false);
    s.readingAvailable=true;s.canExpandBody=false;
    assert.equal(s.toggleBody(s.bodyIntent()),false);
});
