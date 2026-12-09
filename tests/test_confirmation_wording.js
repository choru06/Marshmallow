// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict");
const test=require("node:test");
const fs=require("node:fs");
const path=require("node:path");
const src=fs.readFileSync(path.join(__dirname,"../companion-shell/templates/InlineConfirmBar.qml"),"utf8");
const body=src.match(/    function invalidateWording\(\) \{[\s\S]*?\n    \}/)[0];
test("wording changes cancel only an active ready confirmation without stealing focus",()=>{
    for(const ready of [false,true])for(const confirming of [false,true]){
        const calls=[];
        new Function("ready","confirming","cancelConfirmation",body+"\ninvalidateWording();")(ready,confirming,v=>calls.push(v));
        assert.deepEqual(calls,ready&&confirming?[false]:[]);
    }
    assert.match(src,/onMessageChanged: invalidateWording\(\)/);
    assert.match(src,/onConfirmTextChanged: invalidateWording\(\)/);
});
