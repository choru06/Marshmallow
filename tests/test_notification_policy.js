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

test('keyed patches keep surviving rows and reach the requested order', () => {
    const apply = (rows, next) => {
        const result = rows.slice();
        for (const step of policy.keyedPatch(rows, next)) {
            if (step.op === 'remove') result.splice(step.index, 1);
            else if (step.op === 'move') result.splice(step.to, 0, result.splice(step.from, 1)[0]);
            else result.splice(step.index, 0, step.key);
        }
        return result;
    };
    assert.deepEqual(Array.from(policy.keyedPatch(['a', 'b'], ['c', 'a', 'b'])).map(step => step.op), ['insert']);
    assert.deepEqual(Array.from(policy.keyedPatch(['a', 'b', 'c'], ['a', 'c'])).map(step => step.op), ['remove']);
    assert.equal(policy.keyedPatch(['a', 'b'], ['a', 'b']).length, 0);
    const cases = [[[], ['x', 'y']], [['a', 'b', 'c'], ['c', 'b', 'a']], [['a', 'b', 'c', 'd'], ['e', 'd', 'b']],
                   [['a', 'b'], ['b', 'b', 'a']], [['a'], []]];
    for (const [rows, next] of cases)
        assert.deepEqual(apply(rows, next), Array.from(new Set(next)));
});
