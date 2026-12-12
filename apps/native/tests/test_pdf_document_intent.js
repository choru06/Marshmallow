// Actual Pdf.qml open/close handlers and Qt callback boundary model.
// The dedicated Qt smoke covers real close events and modal lifetime.
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs'),path=require('node:path');
const qml=fs.readFileSync(path.join(__dirname,'../qml/Pdf.qml'),'utf8');
const funcs=qml.slice(qml.indexOf('    function openDocument'),qml.indexOf('    function saveDocument'));
const close=qml.match(/    onClosing: event => \{([\s\S]*?)\n    \}/)[1];
const openDialog=qml.slice(qml.indexOf('    FileDialog {\n        id: openDialog'),qml.indexOf('    FileDialog {\n        id: saveDialog'));
const discard=qml.slice(qml.indexOf('    MallowConfirmDialog {\n        id: discard'),qml.indexOf('    MallowConfirmDialog {\n        id: exportWarning'));
const openAccepted=openDialog.match(/onAccepted: ([^\n]+)/)[1];
const accepted=discard.match(/onAccepted: \{([\s\S]*?)\n        \}/)?.[1]||discard.match(/onAccepted: ([^\n]+)/)[1];
const closed=discard.match(/onClosed: ([^\n]+)/)?.[1];
const rejected=discard.match(/onRejected: ([^\n]+)/)?.[1];
function model(dirty=true){
    const s={visible:true,closeApproved:false,pendingAction:'',appendDocument:false,approvedPage:'',
        discardIntent:null,discardAccepted:null,openIntent:null,closeIntent:null,actionNotice:'',
        calls:[],queue:[],closed:0,opened:0,qsTr:t=>t,Qt:{callLater(fn){s.queue.push(fn);}},
        host:{dirty,busy:false,pageUrl:'image://pdf/page/1/0',count:2,
            openPdf(url,append){s.calls.push([url,append]);}},
        openDialog:{visible:false,open(){this.visible=true;s.opened++;}},
        discard:{visible:false,open(){this.visible=true;}},
        close(){if(s.requestClose()){s.visible=false;s.closed++;}}};
    s.root=s;
    Object.defineProperties(s,{modalActive:{get:()=>s.openDialog.visible||s.discard.visible},
        shortcutReady:{get:()=>!s.host.busy&&!s.modalActive}});
    const names=[...funcs.matchAll(/    function (\w+)\(/g)].map(m=>m[1]);
    Object.assign(s,new Function('s','with(s){'+funcs+';return {'+names.join(',')+'};}')(s));
    s.requestClose=()=>{const event={accepted:true};new Function('s','event','with(s){'+close+'}')(s,event);return event.accepted;};
    s.accept=()=>new Function('s','with(s){'+accepted+'}')(s);
    s.finish=()=>{s.discard.visible=false;if(closed)new Function('s','with(s){'+closed+'}')(s);};
    s.reject=()=>{if(rejected)new Function('s','with(s){'+rejected+'}')(s);s.finish();};
    s.flush=()=>{while(s.queue.length)s.queue.shift()();};
    s.choose=()=>{s.openDialog.visible=false;new Function('s','selectedFile','with(s){'+openAccepted+'}')(s,'file:///second.pdf');};
    s.observe=()=>{if(s.revokeDocumentIntents)s.revokeDocumentIntents();};
    s.change=()=>{s.host.pageUrl='image://pdf/page/2/0';s.observe();};
    return s;
}
test('close approval is consumed and cannot discard a later dirty layout',()=>{
    const s=model();assert.equal(s.requestClose(),false);
    s.accept();s.finish();s.flush();assert.equal(s.closed,1);
    s.visible=true;s.change();assert.equal(s.requestClose(),false);
    assert.equal(s.discard.visible,true);
});
test('a changed layout cannot be discarded even by programmatic accept',()=>{
    const s=model();s.requestClose();s.change();s.accept();s.finish();s.flush();
    assert.equal(s.closed,0);assert.equal(s.visible,true);
});
test('a changed layout during exit cannot open a picker or close the window',()=>{
    for(const action of ['open','close']){
        const s=model();if(action==='open')s.openDocument(false);else s.requestClose();
        s.accept();s.finish();s.change();s.flush();
        assert.equal(s.closed,0);assert.equal(s.opened,0);
    }
});
test('a clean picker becomes stale if the document is edited before file selection',()=>{
    const s=model(false);s.openDocument(false);assert.equal(s.opened,1);
    s.host.dirty=true;s.change();s.choose();
    assert.deepEqual(s.calls,[]);
});
test('append intent does not revive when page selection returns or worker finishes',()=>{
    for(const reason of ['selection','busy']){
        const s=model();s.openDocument(true);
        if(reason==='selection'){
            s.host.pageUrl='image://pdf/page/1/1';s.observe();
            s.host.pageUrl='image://pdf/page/1/0';s.observe();
        }else{s.host.busy=true;s.observe();s.host.busy=false;s.observe();}
        s.choose();assert.deepEqual(s.calls,[]);
    }
});
test('new modal cannot be overtaken by an older deferred acceptance',()=>{
    const s=model();s.openDocument(false);s.accept();s.finish();
    assert.equal(s.requestClose(),false);
    s.flush();assert.equal(s.opened,0);assert.equal(s.closed,0);
    assert.equal(s.discard.visible,true);
    s.accept();s.finish();s.flush();assert.equal(s.closed,1);
});
test('valid clean empty open and append consume their picker authorization',()=>{
    for(const append of [false,true]){
        const s=model(false);if(!append){s.host.pageUrl='';s.host.count=0;}
        s.openDocument(append);s.choose();s.choose();
        assert.deepEqual(s.calls,[['file:///second.pdf',append]]);
    }
});
test('cancelled or retired-window intents never execute',()=>{
    const s=model();s.openDocument(false);s.reject();s.flush();
    assert.equal(s.opened,0);
    s.openDocument(true);s.visible=false;s.choose();assert.deepEqual(s.calls,[]);
});
