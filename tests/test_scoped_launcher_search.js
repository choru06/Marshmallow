// SPDX-License-Identifier: MIT
const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./qml_js_loader.js');
const Search = load('ScopedFileSearch.js');

const roots = ['/home/user/Assets', '/mnt/Archive'];

test('only the explicit file-search namespace starts scoped search', () => {
    for (const value of ['Blender', '파일 위치', '최근 파일: model', '즐겨찾기: Assets', 'file: model', 'file searching'])
        assert.equal(Search.query(value), null);
    assert.equal(Search.query('파일 검색'), '');
    assert.equal(Search.query('파일 검색: ㅋㄹㅌ ext:blend'), 'ᄏᄅᄐ ext:blend');
    assert.equal(Search.query('ＦＩＬＥ ＳＥＡＲＣＨ： Model'), 'Model');
    assert.equal(Search.validQuery(''), false);
    assert.equal(Search.validQuery('a'.repeat(121)), false);
    assert.equal(Search.validQuery('ext:blend'), true);
});

test('request snapshots reject changed query, roots, generation, page and IME composition', () => {
    const ticket = Search.ticket(7, 'model', roots);
    assert.equal(Search.current(ticket, 7, 'model', roots, 'apps', false), true);
    for (const args of [[8, 'model', roots, 'apps', false], [7, 'other', roots, 'apps', false],
        [7, 'model', roots.slice().reverse(), 'apps', false], [7, 'model', [roots[0]], 'apps', false],
        [7, 'model', roots, 'controls', false], [7, 'model', roots, 'apps', true]])
        assert.equal(Search.current(ticket, ...args), false);
    const mutable = roots.slice();
    const snapshot = Search.ticket(7, 'model', mutable);
    mutable.pop();
    assert.equal(Search.current(snapshot, 7, 'model', mutable, 'apps', false), false);
});

test('only the currently displayed object from a registered root can be activated', () => {
    const row = {root: roots[1], path: roots[1] + '/model.blend', kind: 'file'};
    const rows = [row];
    assert.equal(Search.currentTarget(row, rows, roots), true);
    assert.equal(Search.currentTarget({...row}, rows, roots), false);
    assert.equal(Search.currentTarget(row, [], roots), false);
    assert.equal(Search.currentTarget(row, rows, [roots[0]]), false);
    assert.equal(Search.currentTarget(null, rows, roots), false);
});

test('quick action is scoped to the exact expanded row and action epoch', () => {
    const row={root:roots[0],path:roots[0]+'/모델 #%.txt',kind:'file'};
    assert.equal(Search.actionCurrent(row,3,row,3,[row],roots),true);
    assert.equal(Search.actionCurrent(row,3,row,4,[row],roots),false);
    assert.equal(Search.actionCurrent(row,3,{...row},3,[row],roots),false);
    assert.equal(Search.actionCurrent(row,3,row,3,[],roots),false);
    assert.equal(Search.actionCurrent(row,3,row,3,[row],[roots[1]]),false);
});

test('copy response must confirm the exact path and kind', () => {
    const row={root:roots[0],path:roots[0]+'/모델 #%.txt',kind:'file'};
    assert.equal(Search.copyResult({path:row.path,kind:'file'},row),row.path);
    assert.equal(Search.copyResult({path:row.path,kind:'folder'},row),null);
    assert.equal(Search.copyResult({path:'/tmp/other.txt',kind:'file'},row),null);
    assert.equal(Search.copyResult(null,row),null);
});

test('only file candidates with exact token and path can open', () => {
    const row={root:roots[0],path:roots[0]+'/model #%.blend',kind:'file',openToken:'a'.repeat(64)};
    assert.equal(Search.canOpen(row),true);
    assert.equal(Search.canOpen({...row,kind:'folder'}),false);
    assert.equal(Search.canOpen({...row,openToken:'a'.repeat(63)}),false);
    assert.equal(Search.canOpen({...row,openToken:undefined}),false);
    const reply={path:row.path,openToken:row.openToken,uri:'file:///home/user/Assets/model%20%23%25.blend'};
    assert.equal(Search.openReply(reply,row),true);
    assert.equal(Search.openReply({...reply,openToken:'b'.repeat(64)},row),false);
    assert.equal(Search.openReply({...reply,path:'/tmp/other.blend'},row),false);
    assert.equal(Search.openReply({...reply,uri:123},row),false);
});
