// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function load(name) {
    const context = vm.createContext({});
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', name), 'utf8');
    vm.runInContext(source.replace(/^\.pragma library\s*/, ''), context);
    return context;
}
// The persisted app lists and memo go through SettingsSchema (Config.qml's schema); SettingsLogic.js is unused.
const settings = require('./qml_js_loader')('SettingsSchema.js');
const queue = load('ActionQueue.js');
const plain = value => JSON.parse(JSON.stringify(value));

test('saved app IDs are unique, bounded and preserve the first spelling and order', () => {
    const values = ['org.KDE.dolphin', 'org.KDE.dolphin', null, '../bad/path', '',
        'firefox', 'x'.repeat(121), 'kate', 'konsole'];
    assert.deepEqual(plain(settings.appIds(values, [], 3)), ['org.KDE.dolphin', 'firefox', 'kate']);
    assert.deepEqual(plain(settings.appIds(['Editor', 'editor'], [], 8)), ['Editor', 'editor'], 'desktop file IDs are case sensitive');
    const defaults = ['firefox'];
    const restored = settings.appIds(null, defaults, 8);
    restored.push('kate');
    assert.deepEqual(defaults, ['firefox'], 'default list is never aliased');
    assert.deepEqual(plain(settings.appIds([], defaults, 8)), [], 'an intentionally empty dock is respected');
});

test('memo persistence preserves Korean and complete emoji at the size boundary', () => {
    assert.equal(settings.memoText('한글 메모 🍓'), '한글 메모 🍓');
    assert.equal(settings.memoText('가'.repeat(2001)), '가'.repeat(2000));
    assert.equal(settings.memoText('가'.repeat(1999) + '🍓'), '가'.repeat(1999));
    assert.equal(settings.memoText('가'.repeat(1998) + '🍓'), '가'.repeat(1998) + '🍓');
    assert.equal(settings.memoText({text: 'invalid'}), '');
});

test('consecutive slider updates coalesce without reordering mute or other actions', () => {
    const original = [['volume', '20']];
    let pending = queue.append(original, 'volume', '80', 8);
    assert.deepEqual(plain(pending), [['volume', '80']]);
    assert.deepEqual(original, [['volume', '20']], 'input queue remains unchanged');
    pending = queue.append(pending, 'sound', 'mute', 8);
    pending = queue.append(pending, 'volume', '25', 8);
    assert.deepEqual(plain(pending), [['volume', '80'], ['sound', 'mute'], ['volume', '25']]);
});

test('a full queue still accepts the latest level but rejects unrelated extra work', () => {
    const pending = [['home', ''], ['brightness', '20']];
    assert.equal(queue.append(pending, 'wifi', 'on', 2), null);
    assert.deepEqual(plain(queue.append(pending, 'brightness', '90', 2)), [['home', ''], ['brightness', '90']]);
});

test('malformed or unrelated helper output becomes a controlled failure', () => {
    for (const output of ['', 'null', '[]', '42', '"text"', '{"ok":"true"}', 'traceback'])
        assert.deepEqual(plain(queue.response(output)), {ok: false}, output);
    assert.deepEqual(plain(queue.response('{"ok":true,"value":{"brightness":70}}')),
        {ok: true, value: {brightness: 70}});
});
