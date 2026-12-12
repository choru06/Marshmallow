const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../qml/ClipboardManager.qml'),'utf8');

function body(name) {
    const start=source.indexOf('        function '+name+'() {');
    assert.notEqual(start,-1,name);
    const end=source.indexOf('\n        }',start);
    assert.notEqual(end,-1,name);
    return source.slice(start,end+10).trim();
}
function model(keepPinned=false) {
    const calls=[];
    const host={clipboardGeneration:4,clipboardSeconds:900,clipboardCanKeepPinned:true,
        clearClipboardHistoryIfCurrent(g){calls.push(['all',g]);this.clipboardGeneration++},
        clearUnpinnedClipboard(g){calls.push(['unpinned',g]);this.clipboardGeneration++}};
    const dialog={root:{visible:true,host},generation:-1,keepPinned,visible:false,presentationRequested:false,
        open(){this.visible=true;this.presentationRequested=true}};
    // Evaluate production functions against the QML property scope.
    const make=name=>new Function('scope','with(scope){return ('+body(name)+')}')(dialog);
    const session=source.match(/readonly property bool sessionCurrent: ([\s\S]*?)\n        confirmationEnabled:/)[1];
    const enabled=source.match(/confirmationEnabled: (sessionCurrent[^\n]*)/)[1];
    Object.defineProperties(dialog,{
        sessionCurrent:{get:new Function('scope','with(scope){return '+session+'}').bind(null,dialog)},
        confirmationEnabled:{get:new Function('scope','with(scope){return '+enabled+'}').bind(null,dialog)}
    });
    // open() is called as a scoped identifier by QML.
    dialog.open=dialog.open.bind(dialog);
    dialog.request=make('requestClear');
    dialog.confirm=make('confirmClear');
    return {dialog,host,calls};
}
test('valid clear consumes approval before reentry',()=>{
    for(const keep of [false,true]){
        const {dialog,host,calls}=model(keep);
        dialog.request();
        assert.equal(dialog.generation,4);
        assert.equal(dialog.confirmationEnabled,true);
        dialog.confirm();
        dialog.confirm();
        assert.deepEqual(calls,[[keep?'unpinned':'all',4]]);
        assert.equal(dialog.generation,-1);
        assert.equal(host.clipboardGeneration,5);
    }
});
test('a different session cannot be adopted by a second request while dialog exits',()=>{
    const {dialog,host,calls}=model();
    dialog.request();
    host.clipboardGeneration++;
    assert.equal(dialog.confirmationEnabled,false);
    dialog.presentationRequested=false;
    dialog.request();
    assert.equal(dialog.generation,4);
    dialog.confirm();
    assert.deepEqual(calls,[]);
});
test('expiry, hidden window, and lost pinned eligibility reject acceptance',()=>{
    for(const change of [m=>m.host.clipboardSeconds=0,m=>m.dialog.root.visible=false,m=>m.host.clipboardCanKeepPinned=false]){
        const m=model(true);
        m.dialog.request();
        change(m);
        assert.equal(m.dialog.confirmationEnabled,false);
        m.dialog.confirm();
        assert.deepEqual(m.calls,[]);
    }
});
test('closed or never opened dialog cannot confirm',()=>{
    const {dialog,calls}=model();
    dialog.confirm();
    dialog.request();
    dialog.presentationRequested=false;
    dialog.confirm();
    assert.deepEqual(calls,[]);
});
test('hidden window revokes generation even if shown again',()=>{
    const {dialog,calls}=model();
    dialog.request();
    const handler=source.match(/function onVisibleChanged\(\) \{\s*(if \(!root\.visible\) approval\.generation = -1)\s*\}/)[1];
    dialog.root.visible=false;
    new Function('root','approval',handler)(dialog.root,dialog);
    dialog.root.visible=true;
    assert.equal(dialog.confirmationEnabled,false);
    dialog.confirm();
    assert.deepEqual(calls,[]);
});
