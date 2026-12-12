// Run the production DiskAnalyzer intent and delegate handlers with mutable
// observations. The real Qt input regression lives in test_qml.py.
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs'),path=require('node:path');
const qml=fs.readFileSync(path.join(__dirname,'../qml/DiskAnalyzer.qml'),'utf8');
const breakdown=fs.readFileSync(path.join(__dirname,'../qml/DiskBreakdown.qml'),'utf8');
function fixture(){
    const calls=[];
    const a={rankIndex:0,path:'/a',directory:false},b={rankIndex:1,path:'/b',directory:true};
    const root={result:{generation:1},actionEpoch:0,hasResult:true,typeMode:false,
        logicalMode:false,largest:false,sourceRows:[a,b],rows:[a,b],selectedRank:-1,
        host:{diskBusy:false,copyDiskPath:(...args)=>{calls.push(['copy',...args]);return true;},
              drillDiskRank:(...args)=>{calls.push(['drill',...args]);return true;}}};
    for(const name of ['rowAction','applyRowAction']){
        const match=qml.match(new RegExp('    function '+name+'\\([^\\n]*\\) \\{[\\s\\S]*?\\n    \\}'));
        if(match)root[name]=new Function('root','with(root){return ('+match[0]+');}')(root);
    }
    const start=qml.indexOf('                id: entry');
    const body=qml.slice(start,qml.indexOf('\n            }\n        }',start));
    const handlers={};
    for(const name of ['Pressed','Canceled','Clicked']){
        const match=body.match(new RegExp('on'+name+': (\\{[\\s\\S]*?\\n                \\}|[^\\n]+)'));
        handlers[name]=match?match[1]:'';
    }
    assert.ok(handlers.Clicked);
    let api=new Function('root','initial','let modelData=initial, heldAction;return {setRow(row){modelData=row;},press(){'+handlers.Pressed+'},cancel(){'+handlers.Canceled+'},click(){'+handlers.Clicked+'}}')(root,a);
    return {root,a,b,calls,...api};
}
test('valid file and folder actions retain rank, metric, list and result generation',()=>{
    const f=fixture();f.press();f.click();f.setRow(f.b);f.press();f.click();
    assert.deepEqual(f.calls,[['copy',0,false,false,1],['drill',1,false,1]]);
    assert.equal(f.root.selectedRank,0);
});
test('reused delegate cannot retarget an in-flight press',()=>{
    const f=fixture();f.press();f.setRow(f.b);f.click();
    assert.deepEqual(f.calls,[]);
});
test('same rank and display path from a new scan cannot inherit approval',()=>{
    const f=fixture();f.press();f.root.result={generation:2};
    f.click();assert.deepEqual(f.calls,[]);
});
test('metric/list/filter mode changes revoke even if the scope returns',()=>{
    for(const change of [s=>s.logicalMode=true,s=>s.largest=true,s=>s.typeMode=true,s=>s.rows=[s.sourceRows[1]],s=>s.actionEpoch+=2]){
        const f=fixture();f.press();change(f.root);f.click();assert.deepEqual(f.calls,[]);
    }
});
test('busy, stale row and hidden filtered row cannot dispatch fresh activation',()=>{
    const f=fixture();
    f.root.host.diskBusy=true;f.click();f.root.host.diskBusy=false;
    f.setRow({rankIndex:0,path:'/stale',directory:false});f.click();
    f.setRow(f.a);f.root.rows=[f.b];f.click();
    assert.deepEqual(f.calls,[]);
});
test('clipboard observer cannot select a rank from a replacement scan',()=>{
    const f=fixture();f.root.host.copyDiskPath=()=>{f.root.result={generation:2};return true;};
    f.press();f.click();assert.equal(f.root.selectedRank,-1);
});
test('fresh keyboard/accessibility activation works after cancellation',()=>{
    const f=fixture();f.press();f.cancel();f.setRow(f.b);f.click();
    assert.deepEqual(f.calls,[['drill',1,false,1]]);
});
test('ring activation explicitly carries current scan generation and metric',()=>{
    const src=breakdown.slice(breakdown.indexOf('    function activateSegment('),breakdown.indexOf('    onRangesChanged:'));
    const calls=[],s={activeSegment:0,interactive:true,ranges:[{index:0}],snapshotGeneration:2,
        metric:'logical',segmentPicked:(...args)=>calls.push(args)};
    const activate=new Function('s','with(s){'+src+';return activateSegment;}')(s);
    activate(0,1,'logical');activate(0,2,'allocated');activate(0,2,'logical');
    assert.deepEqual(calls,[[0,2,'logical']]);
});
