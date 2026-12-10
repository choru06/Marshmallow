// Exercise the actual ArchiveManager confirmation handlers and their scope.
// Qt dialog/host boundaries are doubled; test_qml exercises the real UI.
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs');
const path=require('node:path');
const qml=fs.readFileSync(path.join(__dirname,'../qml/ArchiveManager.qml'),'utf8');
const dialog=qml.slice(qml.indexOf('    MallowConfirmDialog {'),qml.indexOf('    ColumnLayout {'));
const run=qml.slice(qml.indexOf('objectName: "archiveRun"'));
function handler(source,name) {
    const block=source.match(new RegExp(name+': \\{([\\s\\S]*?)\\n\\s*\\}'));
    if(block)return block[1];
    return source.match(new RegExp(name+': ([^\\n]+)'))?.[1]||'';
}
function model() {
    const s={visible:true,runIntent:null,runEpoch:0,runConsumed:false,pendingName:'',pendingStored:false,
        output:{text:'작업.zip',inputMethodComposing:false},stored:{checked:false},
        sourceDialog:{visible:false},sourceFolder:{visible:false},destinationDialog:{visible:false},
        host:{archiveReady:true,archiveBusy:false,archiveMode:'create',archiveSource:'/source/a',
              archiveDestination:'/destination/a',runArchive(name,stored){
                  s.calls.push([this.archiveMode,this.archiveSource,this.archiveDestination,name,stored]);
                  if(s.duringRun)s.duringRun();
                  return true;
              }},
        confirm:{visible:false,presentationRequested:false,open(){this.visible=true;this.presentationRequested=true;}},
        calls:[],qsTr:x=>x};
    s.root=s;
    const evaluate=code=>new Function('s','with(s){'+code+'}')(s);
    for(const name of ['invalidateRun','runIntentCurrent','beginRun','acceptRun','rejectRun','finishRun','displayRunPath','runMessage']){
        const match=qml.match(new RegExp('    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}'));
        if(match)s[name]=evaluate('return ('+match[0]+');');
    }
    s.open=()=>evaluate(handler(run,'onClicked'));
    s.accept=()=>evaluate(handler(dialog,'onAccepted'));
    s.reject=()=>evaluate(handler(dialog,'onRejected'));
    s.close=()=>{s.confirm.presentationRequested=false;s.confirm.visible=false;evaluate(handler(dialog,'onClosed'));};
    s.changed=(name)=>evaluate(handler(qml,name));
    s.enabled=()=>evaluate('return '+(dialog.match(/confirmationEnabled: ([^\n]+)/)?.[1]||'true'));
    return s;
}
test('confirmation is single-use, including synchronous run observers',()=>{
    const s=model();
    s.open();
    s.duringRun=()=>{if(s.calls.length===1)s.accept();};
    s.accept();
    s.accept();
    assert.deepEqual(s.calls,[['create','/source/a','/destination/a','작업.zip',false]]);
    s.close();
    s.accept();
    assert.equal(s.calls.length,1);
    s.open();
    s.accept();
    assert.equal(s.calls.length,2);
});
test('source and destination changes cannot retarget an approval, including same-path recapture',()=>{
    for(const [key,value,signal] of [
        ['archiveSource','/source/b','function onArchiveChanged\\(\\)'],
        ['archiveDestination','/destination/b','function onArchiveChanged\\(\\)'],
        ['archiveMode','extract','function onArchiveChanged\\(\\)'],
        ['archiveSource','/source/a','function onArchiveCatalogChanged\\(\\)']
    ]){
        const s=model();s.open();
        const old=s.host[key];s.host[key]=value;
        // The real Connections handler, not a synthetic generation update.
        const code=qml.match(new RegExp(signal+' \\{([^\\n]*)\\}'))?.[1]||'';
        new Function('root',code)(s);
        assert.equal(s.enabled(),false);
        s.host[key]=old;
        new Function('root',code)(s);
        assert.equal(s.enabled(),false);
        s.accept();assert.deepEqual(s.calls,[]);
        s.close();s.open();s.accept();
        assert.equal(s.calls.length,1);
    }
});
test('field edits and composition invalidate the old approval even after reverting',()=>{
    for(const [widget,key,value,signal] of [
        ['output','text','changed.zip','onTextChanged'],
        ['output','inputMethodComposing',true,'onInputMethodComposingChanged'],
        ['stored','checked',true,'onCheckedChanged']
    ]){
        const s=model();s.open();
        const old=s[widget][key];s[widget][key]=value;s.changed(signal);
        assert.equal(s.enabled(),false);
        s[widget][key]=old;s.changed(signal);
        assert.equal(s.enabled(),false);
        s.accept();assert.deepEqual(s.calls,[]);
    }
});
test('reject, direct close, hidden window and incomplete input cannot launch',()=>{
    for(const abandon of [s=>s.reject(),s=>s.close(),s=>{s.visible=false;s.changed('onVisibleChanged');}]){
        const s=model();s.open();abandon(s);s.accept();
        assert.equal(s.calls.length,0);
    }
    for(const block of [s=>{s.output.inputMethodComposing=true;},s=>{s.host.archiveReady=false;},
        s=>{s.destinationDialog.visible=true;},s=>{s.visible=false;}]){
        const s=model();block(s);s.open();s.accept();
        assert.equal(s.calls.length,0);
    }
});
test('approval revalidates exact live inputs even if no signal was observed',()=>{
    for(const change of [s=>{s.host.archiveReady=false;},s=>{s.host.archiveSource='/source/b';},
        s=>{s.output.text='changed.zip';},s=>{s.stored.checked=true;},
        s=>{s.output.inputMethodComposing=true;}]){
        const s=model();s.open();change(s);s.accept();assert.equal(s.calls.length,0);
    }
});
test('second open while the first confirmation exits cannot replace the original intent',()=>{
    const s=model();s.open();s.output.text='changed.zip';s.changed('onTextChanged');
    s.open();s.accept();assert.equal(s.calls.length,0);
    s.close();s.open();s.accept();
    assert.deepEqual(s.calls,[['create','/source/a','/destination/a','changed.zip',false]]);
});

