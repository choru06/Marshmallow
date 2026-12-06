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
