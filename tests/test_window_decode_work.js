// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const ctx = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/StandaloneLogic.js'), 'utf8').replace(/^\.pragma library\s*/m, ''), ctx);
const capabilities = ['window-list','workspace-list','workspace-focus','window-workspace-membership','window-move-workspace-ref'];
const workspaces = Array.from({length:9}, (_,i)=>({id:'marshmallow:'+(i+1),index:i+1,name:String(i+1),output:null,active:i===0,focused:i===0}));
const row = (i, ref='marshmallow:9')=>({id:'ext-toplevel:'+i,appId:'blender',output:null,active:false,workspaceRef:ref});
const snapshot = windows=>({version:1,ok:true,backend:'ext-toplevel',sessionEpoch:1,outputs:[],capabilities,workspaces,windows});
const plain = value=>JSON.parse(JSON.stringify(value));

test('window membership checks read each reference at most twice per snapshot', ()=>{
    let reads=0;
    const windows=Array.from({length:256}, (_,i)=>({...row(i+1),get workspaceRef(){reads++;return 'marshmallow:9';}}));
    const result=ctx.decodeValue(snapshot(windows));
    assert.ok(result);
    assert.equal(result.windows.length,256);
    assert.ok(result.windows.every(w=>w.workspaceRef==='marshmallow:9'));
    assert.ok(reads<=512, `read ${reads} workspace references`);
});

test('membership remains atomic and unsupported fields are rejected', ()=>{
    const valid=ctx.decodeValue(snapshot([row(1),row(2,'marshmallow:1')]));
    assert.deepEqual(plain(valid.capabilities),capabilities);
    for (const invalid of [undefined,null,'marshmallow:0','marshmallow:10',{},9]) {
        const result=ctx.decodeValue(snapshot([row(1),{...row(2),workspaceRef:invalid}]));
        assert.ok(result);
        assert.deepEqual(plain(result.capabilities),capabilities.slice(0,3));
        assert.ok(result.windows.every(w=>!Object.hasOwn(w,'workspaceRef')));
    }
    for (const flag of ['minimized','minimizable','maximized','fullscreen','maximizable','fullscreenable','closeable','geometry','urgent'])
        assert.equal(ctx.decodeValue(snapshot([{...row(1),[flag]:false}])),null,flag);
    assert.equal(ctx.decodeValue(snapshot([row(1),row(1)])),null);
    assert.deepEqual(plain(ctx.decodeValue(snapshot([])).capabilities),capabilities);
});

test('backend-specific ID rules and native window state stay unchanged', ()=>{
    const cases = [['hyprland','0xabc','0xZZ'],['niri','niri:0','niri:-1'],['wayfire','wayfire:0','wayfire:-1'],
        ['labwc','labwc:1','labwc:0'],['kwin','kwin:{12345678-1234-1234-1234-123456789abc}','kwin:bad']];
    for (const [backend,id,bad] of cases) {
        const w={id,appId:'blender',output:'DP-1',active:true,minimized:false,maximized:true};
        const v={version:1,ok:true,backend,outputs:['DP-1'],capabilities:['window-list'],windows:[w]};
        const result=ctx.decodeValue(v);
        assert.equal(result.windows[0].id,id);
        assert.equal(result.windows[0].maximized,true);
        assert.equal(result.activeAppId,'blender');
        assert.equal(ctx.decodeValue({...v,windows:[{...w,id:bad}]}),null);
    }
});
