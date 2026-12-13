// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/MediaPrivacyLogic.js'), 'utf8');
const logic = vm.runInNewContext(source.replace(/^\.pragma library\s*$/m, '')
    + '\n({cleanLabel, decodeSnapshot, entries, kinds, chipName, unknownNote, videoLinkCount, pollInterval})');
const plain = value => JSON.parse(JSON.stringify(value));

const reply = value => ({ok: true, value: {schema: 1, available: true, camera: [], screen: [], unclassified: 0, ...value}});

test('a valid snapshot keeps only camera and screen apps', () => {
    const snapshot = logic.decodeSnapshot(reply({camera: [{app: 'Firefox', pid: 42}], screen: [{app: null, pid: null}]}));
    assert.deepEqual(plain(snapshot), {available: true, reason: '', camera: [{app: 'Firefox', pid: 42}], screen: [{app: null, pid: null}]});
});

test('an unavailable or malformed snapshot is never read as idle', () => {
    assert.deepEqual(plain(logic.decodeSnapshot(reply({available: false, reason: 'pw-dump-missing'}))),
        {available: false, reason: 'pw-dump-missing', camera: [], screen: []});
    assert.equal(logic.decodeSnapshot(reply({available: false, reason: '/home/me'})).reason, 'unknown');
    for (const bad of [null, {ok: false, error: 'timeout'}, {ok: true}, reply({schema: 2}), reply({available: 'yes'}),
        reply({camera: null}), reply({screen: [{app: 7, pid: null}]}), reply({camera: [{app: 'a', pid: -1}]}),
        reply({camera: [{app: 'a', pid: 1.5}]}), reply({camera: Array(17).fill({app: 'a', pid: null})}), reply({camera: [null]})])
        assert.equal(logic.decodeSnapshot(bad), null, JSON.stringify(bad));
});

test('rows name each kind and app once, microphone first', () => {
    const rows = logic.entries([{app: 'Zoom', pid: 1}, {app: 'Zoom', pid: 2}],
        [{app: 'Zoom', pid: 1}], [{app: null, pid: null}, {app: '', pid: 3}]);
    assert.deepEqual(plain(rows.map(row => row.text)), ['마이크 · Zoom', '카메라 · Zoom', '화면 공유 · 확인할 수 없는 앱']);
    assert.deepEqual(plain(logic.kinds(rows)), {microphone: true, camera: true, screen: true});
    assert.equal(new Set(rows.map(row => row.key)).size, rows.length);
    assert.deepEqual(plain(logic.entries(null, undefined, 'x')), []);
    assert.deepEqual(plain(logic.kinds([])), {microphone: false, camera: false, screen: false});
});

test('app names are one readable, bounded line', () => {
    assert.equal(logic.cleanLabel('  Zoom\n\u202eMeetings\u200b '), 'Zoom Meetings');
    assert.equal(logic.cleanLabel('\u2066\u2069'), '');
    assert.equal(logic.cleanLabel(42), '');
    const long = logic.cleanLabel('가'.repeat(60));
    assert.equal(Array.from(long).length, 49);
    assert.ok(long.endsWith('…'));
    const many = Array.from({length: 12}, (_, at) => ({app: 'App ' + at, pid: null}));
    assert.equal(logic.entries(many, [], []).length, 8);
});

test('the chip says what is in use and what pressing it does', () => {
    const rows = logic.entries([], [{app: 'Cheese', pid: null}], [{app: 'OBS', pid: null}]);
    assert.equal(logic.chipName(rows, false), '카메라·화면 공유 사용 중, 앱 목록 열기');
    assert.equal(logic.chipName(rows, true), '카메라·화면 공유 사용 중, 앱 목록 닫기');
    assert.equal(logic.chipName([], false), '');
});

test('an unobservable camera or screen is said so, not hidden', () => {
    assert.equal(logic.unknownNote(false, null), '카메라와 화면 공유는 이 세션에서 확인할 수 없습니다');
    assert.equal(logic.unknownNote(true, {available: false}), '카메라와 화면 공유 사용 여부를 확인할 수 없습니다');
    assert.equal(logic.unknownNote(true, {available: true}), '');
    assert.equal(logic.unknownNote(true, null), '');
});

test('polling is quick only while video may be in use and stops when not watching', () => {
    assert.equal(logic.pollInterval(false, true, 3), 0);
    assert.equal(logic.pollInterval(true, true, 0), 5000);
    assert.equal(logic.pollInterval(true, false, 2), 10000);
    assert.equal(logic.pollInterval(true, false, 0), 30000);
});

test('only links with no audio at either end count as possible video', () => {
    const audio = {audio: {}}, video = {audio: null};
    const links = [{source: video, target: video}, {source: audio, target: audio}, {source: video, target: audio},
        {source: null, target: video}, null];
    assert.equal(logic.videoLinkCount(true, links), 1);
    assert.equal(logic.videoLinkCount(false, links), 0);
    assert.equal(logic.videoLinkCount(true, undefined), 0);
});
