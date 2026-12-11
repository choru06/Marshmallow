const test = require('node:test');
const assert = require('node:assert/strict');
const load = require('./qml_js_loader.js');
const { folderPath, normalizeFolders, addFolder, removeFolder, recentFolderCandidate, favoriteQuery, favoriteMatches, acceptedUri, validSearchResult, validSearchReply, resultFolder } = load('FavoriteFolderLogic.js');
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


test('favorite namespace searches only saved literal paths, ranks names before parent paths', () => {
    const paths = ['/home/Work/Blender/Assets','/mnt/Blender','/home/작업/Ａssets','/home/작업/Assets','/'];
    for (const q of ['즐겨찾기','즐겨찾기:', '즐겨찾는 폴더','favorites:', 'favorite folders'])
        assert.equal(favoriteQuery(q),'');
    assert.equal(favoriteQuery('즐겨찾기： ＢＬＥＮＤＥＲ'),'blender');
    assert.equal(favoriteQuery('favorites: 작업 assets'),'작업 assets');
    for (const q of ['파일: blender','folder: /home','settings: favorites','blender'])
        assert.equal(favoriteQuery(q),null);
    assert.deepEqual(plain(favoriteMatches(paths,'blender')),['/mnt/Blender','/home/Work/Blender/Assets']);
    assert.deepEqual(plain(favoriteMatches(paths,'작업 assets')),paths.slice(2,4));
    assert.deepEqual(plain(favoriteMatches(paths,'')),paths);
    assert.deepEqual(plain(favoriteMatches(paths,'not found')),[]);
    assert.deepEqual(plain(favoriteMatches(['file:///tmp','/home/../etc','/home/Work','/home/work'],'work')),['/home/Work','/home/work']);
    assert.deepEqual(plain(favoriteMatches(paths,null)),[]);
    assert.equal(paths.length,5);
});
test('favorite URI must encode exactly the selected path', () => {
    assert.equal(acceptedUri('file:///home/%EC%9E%91%EC%97%85%20%23%25','/home/작업 #%'),true);
    assert.equal(acceptedUri('file:///','/'),true);
    for (const uri of ['file:///home/other','file://remote/home/Work','file:///home/Work?x','file:///home/Work#x','file:///home/%ZZ','file:///home/work'])
        assert.equal(acceptedUri(uri,'/home/Work'),false);
    assert.equal(acceptedUri('file:///home/../etc','/home/../etc'),false);
});


