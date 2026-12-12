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


test('preview replies require the exact scanned file token, including delegate copies', () => {
    const row = {root:roots[0],path:roots[0]+'/model.txt',kind:'file',openToken:'a'.repeat(64)};
    const changed = {...row,openToken:'b'.repeat(64)};
    assert.equal(Search.sameTarget(row,{...row}),true);
    assert.equal(Search.sameTarget(row,changed),false);
    assert.equal(Search.sameTarget(row,{...row,openToken:undefined}),false);
    assert.equal(Search.sameTarget({root:roots[0],path:roots[0]+'/folder',kind:'folder'},
        {root:roots[0],path:roots[0]+'/folder',kind:'folder'}),true);
    assert.equal(Search.previewReply({path:row.path,openToken:row.openToken},row),true);
    for (const value of [null,{path:row.path},{path:row.path,openToken:changed.openToken},{path:'/other.txt',openToken:row.openToken}])
        assert.equal(Search.previewReply(value,row),false);
    assert.equal(Search.previewReply({path:row.path}, {...row,openToken:undefined}),false);
});

// Execute the real launcher methods and completion handler. QML property
// notifications and bridge/desktop effects are explicit synchronous doubles.
const fs = require('node:fs');
const path = require('node:path');
const Folders = load('FavoriteFolderLogic.js');
const FileView = load('RecentFileView.js');
const source = fs.readFileSync(path.join(__dirname,'../companion-shell/Launcher.qml'),'utf8');
const begin = source.indexOf('    function closeScopedActions()');
const end = source.indexOf('    BridgeProcess {', begin);
const callback = source.indexOf('        onFinished: result => {', end);
const callbackEnd = source.indexOf('\n        }\n    }', callback);
assert.ok(begin >= 0 && end > begin && callback > end && callbackEnd > callback);
const methods = source.slice(begin,end);
const handler = source.slice(callback+'        onFinished: '.length,callbackEnd+10);
const names = Array.from(methods.matchAll(/^    function (\w+)\(/gm), m=>m[1]);
const busy = new Function('library','scopedRequest','with(library){return '+source.match(/readonly property bool scopedBusy: ([^\n]+)/)[1]+';}');

function fixture() {
    const root=roots[0], row={root,path:root+'/모델 #%.txt',kind:'file',openToken:'a'.repeat(64)};
    const calls=[], opened=[];
    const library={scopedRows:[row],scopedGeneration:7,scopedAttempted:true,scopedMessage:'',
        scopedActionRow:row,scopedActionEpoch:3,scopedPreview:null,scopedQuickMessage:'',
        scopedOperation:null,scopedGate:{launching:false},scopedRoots:[root],scopedSearching:true,
        scopedQuery:'model',stateModel:{page:'apps'},openScopedUri(uri){opened.push(uri);return true;}};
    const request={running:false,requestTicket:null,kind:'',targetRow:null,actionEpoch:-1,accept:true,start(args){
        if(this.running||!this.accept)return false;
        calls.push(args);this.running=true;return true;
    }};
    const Quickshell={shellPath:file=>file,clipboardText:'original'};
    const search={inputMethodComposing:false};
    Object.defineProperty(library,'scopedBusy',{get:()=>busy(library,request)});
    const scope={library,Scoped:Search,Folders,FileView,Quickshell,search,scopedRequest:request,
        qsTr:value=>({arg:n=>value.replace('%1',String(n)),toString:()=>value})};
    const context=new Proxy(scope,{has(t,k){return k in t||k in library||k in request;},
        get(t,k){return k in t?t[k]:k in library?library[k]:request[k];},
        set(t,k,v){if(k in t)t[k]=v;else if(k in request)request[k]=v;else library[k]=v;return true;}});
    Object.assign(library,new Function('context','with(context){'+methods+'\nreturn {'+names.join(',')+',finish:'+handler+'};}')(context));
    function finish(result){request.running=false;library.finish(result);}
    function query(value){library.scopedQuery=value;library.resetScopedSearch();}
    const reply={ok:true,value:{rows:[row],limited:false,skipped:0,failedRoots:0}};
    const uri='file:///home/user/Assets/%EB%AA%A8%EB%8D%B8%20%23%25.txt';
    return {library,request,Quickshell,row,calls,opened,finish,query,reply,uri};
}
function onChange(object,key,callback){
    let value=object[key],armed=true;
    Object.defineProperty(object,key,{get:()=>value,set:next=>{
        if(next===value)return;
        value=next;
        if(armed){armed=false;callback(next);}
    }});
}
const startSearch=f=>f.library.startScopedSearch(f.library.scopedGeneration,f.library.scopedQuery);
const quick=(f,kind)=>f.library.runScopedQuick(kind,f.row,f.library.scopedActionEpoch);
const openReply=f=>({ok:true,value:{path:f.row.path,openToken:f.row.openToken,uri:f.uri}});

test('scoped helper preserves normal search, copy, preview and open routes',()=>{
    const f=fixture();assert.equal(startSearch(f),true);f.finish(f.reply);
    assert.equal(f.library.scopedRows[0],f.row);
    assert.equal(f.library.toggleScopedActions(f.row,f.library.scopedGeneration,f.library.scopedQuery),true);
    assert.equal(quick(f,'copy'),true);f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.Quickshell.clipboardText,f.row.path);
    assert.equal(quick(f,'preview'),true);f.finish({ok:true,value:{path:f.row.path,openToken:f.row.openToken,kind:'text',text:'literal',truncated:false}});
    assert.equal(f.library.scopedPreview.text,'literal');
    assert.equal(quick(f,'preview'),true);assert.equal(f.library.scopedPreview,null);
    assert.equal(quick(f,'open'),true);f.finish(openReply(f));
    assert.deepEqual(f.opened,[f.uri]);assert.equal(f.library.stateModel.page,'');
    assert.equal(f.library.scopedBusy,false);
});

