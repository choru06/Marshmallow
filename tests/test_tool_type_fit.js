// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const fs = require("node:fs");
const path = require("node:path");
const read = file => fs.readFileSync(path.join(__dirname,"../companion-shell",file),"utf8");
const f = read("ToolField.qml"), q = read("ToolChoice.qml");
const Design = {touchTarget:48,spacing:[4,8,12,16,24,32,48]};
function expression(source,name) {
    const m=source.match(new RegExp("^    (?:readonly property real )?"+name+": ([^]*?)(?=\\n    \\S)","m"));
    assert.ok(m,name);
    return m[1];
}
const field = new Function("Design","textMetrics","topPadding","bottomPadding","return "+expression(f,"implicitHeight"));
const stamp = new Function("Design","textMetrics","return "+expression(q,"stampSize"));
const reserve = new Function("Design","stampSize","return "+expression(q,"stampReserve"));
const row = new Function("Design","textMetrics","stampSize","return "+expression(q,"optionHeight"));
test("live font metrics reserve vertical text and selection space",()=>{
    for(const height of [0,8,13,18,24,32,42,64,96,160])for(const top of [0,4,12,24])for(const bottom of [0,4,12,24]){
        const m={height},size=stamp(Design,m),h=row(Design,m,size);
        assert.ok(field(Design,m,top,bottom)>=Math.max(52,height+top+bottom));
        assert.ok(h>=Math.max(52,height+24,size+16));
        assert.ok(reserve(Design,size)>=size+16);
    }
    assert.equal(field(Design,{height:18},12,12),52);
    assert.equal(row(Design,{height:18},24),52);
});
