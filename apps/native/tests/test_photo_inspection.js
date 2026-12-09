// node apps/native/tests/test_photo_inspection.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname,'../qml/Photos.qml'),'utf8');
const source = qml.slice(qml.indexOf('    function zoomOffset('),qml.indexOf('    Connections {'));
const run = new Function('state', `
    let {zoom, cropMode, pendingAction} = state;
    const calls = [];
    const photoCanvas = {width:state.width, height:state.height, contentX:state.x, contentY:state.y,
        cancelFlick:()=>calls.push('cancelFlick')};
    const host = {ready:true, busy:state.busy, dirty:state.dirty, endBrightness:()=>calls.push('end')};
    const discardDialog = {visible:state.dialog, open:()=>calls.push('open')};
    ${source}
    if (state.action === 'zoom') setInspectionZoom(state.next);
    else navigate(()=>calls.push('action'));
    return {zoom,cropMode,pending:!!pendingAction,x:photoCanvas.contentX,y:photoCanvas.contentY,calls};
`);
let count = 0;
for(const width of [120,320,800,1400]) for(const height of [100,240,700])
for(const zoom of [1,1.5,2,2.5,3]) for(const next of [1,1.5,2,2.5,3])
for(const fx of [0,.2,.5,.8,1]) for(const fy of [0,.2,.5,.8,1]){
    const x=width*(zoom-1)*fx,y=height*(zoom-1)*fy;
    const v=run({action:'zoom',width,height,zoom,next,x,y});
    assert.equal(v.zoom,next);
    for(const [extent,offset,after] of [[width,x,v.x],[height,y,v.y]]){
        const wanted=(offset+extent/2)/zoom*next-extent/2;
        assert.ok(after>=0 && after<=extent*(next-1)+1e-8);
        assert.ok(Math.abs(after-Math.max(0,Math.min(extent*(next-1),wanted)))<1e-8);
    }
    assert.deepEqual(v.calls,zoom===next?[]:['cancelFlick']);
    count++;
}
for(const busy of [false,true]) for(const dirty of [false,true])
for(const dialog of [false,true]) for(const cropMode of [false,true]){
    const v=run({action:'navigate',busy,dirty,dialog,cropMode});
    const blocked=busy||dialog;
    assert.equal(v.cropMode,blocked||dirty?cropMode:false);
    assert.deepEqual(v.calls,blocked?[]:dirty?['end','open']:['end','action']);
    assert.equal(v.pending,!blocked&&dirty);
    count++;
}
console.log(count+' inspection and navigation scenarios passed');
