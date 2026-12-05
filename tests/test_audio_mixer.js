// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/AudioMixerLogic.js'), 'utf8');
const logic = vm.createContext({});
vm.runInContext(code.replace(/^\s*\.pragma library\s*$/m, ''), logic);

function stream(id, extra = {}) {
    return {id, isSink:false, isStream:true, ready:true, audio:{volume:0.4, muted:false},
        properties:{'application.name':'Browser'}, ...extra};
}

test('only audio playback streams are selected, not devices or capture streams', () => {
    const a = stream(1), b = stream(2, {isSink:true}), c = stream(3, {isStream:false}),
        d = stream(4, {audio:null}), e = stream(5, {ready:false}), f = stream(0);
    const nodes = [a,b,c,d,e,f,null,stream(1)];
    assert.deepEqual(Array.from(logic.playbackNodes(true, nodes), n => n.id), [5]);
    assert.deepEqual(Array.from(logic.playbackNodes(true, [a,b,c,d,e,f,null]), n => n.id), [1,5]);
    assert.equal(logic.playbackNodes(false, nodes).length, 0);
});

test('tokens survive unrelated graph updates and never target a reused numeric ID', () => {
    const a = stream(1), b = stream(2), c = stream(3), replacement = stream(2);
    const first = logic.reconcile([], [a,b], 1);
    const second = logic.reconcile(first.entries, [c,b,a], first.nextToken);
    assert.deepEqual(Array.from(second.entries, e => e.token), [1,2,3]);
    assert.equal(logic.resolve(second.entries, [a,b,c], 2), b);
    assert.equal(logic.resolve(second.entries, [a,replacement,c], 2), null);
    const third = logic.reconcile(second.entries, [a,replacement,c], second.nextToken);
    assert.deepEqual(Array.from(third.entries, e => e.token), [1,3,4]);
    assert.equal(logic.resolve(third.entries, [a,replacement,c], 2), null);
    assert.equal(logic.resolve(third.entries, [a,replacement,c], 4), replacement);
});

test('volume and mute writes affect only the selected live playback stream', () => {
    const a = stream(1), b = stream(2, {audio:{volume:0.7,muted:true}});
    const result = logic.reconcile([], [a,b], 1);
    assert.equal(logic.apply(true,true,[a,b],result.entries,2,'volume',25), true);
    assert.equal(b.audio.volume, 0.25);
    assert.equal(b.audio.muted, true);
    assert.equal(logic.apply(true,true,[a,b],result.entries,2,'mute',false), true);
    assert.equal(b.audio.muted, false);
    assert.equal(b.audio.volume, 0.25);
    assert.equal(a.audio.volume, 0.4);
    assert.equal(a.audio.muted, false);
});

test('stale, unready, hidden and invalid requests fail closed without writes', () => {
    const a = stream(1), b = stream(2), replacement = stream(2);
    const {entries} = logic.reconcile([], [a,b], 1);
    for (const [shown,ready,nodes,token,verb,arg] of [
        [false,true,[a,b],2,'volume',90], [true,false,[a,b],2,'volume',90],
        [true,true,[a,replacement],2,'volume',90], [true,true,[a],2,'mute',true],
        [true,true,[a,b],3,'volume',90], [true,true,[a,b],2,'volume',101],
        [true,true,[a,b],2,'volume',-1], [true,true,[a,b],2,'volume',NaN],
        [true,true,[a,b],2,'volume','25'], [true,true,[a,b],2,'mute','true'],
        [true,true,[a,b],2,'route',2]
    ]) assert.equal(logic.apply(shown,ready,nodes,entries,token,verb,arg), false);
    b.ready = false;
    assert.equal(logic.apply(true,true,[a,b],entries,2,'mute',true), false);
    b.ready = true;
    b.isSink = true;
    assert.equal(logic.apply(true,true,[a,b],entries,2,'mute',true), false);
    assert.equal(b.audio.volume, 0.4);
    assert.equal(b.audio.muted, false);
    assert.equal(replacement.audio.volume, 0.4);
    const blocked = stream(3, {audio:Object.freeze({volume:0.4,muted:false})});
    const next = logic.reconcile([], [blocked], 1);
    assert.equal(logic.apply(true,true,[blocked],next.entries,1,'volume',80), false);
});

test('observed values and labels are bounded, with duplicate names distinguishable', () => {
    const a = stream(1), b = stream(2, {audio:{volume:1.35,muted:true}}),
        c = stream(3, {properties:{'application.name':'  <b>App</b>\u202e\n  '}}),
        d = stream(4, {ready:false});
    const entries = logic.reconcile([], [a,b,c,d], 1).entries;
    assert.equal(logic.label(entries,1), 'Browser · 재생 1');
    assert.equal(logic.label(entries,2), 'Browser · 재생 2');
    assert.equal(logic.label(entries,3), '<b>App</b>');
    assert.equal(logic.level(b), 135);
    assert.equal(logic.level(d), -1);
    a.audio.volume = NaN;
    assert.equal(logic.level(a), -1);
});
