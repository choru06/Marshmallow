// The actual Tasks.qml functions and their scope bindings, with store and
// widget boundaries doubled. Real Qt integration covers the same failure.
const assert=require('node:assert/strict');
const {test}=require('node:test');
const fs=require('node:fs');
const path=require('node:path');
const qml=fs.readFileSync(path.join(__dirname,'../qml/Tasks.qml'),'utf8');
const source=qml.slice(qml.indexOf('    function refresh()'),qml.indexOf('    Component.onCompleted:'));
const readBinding=(name,fallback)=>qml.match(new RegExp('readonly property (?:bool|string|var) '+name+': ([^\\n]+)'))?.[1]||fallback;
const scopeBinding=readBinding('currentScope','JSON.stringify([today,mode,project,search.text])');
const readyBinding=readBinding('viewReady','true');
const rowsBinding=readBinding('displayedRows','snapshot.rows');
const row=(id,revision=1,done=false)=>({id,revision,done,title:id,items:[]});
const data=(rows,projects=[])=>({ok:true,value:{rows,counts:{inbox:rows.length},projects}});
const bad={ok:false,error:'fixture read failure'};
function model(responses) {
    const initial=data([row('a')]).value;
    const s={mode:'inbox',project:'',today:'2026-12-10',status:'',viewError:'',
        snapshot:initial,snapshotScope:JSON.stringify(['2026-12-10','inbox','','']),
        selectedRows:{a:1},expandedTask:'a',selecting:true,completionUndo:null,
        search:{text:'',inputMethodComposing:false},quickTitle:{text:'new',inputMethodComposing:false,clear(){this.text='';}},
        debounce:{stop(){}},editor:{visible:false,edit(){s.calls.push(['edit']);}},
        calls:[],qsTr:t=>t.includes('%1')?{arg:v=>t.replace('%1',v)}:t};
    s.host={tasksAvailable:true,taskToday:()=>s.today,taskDateOffset:()=>s.today,
        taskView:(...args)=>{s.calls.push(['view',...args]);return responses.shift();},
        quickAddTask:(...args)=>{s.calls.push(['add',...args]);return {ok:true};},
        completeTask:(...args)=>{s.calls.push(['complete',...args]);return {ok:true};},
        rescheduleTasks:(...args)=>{s.calls.push(['schedule',...args]);return {ok:true,value:1};},
        toggleTaskItem:(...args)=>{s.calls.push(['item',...args]);return {ok:true};}};
    Object.defineProperties(s,{
        currentScope:{get:new Function('s','with(s){return '+scopeBinding+';}').bind(null,s)},
        viewReady:{get:new Function('s','with(s){return '+readyBinding+';}').bind(null,s)},
        displayedRows:{get:new Function('s','with(s){return '+rowsBinding+';}').bind(null,s)},
        allVisibleSelected:{get:()=>Object.keys(s.selectedRows).length===s.snapshot.rows.filter(r=>!r.done).length}
    });
    const names=['refresh','choose','creationDate','toggleAllVisible','newTask','toggleSelection','selectionSnapshot','scheduleSelected','addQuick','changeDone','undoCompletion','toggleItem'];
    const functions=new Function('s','with(s){'+source+';return {'+names.join(',')+'};}')(s);
    Object.assign(s,functions);
    return s;
}
test('committed quick add keeps old rows, reports read failure, and retries only reading',()=>{
    const s=model([bad,data([row('a'),row('new')])]);
    s.addQuick();
    assert.equal(s.quickTitle.text,'');
    assert.equal(s.status,'할 일을 추가했습니다.');
    assert.equal(s.viewError,bad.error);
    assert.deepEqual(s.displayedRows,[row('a')]);
    assert.equal(s.viewReady,false);
    s.quickTitle.text='another';
    s.addQuick();
    assert.equal(s.quickTitle.text,'another');
    assert.equal(s.calls.filter(c=>c[0]==='add').length,1);
    assert.equal(s.refresh(),true);
    assert.equal(s.viewReady,true);
    assert.equal(s.viewError,'');
    assert.deepEqual(s.displayedRows,[row('a'),row('new')]);
    assert.equal(s.calls.filter(c=>c[0]==='add').length,1);
});
test('completion and undo approval survive read failure without permitting stale writes',()=>{
    const s=model([bad,data([]),data([row('a',3)])]);
    s.changeDone(row('a'));
    assert.equal(s.viewError,bad.error);
    assert.deepEqual(s.completionUndo,{id:'a',revision:2,done:false});
    s.undoCompletion();s.changeDone(row('a'));s.toggleItem(row('a'),0);
    s.scheduleSelected('2026-12-11',[{id:'a',revision:1}]);s.newTask();
    assert.deepEqual(s.calls.filter(c=>c[0]!=='view'),[['complete','a',1,true]]);
    assert.deepEqual(s.completionUndo,{id:'a',revision:2,done:false});
    assert.equal(s.refresh(),true);
    assert.deepEqual(s.displayedRows,[]);
    s.undoCompletion();
    assert.deepEqual(s.calls.filter(c=>c[0]==='complete'),[['complete','a',1,true],['complete','a',2,false]]);
    assert.equal(s.completionUndo,null);
    assert.deepEqual(s.displayedRows,[row('a',3)]);
});
test('new search scope never presents old rows as failed search results',()=>{
    const s=model([bad,data([row('b')])]);
    s.search.text='new';
    assert.equal(s.viewReady,false);
    assert.equal(s.refresh(),false);
    assert.deepEqual(s.displayedRows,[]);
    assert.deepEqual(s.selectedRows,{});
    assert.equal(s.expandedTask,'');
    assert.equal(s.viewError,bad.error);
    assert.equal(s.refresh(),true);
    assert.deepEqual(s.displayedRows,[row('b')]);
    assert.equal(s.viewReady,true);
});
test('project disappearance during fallback has a separate failed scope',()=>{
    const s=model([data([],[]),bad,data([row('b')],[{name:'other',count:1}])]);
    s.mode='projects';s.project='gone';s.snapshotScope=s.currentScope;
    assert.equal(s.refresh(),false);
    assert.equal(s.project,'');
    assert.deepEqual(s.displayedRows,[]);
    assert.equal(s.viewReady,false);
    assert.equal(s.refresh(),true);
    assert.deepEqual(s.calls.filter(c=>c[0]==='view').map(c=>c.slice(1)),[
        ['projects','gone',''],['projects','',''],['projects','','']]);
    assert.deepEqual(s.displayedRows,[row('b')]);
});
test('IME preedit never dispatches a view or row mutation',()=>{
    const s=model([data([row('a')])]);s.search.inputMethodComposing=true;
    assert.equal(s.viewReady,false);
    assert.equal(s.refresh(),false);
    s.changeDone(row('a'));s.newTask();s.toggleAllVisible();s.toggleSelection(row('a'));
    assert.deepEqual(s.calls,[]);
    assert.deepEqual(s.selectedRows,{a:1});
    s.search.inputMethodComposing=false;
    assert.equal(s.refresh(),true);
});
test('failed view does not discard exact selected revisions; recovery revalidates them',()=>{
    const s=model([bad,data([row('a',2),row('b')])]);
    assert.equal(s.refresh(),false);
    assert.deepEqual(s.selectedRows,{a:1});
    s.toggleAllVisible();s.toggleSelection(row('a'));
    assert.deepEqual(s.selectedRows,{a:1});
    assert.equal(s.refresh(),true);
    assert.deepEqual(s.selectedRows,{});
    assert.equal(s.viewReady,true);
});
