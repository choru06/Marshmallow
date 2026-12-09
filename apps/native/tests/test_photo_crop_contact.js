const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');

// Execute the actual MouseArea handlers against a minimal geometry/host
// double. The Qt fixture separately exercises pointer and resize delivery.
const qml = fs.readFileSync(path.join(__dirname, '../qml/Photos.qml'), 'utf8');
const area = qml.slice(qml.indexOf('id: cropInput'), qml.indexOf('id: selection'));
function handler(name) {
    const start = area.indexOf('                                ' + name + ':');
    if (start < 0) return '';
    const line = area.slice(start).split('\n')[0];
    if (!line.trimEnd().endsWith('{')) return line.slice(line.indexOf(':') + 1).trim() + ';';
    const begin = area.indexOf('{', start);
    return area.slice(begin + 1, area.indexOf('\n                                }', begin));
}
function fixture() {
    const calls = [];
    const state = {
        width: 400, height: 300, x: 0, y: 0, enabled: true,
        startX: 0, startY: 0, endX: 0, endY: 0, contact: null,
        sceneX: 20, sceneY: 30, displayedPhoto: {source:'image://photos/after/1'},
        root: {cropMode:true, host:{crop:(...args)=>calls.push(args)}},
        mapToItem(){return {x:state.sceneX,y:state.sceneY};}
    };
    state.selection = {
        get x(){return Math.min(state.startX,state.endX);},
        get y(){return Math.min(state.startY,state.endY);},
        get width(){return Math.abs(state.endX-state.startX);},
        get height(){return Math.abs(state.endY-state.startY);}
    };
    const helpers = area.match(/                                function ownsCrop\(\) \{[\s\S]*?\n                                \}/)?.[0] || '';
    const run = (name, mouse={x:0,y:0}) =>
        new Function('state','mouse','with(state){'+helpers+'\n'+handler(name)+'}')(state,mouse);
    return {state,calls,run};
}
function drag(f, x=40,y=30, endX=240,endY=180) {
    f.run('onPressed',{x,y});
    f.run('onPositionChanged',{x:endX,y:endY});
}
test('release uses the final pointer position and clamps to the painted image',()=>{
    const f=fixture(); drag(f);
    f.run('onReleased',{x:500,y:350});
    assert.deepEqual(f.calls,[[.1,.1,.9,.9]]);
    assert.equal(f.state.root.cropMode,false);
});
test('resize, scene movement or image replacement cannot apply old contact',()=>{
    for(const change of [
        f=>{f.state.width=500;f.run('onWidthChanged');},
        f=>{f.state.height=400;f.run('onHeightChanged');},
        f=>{f.state.sceneX+=10;},
        f=>{f.state.displayedPhoto.source='image://photos/after/2';},
        f=>{f.state.enabled=false;f.run('onEnabledChanged');},
        f=>{f.run('onCanceled');},
        f=>{f.state.width=500;f.run('onWidthChanged');f.state.width=400;f.run('onWidthChanged');}
    ]) {
        const f=fixture(); drag(f); change(f);
        f.run('onReleased',{x:240,y:180});
        assert.deepEqual(f.calls,[]);
        assert.equal(f.state.root.cropMode,true);
    }
});
test('normal reverse drag, short drag and next contact preserve edit semantics',()=>{
    const f=fixture(); drag(f,240,180,40,30);
    f.run('onReleased',{x:40,y:30});
    assert.deepEqual(f.calls,[[.1,.1,.5,.5]]);
    f.state.root.cropMode=true;
    drag(f,1,1,5,5); f.run('onReleased',{x:5,y:5});
    assert.equal(f.calls.length,1);
    assert.equal(f.state.root.cropMode,true);
    drag(f,0,0,400,300); f.run('onReleased',{x:400,y:300});
    assert.deepEqual(f.calls[1],[0,0,1,1]);
});
test('a drag below the backend one-percent limit does not close crop mode',()=>{
    const f=fixture(); f.state.width=2000;
    drag(f,10,30,22,180); f.run('onReleased',{x:22,y:180});
    assert.deepEqual(f.calls,[]);
    assert.equal(f.state.root.cropMode,true);
});
