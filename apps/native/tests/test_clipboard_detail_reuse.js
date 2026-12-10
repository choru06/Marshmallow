// Execute the actual QML list/detail handlers against a clipboard host double.
// Real Qt PNG encoding and source invalidation are covered in test_qml.py.
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs'),path=require('node:path');
const qml=fs.readFileSync(path.join(__dirname,'../qml/ClipboardManager.qml'),'utf8');
const source=qml.slice(qml.indexOf('    function retainedSelection'),qml.indexOf('    function validateTransform'));
const clear=qml.match(/function onHistoryCleared\(\) \{([\s\S]*?)\n        \}/)[1];
const image='data:image/png;base64,'+'A'.repeat(1398104);
function model(){
    const s={rows:[],selectedId:'a',concealed:false,kind:'all',pinned:false,literal:false,committedQuery:'',
        detail:{},detailGeneration:-1,detailRequest:0,listRequest:0,reads:0,
        records:[{id:'a',kind:'image',pinned:false}],generation:0,seconds:900,
        search:{text:'',inputMethodComposing:false,clear(){this.text='';}},
        debounce:{stop(){}},clearUnpinnedDialog:{visible:false},transformDialog:{revoke(){}},
        onRead:null,onRows:null};
    s.root=s;
    const getRows=()=>{const rows=s.records.map(row=>({...row}));if(s.onRows)s.onRows();return rows;};
    s.host={get clipboardGeneration(){return s.generation;},get clipboardSeconds(){return s.seconds;},
        clipboardRows:getRows,clipboardHiddenRows:getRows,clipboardDetail(id){
            s.reads++;
            const row=s.records.find(row=>row.id===id);
            const result=row?{...row,image:row.kind==='image'?image:'',text:row.kind==='text'?'new text':''}:{};
            if(s.onRead)s.onRead();return result;
        }};
    const names=[...source.matchAll(/    function (\w+)\(/g)].map(m=>m[1]);
    Object.assign(s,new Function('s','with(s){'+source+';return {'+names.join(',')+'};}')(s));
    s.historyCleared=()=>new Function('s','with(s){'+clear+'}')(s);
    return s;
}
test('stable visible selection performs one payload read for 1000 refreshes',()=>{
    const s=model();
    for(let i=0;i<1000;i++)s.refresh();
    assert.equal(s.detail.image,image);
    assert.equal(s.reads,1);
});
test('pin metadata updates without re-encoding image',()=>{
    const s=model();s.refresh();
    s.records[0].pinned=true;s.refresh();
    assert.equal(s.detail.pinned,true);
    assert.equal(s.detail.image,image);
    assert.equal(s.reads,1);
});
test('conceal, filter exclusion, clear and expiry discard the only visible payload',()=>{
    const s=model();s.refresh();s.concealed=true;s.refresh();
    assert.deepEqual(s.detail,{});
    assert.equal(s.detailGeneration,-1);
    assert.equal(s.reads,1);
    s.concealed=false;s.refresh();
    assert.equal(s.reads,2);
    s.records=[];s.refresh();
    assert.deepEqual(s.detail,{});
    assert.equal(s.selectedId,'');
    s.records=[{id:'a',kind:'image',pinned:false}];s.selectedId='a';s.refresh();
    assert.equal(s.reads,3);
    s.seconds=0;s.refresh();
    assert.deepEqual(s.detail,{});
    s.generation++;s.historyCleared();
    assert.deepEqual(s.detail,{});
    assert.equal(s.detailGeneration,-1);
});
test('even retained pins cannot reuse payload after a new generation',()=>{
    const s=model();s.refresh();s.generation++;s.refresh();
    assert.equal(s.reads,2);
    assert.equal(s.detailGeneration,s.generation);
    s.refresh();assert.equal(s.reads,2);
});
test('a nested selection cannot be overwritten by an older detail read',()=>{
    const s=model();s.records.push({id:'b',kind:'text',pinned:false});
    s.onRead=()=>{s.onRead=null;s.selectedId='b';s.refresh();};
    s.refresh();
    assert.equal(s.selectedId,'b');
    assert.equal(s.detail.id,'b');
    assert.equal(s.detail.text,'new text');
    assert.equal(s.detail.image,'');
    assert.equal(s.reads,2);
});
test('late detail from cleared generation is discarded even if it returned data',()=>{
    const s=model();
    s.onRead=()=>{s.onRead=null;s.generation++;s.records=[];s.seconds=0;s.historyCleared();};
    s.refresh();
    assert.deepEqual(s.detail,{});
    assert.equal(s.selectedId,'');
    assert.equal(s.detailGeneration,-1);
});
test('late list from cleared generation cannot overwrite a newer capture',()=>{
    const s=model();
    s.onRows=()=>{s.onRows=null;s.generation++;s.records=[{id:'b',kind:'text',pinned:false}];
        s.historyCleared();s.selectedId='b';s.refresh();};
    s.refresh();
    assert.deepEqual(s.rows.map(row=>row.id),['b']);
    assert.equal(s.selectedId,'b');
    assert.equal(s.detail.id,'b');
    assert.equal(s.reads,1);
});