// Execute the production QML request functions and reply handler against a
// small state fixture. Native Qt/Wayland focus and URI launching are separate.
test('launcher favorite opening revalidates membership and the exact reply before dispatch', () => {
    const fs = require('node:fs');
    const path = require('node:path');
    const source = fs.readFileSync(path.join(__dirname,'../companion-shell/ScreenShell.qml'),'utf8');
    const functions = ['hasFavoriteFolder','cancelFilePlace','releaseFilePlaceBusy','filePlaceCurrent','startFilePlace','openFavoriteFolder'].map(name => {
        const start = source.indexOf('    function '+name+'(');
        assert.ok(start >= 0,name);
        const end = source.indexOf('\n    }',start);
        assert.ok(end > start,name);
        return source.slice(start,end+6);
    });
    const start = source.indexOf('        onFinished: result => {',source.indexOf('id: filePlaceRequest'));
    assert.ok(start >= 0);
    const end = source.indexOf('\n        }',start);
    assert.ok(end > start);
    const handler = source.slice(start+'        onFinished: result => '.length,end+10);
    const folder = '/mnt/프로젝트 #%';
    const uri = 'file:///mnt/' + encodeURIComponent('프로젝트 #%');
    const calls = [], opened = [];
    let closed = 0;
    const state = {
        theme:{settingsLoaded:true,favoriteFolders:[folder]}, page:'apps',
        filePlaceBusy:false,filePlacePending:false,filePlaceFavorite:'',filePlaceMessage:'',
        filePlaceGate:{current:null,launching:false,clearing:false}, filePlaceReserved:false,
        Folders:{folderPath,acceptedUri}, qsTr:value=>value,
        Quickshell:{shellPath:value=>value},
        filePlaceRequest:{start(args){calls.push(args);return true;}},
        Qt:{openUrlExternally(url){opened.push(url);return true;}},
        closeSheet(){closed++;}
    };
    const api = new Function('scope','with(scope){const scene=scope;'+functions.join('\n')
        +'\n scope.hasFavoriteFolder=hasFavoriteFolder; scope.filePlaceCurrent=filePlaceCurrent; scope.releaseFilePlaceBusy=releaseFilePlaceBusy; return {openFavoriteFolder,cancelFilePlace,reply:result=>'+handler+'};}')(state);
    const reply = {ok:true,value:{uri}};
    assert.equal(api.openFavoriteFolder('/not-saved'),false);
    assert.equal(api.openFavoriteFolder(folder),true);
    assert.deepEqual(calls[0].slice(-3),['favorite_folders.py','resolve',folder]);
    api.reply(reply);
    assert.deepEqual(opened,[uri]);
    assert.equal(closed,1);
    api.openFavoriteFolder(folder);
    api.reply({ok:true,value:{uri:'file:///mnt/other'}});
    api.openFavoriteFolder(folder);
    api.reply({ok:true,value:{uri:uri.replace('/mnt/', '/mnt%2F')}});
    assert.deepEqual(opened,[uri]);
    assert.equal(closed,1);
    api.openFavoriteFolder(folder);
    state.theme.favoriteFolders=[];
    api.reply(reply);
    state.theme.favoriteFolders=[folder];
    api.openFavoriteFolder(folder);
    api.cancelFilePlace();
    api.reply(reply);
    state.page='controls';
    assert.equal(api.openFavoriteFolder(folder),false);
    state.page='apps';
    state.filePlaceBusy=true;
    assert.equal(api.openFavoriteFolder(folder),false);
    assert.deepEqual(opened,[uri]);
    assert.equal(closed,1);
});


test('scoped search replies cannot reference another root, hidden or malformed paths', () => {
    const root = '/home/Work';
    const file = {path:root+'/Assets/모델.blend',kind:'file'};
    const folder = {path:root+'/Assets',kind:'folder'};
    const value = {rows:[file,folder],limited:false,skipped:0};
    assert.equal(validSearchReply(value,root),true);
    assert.equal(resultFolder(file),folder.path);
    assert.equal(resultFolder(folder),folder.path);
    assert.equal(resultFolder({path:'/a',kind:'file'}),'/');
    for (const path of [root, root+'2/a',root+'/.secret/a',root+'/../else',root+'/a/',root+'//a','/other/a'])
        assert.equal(validSearchResult({path,kind:'file'},root),false,path);
    assert.equal(validSearchReply({...value,rows:[file,file]},root),false);
    assert.equal(validSearchReply({...value,skipped:-1},root),false);
    assert.equal(validSearchReply({...value,limited:'false'},root),false);
    assert.equal(validSearchResult({path:'/a',kind:'folder'},'/'),true);
    assert.equal(validSearchResult({path:root+'/a',kind:'link'},root),false);
});

test('all search response binds each result to a registered root and rejects duplicate paths', () => {
    const {validAllSearchReply} = load('FavoriteFolderLogic.js');
    const roots=['/home/user/A','/home/user/B'];
    const row={root:roots[1],path:roots[1]+'/model.blend',kind:'file'};
    const good={rows:[row],limited:false,skipped:0,failedRoots:0};
    assert.equal(validAllSearchReply(good,roots),true);
    for (const invalid of [{...good,rows:[{...row,root:'/home/user/C'}]},
        {...good,rows:[{...row,root:roots[0]}]}, {...good,rows:[row,row]},
        {...good,rows:[{...row,path:roots[1]+'/.private/file'}]},
        {...good,failedRoots:1},{...good,failedRoots:3}])
        assert.equal(validAllSearchReply(invalid,roots),false);
    assert.equal(validAllSearchReply({...good,limited:true,failedRoots:1},roots),true);
    assert.equal(validAllSearchReply(good,[roots[0]]),false);
    assert.equal(validAllSearchReply({...good,rows:[]},['']),false);
});

