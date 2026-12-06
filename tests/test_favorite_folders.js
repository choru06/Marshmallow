const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./qml_js_loader.js');
const { folderPath, normalizeFolders, addFolder, removeFolder, recentFolderCandidate } = load('FavoriteFolderLogic.js');
const plain = value => JSON.parse(JSON.stringify(value));

test('validates literal local paths without changing case, whitespace or Unicode', () => {
    for (const path of ['/', '/home/작업 #?%', '/home/😀', '/home/ trailing ']) assert.equal(folderPath(path), path);
    assert.equal(folderPath('/home/work///'), '/home/work');
    for (const path of [null, '', 'relative', '//server/share', 'file:///home/user', '/home/../etc', '/home/./work', '/home//work', '/a\n', '/a\u0085', '/a\u202e', '/a\ud800', '/' + 'x'.repeat(4096)]) assert.equal(folderPath(path), '', String(path));
});
test('normalization preserves order and exact path identity, with bounded deduplication', () => {
    assert.deepEqual(plain(normalizeFolders(['/home/Work/', '/home/Work', '/home/work', null, 'https://example.invalid'])), ['/home/Work', '/home/work']);
    assert.deepEqual(plain(normalizeFolders(null)), []);
    assert.equal(normalizeFolders(Array.from({length: 50}, (_, i) => '/home/' + i)).length, 20);
});
test('add and remove do not mutate the current committed list or drop another folder', () => {
    const folders = ['/home/Work', '/home/work'];
    assert.deepEqual(plain(addFolder(folders, '/home/new')), [...folders, '/home/new']);
    assert.equal(addFolder(folders, '/home/Work'), null);
    assert.equal(addFolder(folders, 'relative'), null);
    assert.equal(addFolder(Array.from({length: 20}, (_, i) => '/home/' + i), '/new'), null);
    assert.deepEqual(plain(removeFolder(folders, '/home/Work')), ['/home/work']);
    assert.equal(removeFolder(folders, '/missing'), null);
    assert.deepEqual(folders, ['/home/Work', '/home/work']);
});


test('recent folder candidate is the exact visible record and literal folder, never a hidden or stale target', () => {
    const id = 'a'.repeat(64);
    const rows = [{id,folder:'/home/작업 #%',canOpen:false},{id:'b'.repeat(64),folder:'/home/Work'}];
    const folders = ['/home/work'];
    assert.equal(recentFolderCandidate(rows,id,rows[0].folder,folders),rows[0].folder);
    assert.equal(recentFolderCandidate(rows,rows[1].id,rows[1].folder,folders),'/home/Work');
    assert.equal(recentFolderCandidate(rows,id,'/home/other',folders),'');
    assert.equal(recentFolderCandidate(rows.slice(1),id,rows[0].folder,folders),'');
    assert.equal(recentFolderCandidate(rows,id,rows[0].folder,[rows[0].folder]),'');
    assert.equal(recentFolderCandidate(rows,id,rows[0].folder,Array.from({length:20},(_,i)=>'/folder/'+i)),'');
    for (const folder of ['file:///tmp','/home/../etc','/home/a/','/home/a\u202e','//server/share'])
        assert.equal(recentFolderCandidate([{id,folder}],id,folder,[]),'');
    assert.deepEqual(folders,['/home/work']);
});
