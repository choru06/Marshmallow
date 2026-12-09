const assert = require('node:assert/strict');
const {test} = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname,'../qml/Music.qml'),'utf8');

function fixture(source) {
    const a = {id:'a',name:'A',trackIds:['one','two']};
    const b = {id:'b',name:'B',trackIds:['three']};
    const state={playlists:[a,b],playlistDialog:{visible:true,selectedId:'a',deleteId:'',
        close(){this.visible=false}},playlistName:{inputMethodComposing:false},host:{musicBusy:false},
        currentId:'one',queue:['old'],showQueue:false,unloads:0,unload(){this.unloads++;this.currentId=''}};
    const names=['playlistById','playlistIntent','samePlaylistIntent','playlistLoadIntent','loadPlaylist'];
    const body=names.map(name=>{
        const start=source.indexOf('    function '+name+'(');
        return start<0?'':source.slice(start,source.indexOf('\n    }',start)+6);
    }).join('\n');
    const api=new Function('state','with(state){'+body+';return {playlistLoadIntent:typeof playlistLoadIntent==="function"?playlistLoadIntent:()=>null,loadPlaylist:typeof loadPlaylist==="function"?loadPlaylist:()=>false}}')(state);
    return {a,b,state,api};
}

test('load follows selected ID through a reorder and preserves playing track when present',()=>{
    const {a,b,state,api}=fixture(source);
    const expected=api.playlistLoadIntent();
    assert.deepEqual(expected,a);
    state.playlists=[b,{...a,trackIds:a.trackIds.slice()}];
    assert.equal(api.loadPlaylist(expected),true);
    assert.deepEqual(state.queue,['one','two']);
    assert.equal(state.currentId,'one');
    assert.equal(state.unloads,0);
    assert.equal(state.showQueue,true);
    assert.equal(state.playlistDialog.visible,false);
    assert.notEqual(state.queue,a.trackIds);
});

test('held load rejects rename, reordered contents, deletion, duplicate ID or changed selection',()=>{
    for(const mutate of [
        f=>f.state.playlists=[{...f.a,name:'changed'},f.b],
        f=>f.a.trackIds.reverse(),
        f=>f.state.playlists=[f.b],
        f=>f.state.playlists=[f.a,{...f.a},f.b],
        f=>f.state.playlistDialog.selectedId='b',
        f=>f.state.host.musicBusy=true,
        f=>f.state.playlistName.inputMethodComposing=true,
        f=>f.state.playlistDialog.visible=false,
        f=>f.state.playlistDialog.deleteId='a'
    ]){
        const f=fixture(source), expected=f.api.playlistLoadIntent();
        assert.ok(expected);
        mutate(f);
        assert.equal(f.api.loadPlaylist(expected),false);
        assert.deepEqual(f.state.queue,['old']);
        assert.equal(f.state.currentId,'one');
        assert.equal(f.state.unloads,0);
    }
});
test('new explicit selection can load another playlist and unload only the excluded track',()=>{
    const {state,api}=fixture(source);
    state.playlistDialog.selectedId='b';
    const expected=api.playlistLoadIntent();
    assert.equal(api.loadPlaylist(expected),true);
    assert.deepEqual(state.queue,['three']);
    assert.equal(state.currentId,'');
    assert.equal(state.unloads,1);
    assert.equal(api.loadPlaylist(expected),false);
});
