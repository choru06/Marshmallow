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
