// SPDX-License-Identifier: MIT
// Notification history retention (알림 보관 기간) and lock-screen privacy
// (잠금 중 알림 내용 숨기기): the pure decisions behind NotifyCenter/ToastCard.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const policy = vm.createContext({});
const code = fs.readFileSync(path.join(__dirname, '../companion-shell/NotificationPolicy.js'), 'utf8');
vm.runInContext(code.replace(/^\.pragma library\s*/, ''), policy);

const CRITICAL = 2;
const MINUTE = 60000;
const ids = notes => Array.from(notes, note => note.id);

test('retention choices default to the session and reject anything else', () => {
    assert.deepEqual(Array.from(policy.retentionChoices), [0, 60, 1440, 10080]);
    for (const value of [0, 60, 1440, 10080]) assert.equal(policy.retentionMinutes(value), value);
    for (const value of [undefined, null, -60, 1, 30, 43200, '60', 60.5, NaN, Infinity, true, {}])
        assert.equal(policy.retentionMinutes(value), 0, String(value));
});

test('session retention never expires anything and schedules no check', () => {
    const notes = [{id: 1, urgency: 1}];
    const arrived = {1: 1};
    assert.deepEqual(Array.from(policy.retentionExpired(notes, arrived, [], 0, CRITICAL, 10 ** 13)), []);
    assert.equal(policy.nextRetentionDelay(notes, arrived, [], 0, CRITICAL, 10 ** 13), -1);
    assert.equal(policy.retentionCheckInterval(-1), -1);
});

test('entries older than the period expire from their last presentation', () => {
    const now = 1_000_000_000_000;
    const notes = [{id: 1, urgency: 1}, {id: 2, urgency: 1}, {id: 3, urgency: 0}];
    const arrived = {1: now - 61 * MINUTE, 2: now - 59 * MINUTE, 3: now - 60 * MINUTE};
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 60, CRITICAL, now)), [1, 3]);
    // A replacement moves the arrival time forward and keeps the entry.
    arrived[1] = now - MINUTE;
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 60, CRITICAL, now)), [3]);
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 1440, CRITICAL, now)), []);
});

test('critical, resident, transient and on-screen notes keep their lifetime', () => {
    const now = 5_000_000_000_000;
    const old = now - 8 * 24 * 60 * MINUTE;
    const critical = {id: 1, urgency: CRITICAL};
    const resident = {id: 2, urgency: 1, resident: true};
    const transientNote = {id: 3, urgency: 1, transient: true};
    const popup = {id: 4, urgency: 1};
    const ordinary = {id: 5, urgency: 1};
    const notes = [critical, resident, transientNote, popup, ordinary];
    const arrived = {1: old, 2: old, 3: old, 4: old, 5: old};
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [popup], 10080, CRITICAL, now)), [5]);
    // Once the popup has left the screen it ages out like any other entry.
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 10080, CRITICAL, now)), [4, 5]);
});

test('unpresented entries and a clock moved backwards never expire', () => {
    const now = 2_000_000_000_000;
    const notes = [{id: 1, urgency: 1}, {id: 2, urgency: 1}, {id: 3, urgency: 1}];
    const arrived = Object.create(null);
    arrived[2] = now + 3 * 60 * MINUTE;   // recorded before the clock went back
    arrived[3] = 'yesterday';
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 60, CRITICAL, now)), []);
    assert.deepEqual(ids(policy.retentionExpired(notes, arrived, [], 60, CRITICAL, NaN)), []);
    // An inherited key is not an arrival time.
    const inherited = Object.create({1: 1});
    assert.deepEqual(ids(policy.retentionExpired(notes, inherited, [], 60, CRITICAL, now)), []);
});

test('one light wakeup at the next deadline, bounded to a minute and an hour', () => {
    const now = 3_000_000_000_000;
    const notes = [{id: 1, urgency: 1}, {id: 2, urgency: 1}, {id: 3, urgency: CRITICAL}];
    const arrived = {1: now - 50 * MINUTE, 2: now - 10 * MINUTE, 3: now - 59 * MINUTE};
    assert.equal(policy.nextRetentionDelay(notes, arrived, [], 60, CRITICAL, now), 10 * MINUTE);
    assert.equal(policy.retentionCheckInterval(10 * MINUTE), 10 * MINUTE);
    // Already due: the next check is soon but never a busy loop.
    arrived[1] = now - 2 * 60 * MINUTE;
    assert.equal(policy.nextRetentionDelay(notes, arrived, [], 60, CRITICAL, now), 0);
    assert.equal(policy.retentionCheckInterval(0), MINUTE);
    // A seven-day period still re-checks hourly, so a suspend cannot overshoot.
    assert.equal(policy.retentionCheckInterval(7 * 24 * 60 * MINUTE), 60 * MINUTE);
    assert.equal(policy.nextRetentionDelay([notes[2]], arrived, [], 60, CRITICAL, now), -1);
    assert.equal(policy.nextRetentionDelay([], arrived, [], 60, CRITICAL, now), -1);
});

test('a locked presentation shows only the generic line, never content', () => {
    const note = {
        id: 1, appName: '메신저', summary: '<b>민아</b>', body: '비밀번호는 1234입니다',
        image: 'file:///tmp/photo.png', appIcon: 'org.example.chat', desktopEntry: 'org.example.chat',
        actions: [{identifier: 'default', text: '열기'}, {identifier: 'reply', text: '민아에게 답장'},
            {identifier: 'blank', text: ''}]
    };
    assert.equal(policy.lockedSummary, '새 알림');
    assert.equal(policy.presentedSummary(note, true), '새 알림');
    assert.equal(policy.presentedBody(note, true), '');
    assert.equal(policy.presentedCopyText(note, true), '');
    assert.deepEqual(Array.from(policy.presentedActionIndexes(note, true)), []);
    // Only the app's own icon identifies it; the sender's picture is content.
    assert.deepEqual(Array.from(policy.presentedImageCandidates(note, true)), ['org.example.chat', 'org.example.chat']);
    assert.ok(!Array.from(policy.presentedImageCandidates(note, true)).includes(note.image));
});

test('unlocking restores the ordinary presentation', () => {
    const note = {id: 1, summary: '<b>민아</b>', body: '내일 봐요', image: 'file:///tmp/a.png', appIcon: 'chat',
        desktopEntry: '', actions: [{identifier: 'default', text: '열기'}, {identifier: 'reply', text: '답장'}]};
    assert.equal(policy.presentedSummary(note, false), '민아');
    assert.equal(policy.presentedBody(note, false), '내일 봐요');
    assert.equal(policy.presentedCopyText(note, false), '민아\n내일 봐요');
    assert.deepEqual(Array.from(policy.presentedActionIndexes(note, false)), [1]);
    assert.deepEqual(Array.from(policy.presentedImageCandidates(note, false)), ['file:///tmp/a.png', 'chat', '']);
    assert.equal(policy.presentedSummary(null, false), '');
    assert.deepEqual(Array.from(policy.presentedImageCandidates(null, true)), []);
});
