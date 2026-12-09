// node apps/native/tests/test_task_checklist_editor.js
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/TaskEditor.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function appendPlan'),qml.indexOf('    function appendChecklist'));
const plan=new Function(src+';return appendPlan')();
for(const sep of ['\n','\r\n','\r','\v','\f','\u0085','\u2028','\u2029','\x1c','\x1d','\x1e'])
 for(const n of [0,1,30,31,32,33]) for(const tail of [false,true]) {
    const source=Array.from({length:n},(_,i)=>'- [ ] '+i).join(sep)+(tail&&n?sep:'');
    const p=plan(source);
    assert.equal(p.count,n);
    assert.equal(!!p.insert,n<32);
    if(p.insert&&tail&&n) assert.ok(p.insert.startsWith('-'));
 }
assert.deepEqual(plan('- [ ] '),{count:1,insert:'',focus:true});
assert.deepEqual(plan('- [x]  '),{count:1,insert:'',focus:true});
assert.equal(plan('- [ ] 😀').insert,'\n- [ ] ');
assert.equal(plan('x'.repeat(4090)).focus,false);
assert.equal(plan('😀'.repeat(4089)).insert,'\n- [ ] ');