test('confirmation renders literal paths without placeholder substitution or hidden control characters',()=>{
    const s=model();
    // QString::arg replaces the lowest numbered placeholder each time.
    // A replacement itself may contain a placeholder for a later call.
    function translation(value) {
        return {toString:()=>value,arg(replacement){
            const matches=Array.from(value.matchAll(/%([1-9][0-9]?)/g));
            if(!matches.length)return translation(value);
            const lowest=Math.min(...matches.map(m=>Number(m[1])));
            return translation(value.replace(/%([1-9][0-9]?)/g,(m,num)=>Number(num)===lowest?String(replacement):m));
        }};
    }
    s.qsTr=translation;
    s.host.archiveSource='/source/%2/a\nb\u202e.txt';
    s.host.archiveDestination='/';
    s.output.text='100%4.zip';
    s.open();
    const message=String(s.runMessage(s.runIntent));
    assert.deepEqual(message.split('\n'),[
        '원본: /source/%2/a\\u000ab\\u202e.txt',
        '저장 대상: /100%4.zip',
        '방식: Deflate 압축',
        '기존 항목과 원본은 변경하지 않습니다.'
    ]);
    s.accept();
    assert.deepEqual(s.calls,[['create','/source/%2/a\nb\u202e.txt','/','100%4.zip',false]]);
    s.close();
    s.host.archiveSource='/source/한글 😀/literal\\u000a';
    s.host.archiveDestination='/destination/%3';
    s.open();
    const next=String(s.runMessage(s.runIntent));
    assert.equal(next.split('\n')[0],'원본: /source/한글 😀/literal\\\\u000a');
    assert.equal(next.split('\n')[1],'저장 대상: /destination/%3/100%4.zip');
});
