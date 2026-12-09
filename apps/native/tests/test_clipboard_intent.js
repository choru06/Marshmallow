// node apps/native/tests/test_clipboard_intent.js
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const qml=fs.readFileSync(path.join(__dirname,'../qml/ClipboardManager.qml'),'utf8');
const src=qml.slice(qml.indexOf('    function retainedSelection'),qml.indexOf('    function refresh()'));
const {retainedSelection,approvedAction}=new Function(src+';return {retainedSelection,approvedAction}')();
for(const rows of [[],[{id:'a'}],[{id:'b'}],[{id:'a'},{id:'b'}]])
    for(const id of ['','a','b','stale'])
        assert.equal(retainedSelection(rows,id),rows.map(r=>r.id).includes(id)?id:'');
for(const a of ['', 'a','b','["a",true]','["a",false]'])
    for(const b of ['', 'a','b','["a",true]','["a",false]'])
        assert.equal(approvedAction(a,b),a!==''&&a===b);
