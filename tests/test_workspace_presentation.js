// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const G = require("./qml_js_loader")("standalone/StandaloneLogic.js");
const plain = x => JSON.parse(JSON.stringify(x));
const caps = ["window-move-workspace-ref"];
function reference(row,spaces,capabilities) {
    return spaces.filter(ws=>G.canMoveToWorkspace(row,spaces,ws.id,capabilities))
        .map(ws=>({id:ws.id,label:(ws.name || String(ws.index)) + (ws.output ? " · " + ws.output : "")}));
}
function rows(count) {
    return Array.from({length:count},(_,i)=>({id:"niri:"+i,index:i+1,name:i%3?"":"공간 "+i,output:i%2?"DP-1":null}));
}
test("indexed destinations and labels match ordering and duplicate policy",()=>{
    let seed=0x31415926, checks=0;
    const next=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed>>>8;};
    for(let sample=0;sample<1000;sample++) {
        const spaces=rows(next()%64);
        if(spaces.length && sample%2===0)
            spaces.splice(next()%spaces.length,0,{...spaces[next()%spaces.length],name:"duplicate"});
        const row=sample%7===0?null:{workspaceRef:"niri:"+(next()%70)};
        const capabilities=sample%5===0?[]:caps;
        assert.deepEqual(plain(G.workspaceDestinationRows(row,spaces,capabilities)),plain(reference(row,spaces,capabilities)));
        const index=G.workspaceLabels(spaces);
        for(const window of [row,null,{workspaceRef:"missing"},...spaces.map(ws=>({workspaceRef:ws.id}))]) {
            assert.equal(G.indexedWorkspaceLabel(window,index),G.workspaceLabel(window,spaces));
            checks++;
        }
    }
    assert.ok(checks>25000);
    console.log("label comparisons",checks);
});
test("new topology and name are read from current snapshot",()=>{
    const a=rows(4), row={workspaceRef:a[0].id};
    const before=G.workspaceLabels(a);
    const next=a.slice(0,3).map(ws=>({...ws,name:"새 "+ws.id,output:"HDMI-A-1"}));
    assert.equal(G.indexedWorkspaceLabel(row,before),a[0].name);
    assert.equal(G.indexedWorkspaceLabel(row,G.workspaceLabels(next)),"새 niri:0");
    assert.deepEqual(plain(G.workspaceDestinationRows(row,next,caps)),plain(reference(row,next,caps)));
    assert.equal(G.workspaceDestinationRows(row,next.slice(1),caps).length,0);
    assert.equal(G.workspaceDestinationRows(row,[...next,next[0]],caps).length,0);
});
test("workspace ID reads scale linearly for destinations and labels",()=>{
    let reads=0;
    const n=1024, spaces=rows(n).map(ws=>{const id=ws.id;return {...ws,get id(){reads++;return id;}};});
    const row={workspaceRef:spaces[0].id};
    reads=0;
    const expected=reference(row,spaces,caps), oldDestinationReads=reads;
    reads=0;
    const actual=G.workspaceDestinationRows(row,spaces,caps), newDestinationReads=reads;
    assert.deepEqual(plain(actual),plain(expected));
    assert.equal(newDestinationReads,2*n);
    const windows=Array.from({length:n},(_,i)=>({workspaceRef:"niri:"+i}));
    reads=0;
    const oldLabels=windows.map(w=>G.workspaceLabel(w,spaces)), oldLabelReads=reads;
    reads=0;
    const labels=G.workspaceLabels(spaces);
    const newLabels=windows.map(w=>G.indexedWorkspaceLabel(w,labels)), newLabelReads=reads;
    assert.deepEqual(plain(newLabels),plain(oldLabels));
    assert.equal(oldLabelReads,n*(n+1)/2);
    assert.equal(newLabelReads,n);
    console.log("ID reads",{oldDestinationReads,newDestinationReads,oldLabelReads,newLabelReads});
});