test('search owns its generation before publishing it',()=>{
    const f=fixture();let nested;
    onChange(f.library,'scopedGeneration',()=>{nested=startSearch(f);});
    assert.equal(startSearch(f),true);assert.equal(nested,false);assert.equal(f.calls.length,1);
    f.finish(f.reply);assert.equal(f.library.scopedRows.length,1);
});

test('query change during search preparation prevents obsolete helper dispatch',()=>{
    const f=fixture();onChange(f.library,'scopedGeneration',()=>f.query('new'));
    assert.equal(startSearch(f),false);assert.deepEqual(f.calls,[]);
    assert.equal(f.library.scopedMessage,'');assert.equal(f.library.scopedBusy,false);
    assert.equal(startSearch(f),true);assert.equal(f.calls[0][4],'new');
});

test('quick action owns its request before publishing the progress message',()=>{
    const f=fixture();let nested;
    onChange(f.library,'scopedQuickMessage',()=>{nested=startSearch(f);});
    assert.equal(quick(f,'copy'),true);assert.equal(nested,false);
    assert.equal(f.calls.length,1);assert.equal(f.calls[0][3],'copy-result');
    f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.Quickshell.clipboardText,f.row.path);
});

test('the worker stopping does not release the previous operation before its reply',()=>{
    const f=fixture();assert.equal(quick(f,'copy'),true);f.request.running=false;
    assert.equal(f.library.scopedBusy,true);assert.equal(startSearch(f),false);
    f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.Quickshell.clipboardText,f.row.path);assert.equal(f.library.scopedBusy,false);
});

test('terminal row publication cannot admit a replacement search',()=>{
    const f=fixture();assert.equal(startSearch(f),true);let nested;
    onChange(f.library,'scopedRows',()=>{nested=startSearch(f);});
    f.finish(f.reply);assert.equal(nested,false);assert.equal(f.library.scopedRows.length,1);
    assert.equal(f.calls.length,1);assert.equal(f.library.scopedBusy,false);
});

test('query change during row delivery does not publish an old search summary',()=>{
    const f=fixture();assert.equal(startSearch(f),true);
    onChange(f.library,'scopedRows',()=>f.query('new'));
    f.finish(f.reply);assert.deepEqual(f.library.scopedRows,[]);
    assert.equal(f.library.scopedMessage,'');assert.equal(f.library.scopedBusy,false);
});

test('clipboard observer may close the action without reviving its old success notice',()=>{
    const f=fixture();assert.equal(quick(f,'copy'),true);
    onChange(f.Quickshell,'clipboardText',()=>f.library.closeScopedActions());
    f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.Quickshell.clipboardText,f.row.path);assert.equal(f.library.scopedQuickMessage,'');
});

test('desktop open cannot close a replacement page',()=>{
    for(const kind of ['open','resolve']){
        const f=fixture();f.library.openScopedUri=uri=>{f.opened.push(uri);f.library.stateModel.page='controls';return true;};
        assert.equal(kind==='open'?quick(f,'open'):f.library.selectScoped(f.row,7,'model'),true);
        f.finish(kind==='open'?openReply(f):{ok:true,value:{uri:'file:///home/user/Assets'}});
        assert.equal(f.opened.length,1);assert.equal(f.library.stateModel.page,'controls');
    }
});

test('preview delivery cannot erase a replacement action message',()=>{
    const f=fixture();assert.equal(quick(f,'preview'),true);
    onChange(f.library,'scopedPreview',()=>{f.library.closeScopedActions();f.library.scopedQuickMessage='new action';});
    f.finish({ok:true,value:{path:f.row.path,openToken:f.row.openToken,kind:'text',text:'literal',truncated:false}});
    assert.equal(f.library.scopedPreview,null);assert.equal(f.library.scopedQuickMessage,'new action');
});

test('mutable result metadata cannot retarget an outstanding helper command',()=>{
    const f=fixture();assert.equal(quick(f,'copy'),true);
    const original=f.row.path;
    f.row.path=f.row.root+'/other.txt';
    f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.calls[0][5],original);
    assert.equal(f.Quickshell.clipboardText,'original');
    assert.equal(f.library.scopedBusy,false);
});

test('synchronous terminal delivery retains ownership until start returns',()=>{
    const f=fixture();let nested,inside;
    f.request.start=function(args){f.calls.push(args);this.running=true;
        f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
        inside=f.library.scopedBusy;nested=startSearch(f);return true;};
    assert.equal(quick(f,'copy'),true);assert.equal(inside,true);assert.equal(nested,false);
    assert.equal(f.calls.length,1);assert.equal(f.Quickshell.clipboardText,f.row.path);
    assert.equal(f.library.scopedBusy,false);
});

test('start refusal releases ownership and allows a retry',()=>{
    const f=fixture();f.request.accept=false;
    assert.equal(quick(f,'copy'),false);assert.equal(f.library.scopedBusy,false);
    assert.match(f.library.scopedQuickMessage,/시작하지 못했습니다/);
    f.request.accept=true;assert.equal(quick(f,'copy'),true);
    f.finish({ok:true,value:{path:f.row.path,kind:'file'}});
    assert.equal(f.Quickshell.clipboardText,f.row.path);
});

test('ownership publication may invalidate a request before progress or dispatch',()=>{
    const f=fixture();onChange(f.library,'scopedOperation',()=>f.query('new'));
    assert.equal(quick(f,'copy'),false);assert.deepEqual(f.calls,[]);
    assert.equal(f.library.scopedQuickMessage,'');assert.equal(f.library.scopedBusy,false);
});
