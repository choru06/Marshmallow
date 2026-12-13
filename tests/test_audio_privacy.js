// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/AudioPrivacyLogic.js'), 'utf8');
const logic = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '') + '\n({inputLinks, activeStreams, inputApps})');

const node = (id, isSink, isStream, audio = true) => ({id, isSink, isStream, audio: audio ? {} : null});
const mic = node(1, false, false), usb = node(2, false, false), speaker = node(3, true, false);
const player = node(4, false, true), rec = node(5, true, true), rec2 = node(6, true, true);
const camera = node(7, false, false, false), video = node(8, true, true, false);
const link = (source, target, state = 6) => ({source, target, state});
const cases = [
    ['active microphone input', true, [link(mic, rec)], 1],
    ['stereo channels count once', true, [link(mic, rec), link(mic, rec)], 1],
    ['multiple sources into one stream count once', true, [link(mic, rec), link(usb, rec)], 1],
    ['nondefault source and multiple capture streams', true, [link(usb, rec), link(mic, rec2)], 2],
    ['idle graph is zero', true, [], 0],
    ['paused or unknown state is not active', true, [link(mic, rec, 5), link(mic, rec2, 0), {source: mic, target: rec}], 0],
    ['output playback and monitor links excluded', true, [link(player, speaker), link(speaker, rec)], 0],
    ['video and non-audio streams excluded', true, [link(camera, video), link(mic, video)], 0],
    ['hardware and stream loopbacks excluded', true, [link(mic, speaker), link(player, rec)], 0],
    ['unavailable graph never reports a stale active stream', false, [link(mic, rec)], 0],
    ['invalid endpoints are ignored', true, [null, {}, link(null, rec), link(mic, null), link(mic, node(0, true, true)), link(mic, node('7', true, true))], 0],
    ['muted capture remains an active connection', true, [link({...mic, audio: {muted: true}}, rec)], 1],
];
for (const [name, ready, links, expected] of cases) test(name, () => {
    assert.equal(logic.activeStreams(ready, links, 6), expected);
});
test('missing active enum never matches an unknown link state', () => {
    assert.equal(logic.activeStreams(true, [{source: mic, target: rec}], undefined), 0);
});
test('observer binds only capture candidate links, regardless of their current state', () => {
    const pending = link(mic, rec, 5), active = link(usb, rec2);
    assert.deepEqual(Array.from(logic.inputLinks([pending, link(player, speaker), active])), [pending, active]);
});

test('capture apps come from each active stream once, without guessing a name', () => {
    const zoom = {...rec, properties: {'application.name': 'Zoom', 'application.process.id': '321'}};
    const cli = {...rec2, properties: {'application.process.binary': '/usr/bin/arecord', 'application.process.id': 0}};
    const bare = node(9, true, true);
    const plain = value => JSON.parse(JSON.stringify(value));
    assert.deepEqual(plain(logic.inputApps([link(mic, zoom), link(usb, zoom), link(mic, cli), link(mic, bare)], 6)),
        [{app: 'Zoom', pid: 321}, {app: 'arecord', pid: null}, {app: null, pid: null}]);
    assert.deepEqual(plain(logic.inputApps([link(mic, zoom, 5), link(player, speaker)], 6)), []);
    assert.deepEqual(plain(logic.inputApps([link(mic, zoom)], undefined)), []);
    assert.deepEqual(plain(logic.inputApps([link(mic, {...rec, properties: {'application.name': '  '}})], 6)), [{app: null, pid: null}]);
});
