// Exercise the actual Reader.qml paging functions with injected local observations.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Reader.qml'), 'utf8');
const source = qml.slice(qml.indexOf('    function refresh('), qml.indexOf('    function stepArticle('));
const run = new Function('scenario', `
    let feed = 'feed', feeds = [{id:'feed'}], mode = 'all', bodySearch = false, oldest = false;
    let queryPending = false, pageError = false, rows = [{id:'a'}, {id:'b'}];
    let pageOffset = 2, pageTotal = 6, pageSize = 2, selectedId = 'b', focusReading = true;
    let article = {id:'b', body:'cached'}, failedPage = null;
    let pageScope = JSON.stringify([feed,mode,'',false,false]);
    const calls = [], search = {text:'',inputMethodComposing:false};
    const debounce = {stop() {}}, list = {
        positionViewAtBeginning: () => calls.push(['begin']),
        positionViewAtIndex: index => calls.push(['position',index])
    };
    const ListView = {Contain: 0};
    const host = {
        readerPage: (...args) => {
            calls.push(['page', ...args]);
            return scenario.pages.shift();
        },
        readerDetail: id => { calls.push(['detail',id]); return {id,body:'fresh'}; }
    };
    ${source}
    const states = [];
    for (const step of scenario.steps) {
        if (step === 'previous') movePage(-1,true);
        else if (step === 'next') movePage(1,true);
        else if (step === 'retry') refresh();
        else if (step === 'filter') {mode='starred';resetPage();}
        else if (step === 'search') {search.text='new';resetPage();}
        else if (step === 'reset') resetPage();
        states.push({selectedId,focusReading,pageOffset,pageTotal,pageError,article,
            rows:rows.map(row=>row.id),failedPage:failedPage && {offset:failedPage.offset,direction:failedPage.direction}});
    }
    return {states,calls};
`);
const fail = {ok:false, rows:[], offset:0, total:0, pageSize:2};
function page(offset, ids, total=6) { return {ok:true,rows:ids.map(id=>({id})),offset,total,pageSize:2}; }
const sameScope = {selectedId:'b',focusReading:true,pageOffset:2,pageTotal:6,pageError:true,
    article:{id:'b',body:'cached'},rows:['a','b']};
for (const direction of [-1,1]) {
    const target = direction < 0 ? 0 : 4, ids = ['c','d'];
    const chosen = direction < 0 ? 'd' : 'c';
    const actual = run({steps:[direction<0?'previous':'next','retry','retry'],
        pages:[fail,fail,page(target,ids)]});
    for(const state of actual.states.slice(0,2)) {
        assert.deepEqual(state,{...sameScope,failedPage:{offset:target,direction}});
    }
    assert.deepEqual(actual.states[2], {selectedId:chosen,focusReading:true,pageOffset:target,
        pageTotal:6,pageError:false,article:{id:chosen,body:'fresh'},rows:ids,failedPage:null});
    assert.deepEqual(actual.calls.filter(c=>c[0]==='page').map(c=>c.at(-1)),[target,target,target]);
    assert.deepEqual(actual.calls.filter(c=>c[0]!=='page'),[['detail',chosen],['begin'],['position',direction<0?1:0]]);
}
for(const change of ['filter','search']) {
    const actual = run({steps:['next',change,'retry'],pages:[fail,fail,page(0,['e'],1)]});
    assert.deepEqual(actual.states[0],{...sameScope,failedPage:{offset:4,direction:1}});
    assert.equal(actual.states[1].selectedId,'');
    assert.equal(actual.states[1].focusReading,false);
    assert.deepEqual(actual.states[1].rows,[]);
    assert.equal(actual.states[1].pageOffset,0);
    assert.equal(actual.states[1].pageError,true);
    assert.deepEqual(actual.states[1].failedPage,{offset:0,direction:0});
    assert.equal(actual.states[2].pageOffset,0);
    assert.deepEqual(actual.states[2].rows,['e']);
    assert.equal(actual.states[2].selectedId,'');
    assert.deepEqual(actual.calls.filter(c=>c[0]==='page').map(c=>c.at(-1)),[4,0,0]);
}
const current = run({steps:['retry','retry'],pages:[fail,page(2,['a','b'])]});
assert.deepEqual(current.states[0],{...sameScope,failedPage:{offset:2,direction:undefined}});
assert.equal(current.states[1].selectedId,'b');
assert.equal(current.states[1].focusReading,true);
assert.equal(current.states[1].pageError,false);
assert.deepEqual(current.calls.filter(c=>c[0]==='page').map(c=>c.at(-1)),[2,2]);
const clamped = run({steps:['next','retry'],pages:[fail,page(2,['x'],3)]});
assert.equal(clamped.states[1].pageOffset,2);
assert.equal(clamped.states[1].selectedId,'x');
assert.equal(clamped.states[1].focusReading,true);
assert.deepEqual(clamped.calls.filter(c=>c[0]==='page').map(c=>c.at(-1)),[4,4]);
const reset = run({steps:['next','reset'],pages:[fail,page(0,['e'],1)]});
assert.equal(reset.states[1].pageOffset,0);
assert.equal(reset.states[1].selectedId,'');
assert.equal(reset.states[1].failedPage,null);
assert.deepEqual(reset.calls.filter(c=>c[0]==='page').map(c=>c.at(-1)),[4,0]);
console.log('7 local readback fault/retry sequences passed');
