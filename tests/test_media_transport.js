// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const logic = require("./qml_js_loader.js")("MediaQueueLogic.js");

function playback() {
    const calls = [];
    return {player: {}, trackKey: "player:track:1", playing: true, position: 30,
        canToggle: true, canPrevious: true, canNext: true, canSeek: true, calls,
        toggle() { calls.push("toggle"); }, previous() { calls.push("previous"); },
        next() { calls.push("next"); }, seekBy(offset, key) { calls.push([offset, key]); return true; }};
}
function apply(media, action, change, offset = 0) {
    const pressed = logic.transportSnapshot(media, action, offset);
    change();
    return logic.applyTransport(pressed, logic.transportSnapshot(media, action, offset));
}

test("all transport controls act once on an unchanged player and track", () => {
    const media = playback();
    for (const action of ["toggle", "previous", "next"])
        assert.equal(apply(media, action, () => {}), true);
    assert.equal(apply(media, "seekBy", () => { media.position = 31; }, -10), true);
    assert.deepEqual(media.calls, ["toggle", "previous", "next", [-10, media.trackKey]]);
});
test("a replacement player, changed track or media state cannot receive an old press", () => {
    const media = playback();
    assert.equal(apply(media, "next", () => { media.player = {}; }), false);
    assert.equal(apply(media, "seekBy", () => { media.trackKey = "player:new:1"; }, 10), false);
    const before = logic.transportSnapshot(media, "toggle", 0);
    const replacement = {...media, calls: []};
    assert.equal(logic.applyTransport(before, logic.transportSnapshot(replacement, "toggle", 0)), false);
    assert.deepEqual(media.calls, []);
});
test("external playback, capability and seek-step changes invalidate a press", () => {
    const media = playback();
    assert.equal(apply(media, "toggle", () => { media.playing = false; }), false);
    assert.equal(apply(media, "previous", () => { media.canPrevious = false; }), false);
    const before = logic.transportSnapshot(media, "seekBy", 10);
    assert.equal(logic.applyTransport(before, logic.transportSnapshot(media, "seekBy", 15)), false);
    assert.deepEqual(media.calls, []);
});
test("missing or invalid transport targets are never invoked", () => {
    const media = playback();
    for (const [target, action, offset] of [[null, "next", 0], [media, "raise", 0],
        [media, "seekBy", Infinity], [media, "seekBy", 0], [{...media, trackKey: ""}, "toggle", 0]]) {
        assert.equal(logic.transportSnapshot(target, action, offset), null);
    }
    assert.equal(logic.applyTransport(null, null), false);
    assert.deepEqual(media.calls, []);
});

function managedPlayback() {
    const media = playback(), second = {}, third = {};
    Object.assign(media, {players:[media.player,second,third],pinned:false,canRaise:true,
        cyclePlayer(){this.calls.push("cycle");},
        raisePlayer(){this.calls.push("raise");return true;},
        togglePlayerSelection(){this.calls.push("pin");return true;}});
    return {media,second,third};
}
test("player management accepts unchanged targets even as the track advances",()=>{
    const {media} = managedPlayback();
    for (const action of ["cyclePlayer","raisePlayer","togglePlayerSelection"])
        assert.equal(apply(media,action,()=>{media.trackKey += "-next";}),true);
    assert.deepEqual(media.calls,["cycle","raise","pin"]);
});
test("a different displayed player cannot receive a held management action",()=>{
    for(const action of ["cyclePlayer","raisePlayer","togglePlayerSelection"]){
        const {media,second}=managedPlayback();
        assert.equal(apply(media,action,()=>{media.player=second;}),false);
        assert.deepEqual(media.calls,[]);
    }
});
test("a changed next player or a same-name replacement cannot receive a cycle press",()=>{
    const {media,second,third}=managedPlayback();
    assert.equal(apply(media,"cyclePlayer",()=>{media.players=[media.player,third,second];}),false);
    assert.equal(apply(media,"cyclePlayer",()=>{media.players=[media.player,{},second];}),false);
    assert.deepEqual(media.calls,[]);
});
test("unrelated player changes do not cancel the same next target",()=>{
    const {media,second}=managedPlayback();
    assert.equal(apply(media,"cyclePlayer",()=>{media.players=[media.player,second,{}];}),true);
    assert.deepEqual(media.calls,["cycle"]);
});
test("pin state or raise capability changes invalidate the respective action",()=>{
    const {media}=managedPlayback();
    assert.equal(apply(media,"togglePlayerSelection",()=>{media.pinned=true;}),false);
    assert.equal(apply(media,"raisePlayer",()=>{media.canRaise=false;}),false);
    assert.deepEqual(media.calls,[]);
});
test("management without a live target or capability never runs",()=>{
    const {media}=managedPlayback();
    media.players=[media.player];media.canRaise=false;delete media.togglePlayerSelection;
    for(const action of ["cyclePlayer","raisePlayer","togglePlayerSelection"])
        assert.equal(logic.transportSnapshot(media,action,0),null);
    assert.deepEqual(media.calls,[]);
});
