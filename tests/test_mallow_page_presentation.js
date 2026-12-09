// SPDX-License-Identifier: MIT
const assert=require("node:assert/strict"), test=require("node:test");
const fs=require("node:fs"), path=require("node:path"), vm=require("node:vm");
const root=path.join(__dirname,"../apps/native/qml");
const read=name=>fs.readFileSync(path.join(root,name),"utf8");
const wrapper=read("Marshmallow/Kit/MallowPageMotion.qml");
test("only a presented, selected and resting native page can replay",()=>{
    const m=wrapper.match(/^( +)function replay\([^]*?\n\1}/m);
    assert.ok(m);
    for(let bits=0;bits<8;bits++){
        let calls=0;
        const ctx=vm.createContext({
            presentationActive:!!(bits&1),active:!!(bits&2),running:!!(bits&4),
            transition:{replay(){calls++;}}
        });
        vm.runInContext(m[0],ctx);
        ctx.replay();
        assert.equal(calls,bits===3?1:0);
    }
});
test("native page presentation uses the shared transition lifecycle, not its logical destination",()=>{
    assert.match(wrapper,/property bool presentationActive: true/);
    assert.match(wrapper,/shown: motion.active\s+presentationActive: motion.presentationActive/);
    const pane=read("Marshmallow/Kit/MallowAdaptivePane.qml");
    assert.equal((pane.match(/presentationActive: pane.presentationActive/g)||[]).length,2);
    assert.equal((pane.match(/animate: pane.compact && !pane.structureSettling/g)||[]).length,2);
    const gallery=read("Gallery.qml");
    assert.equal((gallery.match(/presentationActive: root.pagePresentation/g)||[]).length,2);
    assert.match(gallery,/visibility !== Window.Hidden && visibility !== Window.Minimized/);
    assert.match(read("Notes.qml"),/presentationActive: pane.presentationActive && pane.navigationShown/);
});
