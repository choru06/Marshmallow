'use strict';
const assert=require('node:assert/strict'),{test}=require('node:test');
const fs=require('node:fs'),path=require('node:path');
const notebookQml=fs.readFileSync(path.join(__dirname,'../qml/CalculatorNotebook.qml'),'utf8');
const calculatorQml=fs.readFileSync(path.join(__dirname,'../qml/Calculator.qml'),'utf8');
function bind(s,code,names){
    for(const name of names){
        const m=code.match(new RegExp('^    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?^    \\}','m'));
        if(m)s[name]=Function('s','with(s){return ('+m[0]+').apply(s,Array.prototype.slice.call(arguments,1));}').bind(null,s);
    }
}
function notebook(){
    const calls=[],s={visible:true,sourceRevision:0,fileIntent:null,replacementIntent:null,
        replacementApproved:false,savingReport:false,hasCalculated:true,calculation:{error:''},
        editor:{text:'old'},savedSource:'saved',composing:false,current:true,copyStatus:'',
        resultModel:{clear(){}},refresh(){},qsTr(v){return v},
        get dirty(){return this.savedSource!==this.editor.text},
        get fileOperationActive(){return !!this.fileIntent||this.replaceDialog.visible||this.loadDialog.visible||this.saveDialog.visible}};
    for(const id of ['replaceDialog','loadDialog','saveDialog'])s[id]={visible:false,open(){this.visible=true}};
    s.host={loadNotebook(url){calls.push(['load',url]);return {ok:true,source:'loaded'}},
        saveNotebook(url,text,report){calls.push(['save',url,text,report]);return {ok:true}}};
    s.calls=calls;
    s.change=v=>{s.editor.text=v;s.sourceRevision++};
    bind(s,notebookQml,['intentCurrent','clearFileIntent','rejectFileIntent','requestLoad','continueLoad','requestSave','acceptLoad','acceptSave']);
    // Old file picker callbacks are used when testing the unmodified QML.
    s.load=()=>s.requestLoad?s.requestLoad():(s.dirty?s.replaceDialog.open():s.loadDialog.open(),true);
    s.save=report=>s.requestSave?s.requestSave(report):(s.savingReport=report,s.saveDialog.open(),true);
    s.chooseLoad=()=>{s.loadDialog.visible=false;return s.acceptLoad?s.acceptLoad('file'):(
        s.editor.text=s.host.loadNotebook('file').source,true)};
    s.chooseSave=()=>{s.saveDialog.visible=false;return s.acceptSave?s.acceptSave('file'):(
        s.host.saveNotebook('file',s.editor.text,s.savingReport),true)};
    return s;
}
test('load picker cannot replace a changed or ABA source',()=>{
    const s=notebook();s.savedSource='old';assert.equal(s.load(),true);
    s.change('new');s.change('old');
    assert.equal(s.chooseLoad(),false);assert.equal(s.editor.text,'old');assert.equal(s.calls.length,0);
});
test('deferred replacement approval checks ownership and preedit',()=>{
    const s=notebook();s.load();const intent=s.replacementIntent;
    s.replaceDialog.visible=false;s.composing=true;
    assert.equal(s.continueLoad?s.continueLoad(intent):(s.loadDialog.open(),true),false);
    assert.equal(s.loadDialog.visible,false);assert.equal(s.fileIntent,null);
});
test('save and report use exact approved source, never later text',()=>{
    for(const report of [false,true]){
        const s=notebook();assert.equal(s.save(report),true);s.change('new');
        assert.equal(s.chooseSave(),false);assert.equal(s.calls.length,0);assert.equal(s.savedSource,'saved');
    }
});
test('one valid operation commits, duplicate callbacks cannot execute',()=>{
    const s=notebook();s.savedSource='old';s.load();
    assert.equal(s.chooseLoad(),true);assert.equal(s.editor.text,'loaded');assert.equal(s.savedSource,'loaded');
    assert.equal(s.chooseLoad(),false);assert.equal(s.calls.length,1);
    assert.equal(s.save(false),true);assert.equal(s.save(true),false);
    assert.equal(s.chooseSave(),true);assert.equal(s.calls.length,2);
    assert.deepEqual(s.calls.at(-1),['save','file','loaded',false]);
    assert.equal(s.chooseSave(),false);assert.equal(s.calls.length,2);
});
test('hidden, composing or stale calculations cannot dispatch a file operation',()=>{
    for(const update of [s=>s.visible=false,s=>s.composing=true,s=>s.current=false]){
        const s=notebook();update(s);assert.equal(s.save(false),false);assert.equal(s.calls.length,0);
    }
});
function calculator(){
    const s={visible:true,closeIntent:null,closeApproved:null,notebook: {sourceRevision:0,composing:false,
        dirty:true,fileOperationActive:false,visible:false,open(){this.visible=true},focusEditor(){}},
        discardNotebook:{visible:false,open(){this.visible=true}},clears:0,
        Qt:{callLater(fn){fn()}},host:{disableAssistant(){},clearCalculationHistory(){s.clears++}}};
    bind(s,calculatorQml,['closeDecision','closeIntentCurrent','restoreNotebook','approveNotebookClose','finishNotebookClose','requestWindowClose']);
    s.close=()=>{const e={accepted:true};if(s.requestWindowClose)s.requestWindowClose(e);
        else{const d=s.closeDecision(s.notebook.composing,s.notebook.dirty,!!s.closeApproved);
            if(d==='close'){s.closeApproved=null;s.clears++}else{e.accepted=false;s.discardNotebook.open()}}
        return e.accepted};
    s.approve=()=>{if(s.approveNotebookClose)s.approveNotebookClose();else s.closeApproved=true;
        const i=s.closeIntent;s.closeIntent=null;s.discardNotebook.visible=false;return i};
    s.finish=i=>s.finishNotebookClose?s.finishNotebookClose(i):s.close();
    return s;
}
test('window confirmation cannot discard changes after closing motion',()=>{
    const s=calculator();assert.equal(s.close(),false);const i=s.approve();
    s.notebook.sourceRevision++;assert.equal(s.finish(i),false);assert.equal(s.clears,0);
    assert.equal(s.notebook.visible,true);assert.equal(s.closeApproved,null);
});
test('valid close approval is one-shot and file dialogs retain ownership',()=>{
    const s=calculator();s.notebook.fileOperationActive=true;assert.equal(s.close(),false);
    assert.equal(s.discardNotebook.visible,false);s.notebook.fileOperationActive=false;
    assert.equal(s.close(),false);const i=s.approve();assert.equal(s.finish(i),true);
    assert.equal(s.clears,1);assert.equal(s.finish(i),false);assert.equal(s.clears,1);
});