test('favorite folder reorder changes only order and preserves literal paths', () => {
    const {moveFolder} = load('FavoriteFolderLogic.js');
    const rows=['/home/Work','/home/work','/home/작업 #','/'];
    assert.deepEqual(plain(moveFolder(rows,rows.slice(),rows[2],-1)),[rows[0],rows[2],rows[1],rows[3]]);
    assert.deepEqual(plain(moveFolder(rows,rows.slice(),rows[0],1)),[rows[1],rows[0],rows[2],rows[3]]);
    assert.deepEqual(rows,['/home/Work','/home/work','/home/작업 #','/']);
    for(const [path,direction] of [[rows[0],-1],[rows[3],1],['/missing',1],[rows[1],0],[rows[1],2],[rows[1],'1']])
        assert.equal(moveFolder(rows,rows.slice(),path,direction),null);
});
test('favorite folder reorder rejects changed snapshots and malformed lists without losing entries', () => {
    const {moveFolder} = load('FavoriteFolderLogic.js');
    const rows=['/home/Work','/home/work','/home/작업'];
    for(const old of [null,rows.slice(1),[rows[1],rows[0],rows[2]],rows.concat('/new')])
        assert.equal(moveFolder(rows,old,rows[1],-1),null);
    for(const bad of [[rows[0],rows[0],rows[1]],[rows[0]+'/',rows[1]],['invalid',rows[1]],Array.from({length:21},(_,i)=>'/folder/'+i)])
        assert.equal(moveFolder(bad,bad.slice(),bad[1],-1),null);
});


test('favorite URI rejects encoded separators and noncanonical escapes', () => {
    for (const uri of ['file:///home%2FWork', 'file:///home%2fWork', 'file:///home/%57ork'])
        assert.equal(acceptedUri(uri, '/home/Work'), false, uri);
    assert.equal(acceptedUri('file:///home/Work', '/home/Work'), true);
});

test('favorite URI rejects raw backslashes and trailing whitespace', () => {
    assert.equal(acceptedUri('file:///a\\b', '/a\\b'), false);
    assert.equal(acceptedUri('file:///a%5Cb', '/a\\b'), true);
    assert.equal(acceptedUri('file:///a/trailing ', '/a/trailing '), false);
    assert.equal(acceptedUri('file:///a/trailing%20', '/a/trailing '), true);
});

test('favorite URI requires canonical UTF-8 and reserved-character encoding', () => {
    const cases = [
        ['/a/작업 #?%', 'file:///a/%EC%9E%91%EC%97%85%20%23%3F%25', 'file:///a/작업%20%23%3F%25'],
        ['/a/!\'()*~.blend', 'file:///a/%21%27%28%29%2A~.blend', 'file:///a/!\'()*~.blend'],
        ['/a/😀', 'file:///a/%F0%9F%98%80', 'file:///a/%f0%9f%98%80']
    ];
    for (const [path, uri, other] of cases) {
        assert.equal(acceptedUri(uri, path), true);
        assert.equal(acceptedUri(other, path), false);
    }
    assert.equal(acceptedUri('file:///a/%252F', '/a/%2F'), true);
    assert.equal(acceptedUri('file:///a/%2F', '/a/%2F'), false);
    assert.equal(acceptedUri('file:///a/Cafe%CC%81', '/a/Cafe\u0301'), true);
    assert.equal(acceptedUri('file:///a/Caf%C3%A9', '/a/Cafe\u0301'), false);
    assert.equal(acceptedUri('file:///a/b', '/a/b/'), false);
});
