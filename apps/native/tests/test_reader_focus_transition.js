// node apps/native/tests/test_reader_focus_transition.js
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Reader.qml'), 'utf8');
const source = qml.slice(qml.indexOf('    function refresh('), qml.indexOf('    function stepArticle('));
const run = new Function('scenario', `
    let {feed, feeds, mode, queryPending, pageError, rows, pageOffset, pageTotal,
         pageSize, selectedId, focusReading} = scenario;
    let article = {};
    let pageScope = JSON.stringify([feed,mode,'',false,false]), failedPage = null;
    const calls = [];
    const search = {text:''}, bodySearch = false, oldest = false;
    const host = {
        readerPage: (...args) => { calls.push(['page', args.at(-1)]); return scenario.page; },
        readerDetail: id => { calls.push(['detail', id]); return scenario.missing ? {} : {id}; }
    };
    const list = {positionViewAtBeginning: () => calls.push(['begin']),
        positionViewAtIndex: i => calls.push(['position', i])};
    const ListView = {Contain: 0};
    ${source}
    movePage(scenario.delta, scenario.edge);
    return {calls, selectedId, focusReading, pageOffset, pageError};
`);
for (const delta of [-1, 1]) for (const edge of [false, true])
for (const focusReading of [false, true]) for (const ok of [false, true])
for (const empty of [false, true]) for (const missing of [false, true])
for (const pending of [false, true]) for (const sameId of [false, true]) {
    const target = delta < 0 ? 0 : 4;
    const rows = empty ? [] : [{id:sameId ? 'old' : 'a'}, {id:'b'}];
    const scenario = {feed:'', feeds:[], mode:'all', queryPending:pending,
        pageError:false, rows:[{id:'old'}], pageOffset:2, pageSize:2, pageTotal:6,
        selectedId:'old', focusReading, delta, edge, missing,
        page:{ok, rows, offset:target, total:6, pageSize:2}};
    const result = run(scenario);
    if (pending) {
        assert.deepEqual(result.calls, []);
        assert.equal(result.selectedId, 'old');
        assert.equal(result.focusReading, focusReading);
        continue;
    }
    const chosen = ok && rows.length ? (edge ? rows[delta < 0 ? 1 : 0].id
        : sameId ? 'old' : '') : '';
    if (!ok) {
        assert.equal(result.selectedId, 'old');
        assert.equal(result.focusReading, focusReading);
        assert.equal(result.pageOffset, 2);
        assert.equal(result.pageError, true);
        assert.deepEqual(result.calls, [['page', target]]);
        continue;
    }
    const selected = chosen && !missing ? chosen : '';
    assert.equal(result.selectedId, selected);
    assert.equal(result.focusReading, focusReading && !!selected);
    assert.equal(result.pageOffset, target);
    assert.equal(result.pageError, false);
    assert.deepEqual(result.calls.filter(x => x[0] === 'detail'),
        chosen ? [['detail',chosen]] : []);
    assert.deepEqual(result.calls.filter(x => x[0] === 'position'),
        edge && selected ? [['position',rows.findIndex(r=>r.id===selected)]] : []);
}
console.log('256 cross-page transition scenarios passed');
