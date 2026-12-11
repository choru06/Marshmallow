// Run the actual QML search and keyboard functions without multimedia hardware.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Music.qml'), 'utf8');
const source = qml.slice(qml.indexOf('    function filterTracks'), qml.indexOf('    function clearFilters'));
const filterTracks = new Function(source + ';return filterTracks')();
const tracks = [
    {id:'a',title:'나나 노래',artist:'아이유',album:'밤 편지'},
    {id:'b',title:'밤편지',artist:'아이유',album:'Palette'},
    {id:'c',title:'Noto Sans',artist:'Café',album:'Live'},
    {id:'d',title:'Sans',artist:'Noto Café',album:'Live'},
    {id:'e',title:'Noto',artist:'Sans',album:'Live'},
    {id:'f',title:'ㄴㄴ',artist:'ᄂᄂ',album:''},
];
const index = rows => ({tracks:rows,keys:[]});
const ids = rows => rows.map(t => t.id);

test('terms span metadata fields, but quoted phrases do not cross field boundaries', () => {
    const i = index(tracks);
    assert.deepEqual(ids(filterTracks(i,'','','아이유 palette')),['b']);
    assert.deepEqual(ids(filterTracks(i,'','','cafe\u0301 live noto')),['c','d']);
    assert.deepEqual(ids(filterTracks(i,'','','noto sans')),['c','d','e']);
    assert.deepEqual(ids(filterTracks(i,'','','"noto sans"')),['c']);
    assert.deepEqual(ids(filterTracks(i,'','','"sans noto"')),[]);
    assert.deepEqual(ids(filterTracks(i,'','','   ')),ids(tracks));
    assert.deepEqual(ids(filterTracks(i,'','','noto\0sans')),[]);
});

test('Hangul initial terms respect separators and literal quotes', () => {
    const i = index(tracks);
    assert.deepEqual(ids(filterTracks(i,'','','ㅂㅍㅈ')),['b']);
    assert.deepEqual(ids(filterTracks(i,'','','ᄋᄋᄋ ㅂㅍㅈ')),['b']);
    assert.deepEqual(ids(filterTracks(i,'','','ㅂ ㅍㅈ')),['a','b']);
    assert.deepEqual(ids(filterTracks(i,'','','"ㄴㄴ"')),['f']);
    assert.deepEqual(ids(filterTracks(i,'','','ㄴㄴ')),['a','f']);
    assert.deepEqual(ids(filterTracks(i,'','','"ㄴㄴ"')),['f']);
});

test('narrowing, widening, artist/album switches and generation changes match a fresh index', () => {
    const i = index(tracks);
    const queries = ['','n','no','noto','noto s','sans noto','"noto sans"','noto sans',
        'ㅂ','ㅂㅍ','ㅂㅍㅈ','"ㅂㅍㅈ"','ᄋᄋᄋ','아이유 palette','cafe\u0301','missing'];
    const artists=['','아이유','Café','Noto Café','Sans','missing'], albums=['','Live','Palette','밤 편지'];
    for (let n=0;n<400;n++) {
        const a=artists[(n*13+Math.floor(n/7))%artists.length];
        const b=albums[(n*7+Math.floor(n/3))%albums.length];
        const q=queries[(n*17+Math.floor(n/11))%queries.length];
        assert.deepEqual(filterTracks(i,a,b,q),filterTracks(index(tracks),a,b,q));
    }
    assert.deepEqual(ids(filterTracks(index([{id:'new',title:'Noto Sans',artist:'',album:''}]),'','','noto')),['new']);
});

test('repeated or narrowed searches read only eligible candidates', () => {
    let reads=0;
    const all = Array.from({length:1000},(_,n)=>({id:String(n),get title(){reads++;return n===999?'Noto Sans':'Other'},artist:'',album:''}));
    const i=index(all);
    assert.strictEqual(filterTracks(i,'','',''),all);
    assert.equal(reads,0);
    assert.deepEqual(ids(filterTracks(i,'','','noto')),['999']);
    assert.equal(reads,1000);
    // Record actual candidate iteration through track index access.
    let accesses=0;
    i.tracks=new Proxy(all,{get(target,key){if(/^\d+$/.test(String(key)))accesses++;return Reflect.get(target,key);}});
    const result=filterTracks(i,'','','noto s');
    assert.deepEqual(ids(result),['999']);
    assert.equal(accesses,1);
    accesses=0;
    assert.strictEqual(filterTracks(i,'','','s noto'),result);
    assert.equal(accesses,0);
    assert.equal(reads,1000);
});

test('plain Enter plays only the first current committed result; IME and repeats cannot dispatch', () => {
    assert.ok(source.includes('function playSearchResult'), 'search playback shortcut is missing');
    const state={showQueue:false,libraryReady:true,visible:true,query:'noto',filtered:[tracks[2],tracks[3]],
        search:{text:'noto',inputMethodComposing:false},openDialog:{visible:false},folderDialog:{visible:false},
        removeDialog:{visible:false},playlistDialog:{visible:false},calls:[],positions:[]};
    state.startTrack=(id,replace)=>{state.calls.push([id,replace]);return true;};
    state.list={positionViewAtBeginning(){state.positions.push('begin');}};
    const Qt={Key_Return:1,Key_Enter:2,KeypadModifier:8,NoModifier:0};
    const api=new Function('state','Qt','with(state){'+source+';return {playSearchResult,handleSearchKey};}')(state,Qt);
    const press=(key=1,modifiers=0,isAutoRepeat=false)=>{const e={key,modifiers,isAutoRepeat,accepted:false};api.handleSearchKey(e);return e.accepted;};
    assert.equal(press(),true);
    assert.deepEqual(state.calls,[['c',true]]);
    assert.deepEqual(state.positions,['begin']);
    assert.equal(press(2,8,true),true);
    assert.equal(press(1,4),false);
    state.search.inputMethodComposing=true;
    assert.equal(press(),false);
    state.search.inputMethodComposing=false;
    state.search.text='new';
    press();
    state.search.text=state.query;
    for (const key of ['showQueue','openDialog','folderDialog','removeDialog','playlistDialog']) {
        if(key==='showQueue'){state.showQueue=true;press();state.showQueue=false;}
        else{state[key].visible=true;press();state[key].visible=false;}
    }
    state.libraryReady=false;press();state.libraryReady=true;
    state.filtered=[];press();
    state.filtered=[tracks[3]];state.query=state.search.text='';assert.equal(press(),false);
    assert.deepEqual(state.calls,[['c',true]]);
});
