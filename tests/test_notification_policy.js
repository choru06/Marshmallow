// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const policy = vm.createContext({});
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/NotificationPolicy.js'), 'utf8');
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), policy);

test('normal history is bounded without expiring resident, critical or visible notifications', () => {
    const notes = Array.from({length: 110}, (_, id) => ({id, urgency: 1}));
    notes[0].resident = true;
    notes[1].urgency = 2;
    notes[2].transient = true;
    const popups = [notes[3], notes[109]];
    const expired = Array.from(policy.expiredHistory(notes, popups, 100, 2));
    assert.deepEqual(expired.map(note => note.id), [4, 5, 6, 7, 8]);
    assert.equal(policy.expiredHistory(notes.slice(0, 20), popups, 100, 2).length, 0);
});

test('arrival timestamps are pruned when a notification closes', () => {
    const times = {1: 100, 2: 200, 3: 300};
    const retained = policy.retainedTimes([{id: 2}, {id: 4}], times);
    assert.deepEqual(Object.keys(retained), ['2']);
    assert.equal(retained[2], 200);
    assert.deepEqual(times, {1: 100, 2: 200, 3: 300});
});

test('popup timeouts use milliseconds and preserve the no-expiry hint', () => {
    assert.equal(policy.popupDuration(5000), 5000);
    assert.equal(policy.popupDuration(0), 0);
    assert.equal(policy.popupDuration(-1), 5000);
    assert.equal(policy.popupDuration(500), 2000);
    assert.equal(policy.popupDuration(1e12), 2147483647);
    assert.equal(policy.popupDuration(NaN), 5000);
});

test('local image paths are encoded without losing spaces, percent signs, Korean or hashes', () => {
    const encoded = 'file:///tmp/%ED%95%9C%EA%B8%80%20%23%20100%25.png';
    assert.equal(policy.safeImageSource('/tmp/한글 # 100%.png'), encoded);
    assert.equal(policy.safeImageSource(encoded), encoded);
    assert.equal(policy.safeImageSource('file:/tmp/a%20b.png'), 'file:///tmp/a%20b.png');
    assert.equal(policy.safeImageSource('file://localhost/tmp/a%23b.png'), 'file:///tmp/a%23b.png');
    assert.equal(policy.safeImageSource('image://icon//tmp/a b.png'), 'file:///tmp/a%20b.png');
});

test('only known local Quickshell image providers are accepted', () => {
    for (const value of ['image://qsimage/12/3', 'image://qspixmap/123', 'image://icon/org.kde.dolphin'])
        assert.equal(policy.safeImageSource(value), value);
    for (const value of ['image://network/https://example.com/pixel', 'image://icon/https://example.com/pixel'])
        assert.equal(policy.safeImageSource(value), '');
});

test('notification image and icon inputs cannot trigger network or data URL loading', () => {
    for (const value of ['https://example.com/pixel', 'HTTP://example.com/a.png', 'data:image/svg+xml,<svg/>',
        'file://example.com/a.png', '//example.com/a.png', 'file:////example.com/a.png',
        'file:///tmp/%00.png', '/tmp/a\u0000.png', 'file:///tmp/bad%ZZ.png', 'relative/picture.png']) {
        assert.equal(policy.safeImageSource(value), '', value);
        assert.equal(policy.isIconName(value), false, value);
    }
    assert.equal(policy.isIconName('org.kde.dolphin'), true);
    assert.equal(policy.isIconName('dialog-information-symbolic'), true);
});

test('notification text decodes named and numeric references once', () => {
    assert.equal(policy.cleanText('Don&#39;t &#x2603; &#34;hi&#34;'), 'Don\'t ☃ "hi"');
    assert.equal(policy.cleanText('a<br/>b <b>bold</b> &amp;lt;'), 'a\nb bold &lt;');
    assert.equal(policy.cleanText('&#0; &#x110000; &#xD800; &unknown;'), '&#0; &#x110000; &#xD800; &unknown;');
    assert.equal(policy.cleanText(null), '');
});


test("quiet mode retracts ordinary popups and expires only transient ordinary notes",()=>{
    const normal={id:1,urgency:1},transient={id:2,urgency:1,transient:true},urgent={id:3,urgency:2,transient:true};
    const plan=policy.quietPopups([normal,transient,urgent],2);
    assert.deepEqual(Array.from(plan.retained),[urgent]);
    assert.deepEqual(Array.from(plan.expire),[transient]);
});

test('critical popups stay above ordinary arrivals, with stable order and a bounded stack', () => {
    const urgent = {id: 1, urgency: 2};
    const notes = Array.from({length: 6}, (_, i) => ({id: i + 2, urgency: 1}));
    let retained = [urgent];
    for (const note of notes) {
        const plan = policy.popupPlan(retained, note, 4, 2, false);
        retained = Array.from(plan.retained);
        assert.equal(plan.expire.length, 0);
    }
    assert.deepEqual(retained.map(note => note.id), [1, 7, 6, 5]);
    const update = policy.popupPlan(retained, notes[4], 4, 2, false);
    assert.deepEqual(Array.from(update.retained), retained);
});

test('overflow preserves history and expires only transient notes, including a rejected arrival', () => {
    const critical = Array.from({length: 4}, (_, i) => ({id: i, urgency: 2}));
    const ordinary = {id: 5, urgency: 1};
    const transient = {id: 6, urgency: 1, transient: true};
    for (const note of [ordinary, transient]) {
        const plan = policy.popupPlan(critical, note, 4, 2, false);
        assert.deepEqual(Array.from(plan.retained), critical);
        assert.deepEqual(Array.from(plan.expire), note.transient ? [note] : []);
    }
    const next = {id: 7, urgency: 2};
    assert.deepEqual(Array.from(policy.popupPlan(critical, next, 4, 2, false).retained), [next, ...critical.slice(0, 3)]);
    const replaced = policy.popupPlan([ordinary, transient], next, 2, 2, false);
    assert.deepEqual(Array.from(replaced.retained), [next, ordinary]);
    assert.deepEqual(Array.from(replaced.expire), [transient]);
});

test('changing urgency respects quiet mode and preserves ordinary history', () => {
    const note = {id: 1, urgency: 2};
    const ordinary = {id: 2, urgency: 1};
    assert.deepEqual(Array.from(policy.popupPlan([ordinary], note, 4, 2, true).retained), [note]);
    note.urgency = 1;
    const plan = policy.popupPlan([note], note, 4, 2, true);
    assert.equal(plan.retained.length, 0);
    assert.equal(plan.expire.length, 0);
    note.transient = true;
    assert.deepEqual(Array.from(policy.popupPlan([note], note, 4, 2, true).expire), [note]);
});
