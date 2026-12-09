// Execute the actual QML navigation functions without multimedia hardware.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const test = require('node:test');
const qml = fs.readFileSync(path.join(__dirname, '../qml/Music.qml'), 'utf8');
const navigation = qml.slice(qml.indexOf('    function ' + (qml.includes('function cancelNavigation') ? 'cancelNavigation' : 'startTrack')), qml.indexOf('    function shuffleUpcoming'))
    .replace(/^    on(?:Queue|RepeatMode)Changed:.*$/gm, '');
const unload = qml.slice(qml.indexOf('    function unload'), qml.indexOf('    onClosing'));
function harness(ids, current, missing, mode = 'off') {
    const calls = [], deferred = [];
    const state = {queue: ids.slice(), currentId: current, repeatMode: mode, generation: 0,
        navigationEpoch: 0, playbackMessage: '', artwork: '', filtered: [],
        get queueIndex() { return this.queue.indexOf(this.currentId); }};
    const host = {musicSource(id) {
        calls.push(id);
        return missing.includes(id) ? {ok: false, error: 'missing:' + id} : {ok: true, art: '', url: id};
    }};
    const player = {source: current, stop() {}, play() {}};
    const Qt = {callLater(fn) { deferred.push(fn); }};
    const qsTr = s => ({arg: n => s.replace('%1', n), toString: () => s});
    const api = new Function('state','host','player','Qt','qsTr',
        'with(state){' + navigation + unload + ';return {step,startTrack,unload,cancelNavigation: typeof cancelNavigation === "function" ? cancelNavigation : () => {}};}')(state,host,player,Qt,qsTr);
    const flush = () => {
        let turns = 0;
        while (deferred.length) { assert.ok(++turns <= ids.length + 1); deferred.shift()(); }
    };
    return {state,calls,deferred,player,api,flush};
}
test('next skips unavailable files without removing them', () => {
    const h = harness(['a','b','c','d'],'a',['b','c']);
    h.api.step(1); assert.deepEqual(h.calls,['b']); assert.equal(h.deferred.length,1);
    h.flush(); assert.deepEqual(h.calls,['b','c','d']); assert.equal(h.state.currentId,'d');
    assert.deepEqual(h.state.queue,['a','b','c','d']); assert.match(String(h.state.playbackMessage),/2곡/);
});
test('previous and repeat-all visit in order and stop at current', () => {
    const h = harness(['a','b','c'],'a',['c'],'all');
    h.api.step(-1); h.flush(); assert.deepEqual(h.calls,['c','b']); assert.equal(h.state.currentId,'b');
    const k = harness(['a','b','c'],'b',['a','c'],'all');
    k.api.step(1); k.flush(); assert.deepEqual(k.calls,['c','a']); assert.equal(k.state.currentId,'b');
});
test('automatic repeat-all may restart current only after others fail', () => {
    const h = harness(['a','b','c'],'a',['b','c'],'all');
    h.api.step(1,true); h.flush(); assert.deepEqual(h.calls,['b','c','a']); assert.equal(h.state.generation,1);
    const k = harness(['a'],'a',[],'all'); k.api.step(1,true); k.flush(); assert.deepEqual(k.calls,['a']);
});
test('all unavailable remains bounded even at maximum library size', () => {
    const ids = Array.from({length:1000},(_,i)=>String(i));
    const h = harness(ids,'0',ids,'all');
    h.api.step(1,true); h.flush();
    assert.equal(h.calls.length,1000); assert.equal(new Set(h.calls).size,1000);
    assert.equal(h.state.generation,0); assert.match(String(h.state.playbackMessage),/1000곡/);
});
test('direct selection reports its own error and cancels deferred navigation', () => {
    const h = harness(['a','b','c'],'a',['b']);
    h.api.step(1); assert.equal(h.api.startTrack('b',false),false); h.flush();
    assert.deepEqual(h.calls,['b','b']); assert.equal(h.state.currentId,'a'); assert.equal(h.state.playbackMessage,'missing:b');
});
test('unload, queue/repeat changes and a newer command cancel old work', () => {
    for (const change of [h=>h.api.unload(),h=>h.api.cancelNavigation(),h=>h.api.startTrack('d',false)]) {
        const h = harness(['a','b','c','d'],'a',['b']); h.api.step(1); change(h); h.flush();
        assert.ok(!h.calls.includes('c')); assert.equal(h.deferred.length,0);
    }
    const h = harness(['a','b','c'],'a',['b']); h.api.step(1); h.api.step(1); h.flush();
    assert.deepEqual(h.calls,['b','b','c']);
});
test('no-wrap boundary and detached queue do not select unrelated tracks', () => {
    for (const [ids,id] of [[['a','b'],'b'],[['a'],'a'],[['a','b'],'x']]) {
        const h=harness(ids,id,[]); h.api.step(1,true); h.flush(); assert.deepEqual(h.calls,[]);
    }
});
