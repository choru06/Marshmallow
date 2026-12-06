const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./qml_js_loader.js');
const { visibleRows, folderChoices, copyValue } = load('RecentFileView.js');
const rows = [
    {id: '1', name: 'Zulu.blend', folder: '/home/user/Work', canOpen: true},
    {id: '2', name: 'alpha.txt', folder: '/home/user/work', canOpen: false},
    {id: '3', name: 'Cafe\u0301.blend', folder: '/home/user/Work', canOpen: true},
    {id: '4', name: 'Alpha.txt', folder: '/home/user/Archive', canOpen: true},
];
const ids = values => Array.from(values, row => row.id);

test('recent preserves provider order; name and folder sort without mutating source', () => {
    assert.deepEqual(ids(visibleRows(rows, '', '', 'recent')), ['1', '2', '3', '4']);
    assert.deepEqual(ids(visibleRows(rows, '', '', 'name')), ['2', '4', '3', '1']);
    assert.deepEqual(ids(visibleRows(rows, '', '', 'folder')), ['4', '3', '1', '2']);
    assert.deepEqual(ids(rows), ['1', '2', '3', '4']);
});

test('exact folder path filtering combines with normalized multi-term search and sort', () => {
    assert.deepEqual(ids(visibleRows(rows, 'ＢＬＥＮＤ work', '/home/user/Work', 'name')), ['3', '1']);
    assert.deepEqual(ids(visibleRows(rows, 'CAFÉ', '/home/user/Work', 'recent')), ['3']);
    assert.deepEqual(ids(visibleRows(rows, '', '/home/user/work', 'recent')), ['2']);
    assert.deepEqual(ids(visibleRows(rows, '', '/home/user/Wor', 'recent')), []);
    assert.deepEqual(ids(visibleRows(rows, 'missing', '', 'recent')), []);
    assert.deepEqual(ids(visibleRows(rows, '  \t ', '', 'recent')), ids(rows));
});

test('folder choices deduplicate exact paths and retain selected missing folder on refresh', () => {
    assert.deepEqual(ids(folderChoices(rows, '')), ['', '/home/user/Archive', '/home/user/Work', '/home/user/work']);
    assert.deepEqual(ids(folderChoices([], '/home/user/Work')), ['', '/home/user/Work']);
    assert.deepEqual(ids(folderChoices(rows, '/gone')), ['', '/gone', '/home/user/Archive', '/home/user/Work', '/home/user/work']);
    assert.deepEqual(ids(folderChoices([], '')), ['']);
});

test('filtering never changes IDs, file permissions or original names', () => {
    const selected = visibleRows(rows, 'alpha', '/home/user/work', 'name');
    assert.equal(selected[0], rows[1]);
    assert.equal(selected[0].canOpen, false);
    assert.equal(visibleRows(rows, 'café', '', 'name')[0].name, 'Cafe\u0301.blend');
});

test('copies original filename or absolute path without URL encoding or normalization', () => {
    const row = {name: '한글 # 100% Cafe\u0301.blend', folder: '/home/user/작업', canOpen: true};
    assert.equal(copyValue(row, 'name'), row.name);
    assert.equal(copyValue(row, 'path'), row.folder + '/' + row.name);
    assert.equal(copyValue({name: 'script.sh', folder: '/', canOpen: false}, 'path'), '/script.sh');
    assert.equal(copyValue({name: 'script.sh', folder: '/', canOpen: false}, 'name'), 'script.sh');
});

test('rejects malformed paths, unsafe display characters and unknown copy kinds', () => {
    for (const name of ['', '.', '..', 'a/b', 'a\0b', 'a\nb', 'a\u202eb']) {
        assert.equal(copyValue({name, folder: '/tmp'}, 'path'), null);
    }
    for (const folder of ['', 'relative', '//tmp', '/tmp/', '/tmp/../x', '/tmp/./x', '/tmp//x', '/tmp/\u200f']) {
        assert.equal(copyValue({name: 'a.txt', folder}, 'path'), null);
    }
    assert.equal(copyValue(null, 'path'), null);
    assert.equal(copyValue({name: 'a.txt', folder: '/tmp'}, 'url'), null);
    assert.equal(copyValue({name: 42, folder: '/tmp'}, 'name'), null);
});
