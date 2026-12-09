const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '../../..');
const js = fs.readFileSync(path.join(root,'companion-shell/ListSync.js'),'utf8').replace(/^\.pragma library\s*/, '');
const qml = fs.readFileSync(path.join(root,'apps/native/qml/ReferenceBoard.qml'),'utf8');
const source = qml.slice(qml.indexOf('    function syncCards'),qml.indexOf('    function select('));
const ListSync = new Function(js+';return {syncKeyed}')();
const sync = new Function('ListSync',source+';return syncCards')(ListSync);
const data = [];
const operations = [];
const model = {get count(){return data.length}, get(i){return data[i]},
    insert(i,rows){operations.push(['insert',i]);data.splice(i,0,...(Array.isArray(rows)?rows:[rows]))},
    remove(i,n){operations.push(['remove',i,n]);data.splice(i,n)},
    move(from,to,n){operations.push(['move',from,to]);data.splice(to,0,...data.splice(from,n))},
    setProperty(i,k,v){operations.push(['set',i,k]);data[i][k]=v}};
const rows = Array.from({length:64},(_,i)=>({id:'card'+i,revision:1,name:'카드 '+i,groupName:'그룹',x:i,y:i,size:240,source:'file:///tmp/'+i+'.jpg'}));
sync(model,rows);
const original = data.slice();
operations.length=0;
sync(model,rows.map(r=>({...r})));
assert.equal(operations.length,0);
const edited = rows.map((r,i)=>i===31?{...r,x:200,revision:2}:r);
sync(model,edited);
assert.deepEqual(operations,[['set',31,'cardRevision'],['set',31,'cardX']]);
assert.equal(data[31],original[31]);
operations.length=0;
sync(model,edited.slice().reverse());
for(let i=0;i<64;i++)assert.equal(data[i],original[63-i]);
assert.ok(operations.every(x=>x[0]==='move'));
operations.length=0;
sync(model,edited.filter(r=>r.id!=='card31'));
assert.ok(operations.every(x=>x[0]==='move'||x[0]==='remove'));
assert.deepEqual(data.map(r=>r.cardKey),edited.filter(r=>r.id!=='card31').map(r=>r.id));
console.log('64-card identity, no-op, two-role edit, reorder and removal checks passed');

{
    // Filter the actual production model without deleting a live card.
    sync(model, rows);
    const retained = data.slice();
    const only = rows.filter(r=>r.id==='card31');
    operations.length=0;
    sync(model,rows,only);
    assert.equal(data.length,64);
    assert.ok(operations.length===63);
    assert.ok(operations.every(x=>x[0]==='set'&&x[2]==='cardPresented'));
    for(let i=0;i<64;i++){
        assert.equal(data[i],retained[i]);
        assert.equal(data[i].cardPresented,i===31);
    }
    operations.length=0;
    sync(model,rows,[]);
    assert.deepEqual(operations,[['set',31,'cardPresented']]);
    const hiddenEdit=rows.map((r,i)=>i===7?{...r,revision:2,source:'file:///new-preview.jpg'}:r);
    operations.length=0;
    sync(model,hiddenEdit,[]);
    assert.deepEqual(operations,[['set',7,'cardRevision'],['set',7,'cardSource']]);
    assert.equal(data[7],retained[7]);
    operations.length=0;
    sync(model,hiddenEdit,hiddenEdit);
    assert.equal(operations.length,64);
    assert.ok(operations.every(x=>x[0]==='set'&&x[2]==='cardPresented'));
    for(let i=0;i<64;i++){
        assert.equal(data[i],retained[i]);
        assert.equal(data[i].cardPresented,true);
    }
    assert.equal(data[7].cardSource,'file:///new-preview.jpg');
    // True deletion is still structural.
    sync(model,hiddenEdit.filter(r=>r.id!=='card7'));
    assert.equal(data.length,63);
    assert.ok(!data.some(r=>r.cardKey==='card7'));
}
console.log('filter-only role changes, hidden preview update, recovery and actual deletion passed');

// Check actual QML fit geometry without requiring a scene graph.
const fitSource = qml.slice(qml.indexOf('    function fitGeometry('), qml.indexOf('    function fit()'));
const fitGeometry = new Function(fitSource + ';return fitGeometry')();
{
    const check = (rows, width, height) => {
        const view = fitGeometry(rows, width, height);
        assert.ok(view.zoom >= .01 && view.zoom <= 2);
        assert.ok(view.x >= 0 && view.y >= 0);
        assert.ok(view.x <= Math.max(0,4096*view.zoom-width)+1e-8);
        assert.ok(view.y <= Math.max(0,4096*view.zoom-height)+1e-8);
        for (const row of rows) {
            assert.ok(row.x*view.zoom-view.x >= -1e-8);
            assert.ok(row.y*view.zoom-view.y >= -1e-8);
            assert.ok((row.x+row.size)*view.zoom-view.x <= width+1e-8);
            assert.ok((row.y+row.size)*view.zoom-view.y <= height+1e-8);
        }
        return view;
    };
    const corners = [{x:0,y:0,size:240},{x:3856,y:3856,size:240}];
    assert.ok(check(corners, 280, 120).zoom < .15);
    assert.equal(fitGeometry([], 280, 120), null);
    assert.equal(fitGeometry(corners, 0, 120), null);
    const centered = check([{x:1000,y:1000,size:240}], 800, 600);
    assert.equal(centered.x, 1120*centered.zoom-400);
    assert.equal(centered.y, 1120*centered.zoom-300);
    let seed = 79;
    const rand = n => ((seed = (Math.imul(seed,1664525)+1013904223)>>>0) % n);
    for(let i=0;i<2000;i++) {
        const rows = Array.from({length:1+rand(64)},()=>{
            const size=120+rand(601);
            return {size,x:rand(4097-size),y:rand(4097-size)};
        });
        check(rows,120+rand(1600),120+rand(1000));
    }
}
