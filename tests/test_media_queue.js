// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const logic = require("./qml_js_loader.js")("MediaQueueLogic.js");
const modes = {none: 0, playlist: 2, track: 1};
function player(values = {}) {
    return {canControl: true, shuffleSupported: true, shuffle: false,
        loopSupported: true, loopState: modes.none, ...values};
}
test("shuffle distinguishes unsupported from disabled and validates the observed state", () => {
    const p = player();
    assert.equal(logic.shuffleValue(p), false);
    assert.equal(logic.changeShuffle(p, p, false), true);
    assert.equal(p.shuffle, true);
    assert.equal(logic.changeShuffle(p, p, false), false);
    assert.equal(logic.changeShuffle(p, p, true), true);
    assert.equal(p.shuffle, false);
    for (const unsupported of [null, player({canControl: false}), player({shuffleSupported: false}),
        player({shuffle: 1}), player({shuffle: undefined})]) {
        assert.equal(logic.shuffleValue(unsupported), null);
        assert.equal(logic.changeShuffle(unsupported, unsupported, false), false);
    }
});
test("repeat cycles off, playlist, track, off using symbolic enum values", () => {
    const p = player();
    for (const [before, after, value] of [["none", "playlist", 2], ["playlist", "track", 1], ["track", "none", 0]]) {
        assert.equal(logic.loopMode(p, modes), before);
        assert.equal(logic.changeLoop(p, p, before, modes), true);
        assert.equal(p.loopState, value);
        assert.equal(logic.loopMode(p, modes), after);
        assert.equal(logic.changeLoop(p, p, before, modes), false);
    }
});
test("unavailable, malformed or read-only repeat is never written", () => {
    for (const p of [null, player({canControl: false}), player({loopSupported: false}),
        player({loopState: 99}), player({loopState: undefined})]) {
        assert.equal(logic.loopMode(p, modes), null);
        assert.equal(logic.changeLoop(p, p, "none", modes), false);
    }
});
test("a replaced player and an invalid observed value cannot receive an old gesture", () => {
    const first = player(), second = player();
    assert.equal(logic.changeShuffle(second, first, false), false);
    assert.equal(logic.changeLoop(second, first, "none", modes), false);
    assert.equal(logic.changeShuffle(first, first, 0), false);
    assert.equal(logic.changeLoop(first, first, "invalid", modes), false);
    assert.equal(second.shuffle, false);
    assert.equal(second.loopState, modes.none);
});

test("selection never transfers an explicit or recent choice to a recycled bus name", () => {
    const first = {dbusName:"first",isPlaying:true};
    const old = {dbusName:"second",isPlaying:false};
    const replacement = {...old};
    assert.equal(logic.selectedPlayer([first,old],old,null,""),old);
    assert.equal(logic.selectedPlayer([first,replacement],old,null,"second"),first);
    assert.equal(logic.selectedPlayer([first,replacement],null,old,"second"),first);
    assert.equal(logic.selectedPlayer([first,replacement],replacement,null,""),replacement);
    assert.equal(logic.selectedPlayer([],old,old,"second"),null);
    first.isPlaying = false;
    assert.equal(logic.selectedPlayer([first,replacement],null,null,"second"),replacement);
});
test("a newly playing instance takes over even when its bus name was already playing", () => {
    const recent = {dbusName:"first"}, old = {dbusName:"second"}, replacement = {...old};
    assert.equal(logic.hasNewPlayback([old],recent,[old]),false);
    assert.equal(logic.hasNewPlayback([recent,old],recent,[old]),false);
    assert.equal(logic.hasNewPlayback([replacement],recent,[old]),true);
    assert.equal(logic.hasNewPlayback([],recent,[old]),false);
    assert.equal(logic.hasNewPlayback([replacement],null,[old]),false);
});

test('large playback snapshots still compare live instance identity, not reused names', () => {
    const playing = Array.from({length:20},(_,i)=>({dbusName:'p'+i,isPlaying:true}));
    assert.equal(logic.hasNewPlayback(playing,playing[0],playing),false);
    assert.equal(logic.hasNewPlayback(playing,playing[0],playing.slice(0,19)),true);
    assert.equal(logic.hasNewPlayback(playing,playing[0],playing.slice(1)),false);
    assert.equal(logic.hasNewPlayback(playing.slice(0,19).concat({...playing[19]}),playing[0],playing),true);
    assert.equal(logic.hasNewPlayback(playing,null,playing),false);
});
