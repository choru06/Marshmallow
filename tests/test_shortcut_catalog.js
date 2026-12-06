// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const catalog = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/ShortcutCatalog.js'), 'utf8')
    .replace(/^\.pragma library\s*/m, ''), catalog);
const groups = catalog.groups;
const chordKey = chord => chord.join('+');

test('every group and entry has an id, a label and at least one chord', () => {
    const groupIds = new Set();
    for (const group of groups) {
        assert.ok(group.id && !groupIds.has(group.id), 'unique group id ' + group.id);
        groupIds.add(group.id);
        assert.ok(String(group.title).trim().length > 0, 'group title ' + group.id);
        assert.ok(group.entries.length > 0, 'group has entries ' + group.id);
        const ids = new Set();
        for (const entry of group.entries) {
            assert.ok(entry.id && !ids.has(entry.id), 'unique entry id ' + group.id + '/' + entry.id);
            ids.add(entry.id);
            assert.ok(String(entry.label).trim().length > 0, 'label ' + entry.id);
            assert.ok(['any', 'standalone', 'profile'].includes(entry.needs), 'needs ' + entry.id);
            for (const chords of [entry.keys, entry.plasmaKeys].filter(Boolean)) {
                assert.ok(chords.length > 0, 'chords ' + entry.id);
                for (const chord of chords) {
                    assert.ok(chord.length > 0, 'empty chord in ' + entry.id);
                    for (const key of chord) assert.ok(String(key).trim().length > 0, 'empty key in ' + entry.id);
                }
            }
        }
    }
});

test('no chord means two things in the same group', () => {
    for (const group of groups) {
        const seen = new Map();
        for (const entry of group.entries) {
            for (const chord of entry.keys) {
                const key = chordKey(chord);
                assert.ok(!seen.has(key), group.id + ': ' + key + ' is used by ' + seen.get(key) + ' and ' + entry.id);
                seen.set(key, entry.id);
            }
        }
    }
});

test('global keys match what the generated login profile binds', () => {
    const profile = fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/session_profile.py'), 'utf8');
    const block = profile.match(/^SHORTCUTS = \(([\s\S]*?)\)\n#/m)[1];
    const bound = [...block.matchAll(/\("([A-Z])", "[a-z]+", "[A-Za-z]+"\)/g)].map(match => 'Super+' + match[1]);
    assert.ok(bound.length >= 9, 'profile shortcut table was found');
    const global = groups.find(group => group.id === 'global').entries;
    const listed = new Set(global.flatMap(entry => entry.keys.map(chordKey)));
    for (const chord of bound) assert.ok(listed.has(chord), chord + ' is bound but missing from the guide');
    // Everything else listed as global is one of the profile's other bindings.
    const extra = ['Super', 'Alt+Tab', 'Super+Tab', 'Alt+Shift+Tab', 'Super+Shift+Tab', 'Super+Shift+S', 'PrtSc'];
    for (const chord of listed) assert.ok(bound.includes(chord) || extra.includes(chord), chord + ' is not bound by the profile');
    assert.match(profile, /bindr = SUPER, Super_L/);
    assert.match(profile, /"binding_mm_region = <super> <shift> KEY_S"/);
    assert.match(profile, /bind = , Print, exec/);
});

test('accessible name reads the action, then every key', () => {
    const apps = groups[0].entries.find(entry => entry.id === 'apps');
    assert.equal(catalog.accessibleName(apps), '앱 보관함 열기, Super 또는 Super + A 키');
    const day = groups.find(group => group.id === 'calendar').entries.find(entry => entry.id === 'day');
    assert.equal(catalog.accessibleName(day), '하루씩 이동, 왼쪽 화살표 또는 오른쪽 화살표 키');
    assert.equal(catalog.chordText(['Super', 'Shift', 'S']), 'Super + Shift + S');
});

test('sessions list only the keys they actually have', () => {
    const ids = context => catalog.visibleGroups(context)
        .flatMap(group => group.entries.map(entry => group.id + '/' + entry.id));
    const full = ids({standalone: true, profileShortcuts: true});
    assert.ok(full.includes('global/files') && full.includes('global/clipboard'));
    const older = ids({standalone: true, profileShortcuts: false});
    assert.ok(!older.includes('global/files') && !older.includes('global/clipboard'));
    assert.ok(older.includes('global/controls'));

    // Arrays made inside the vm context have another Array prototype.
    const plasma = JSON.parse(JSON.stringify(catalog.visibleGroups({standalone: false, profileShortcuts: false})));
    const global = plasma.find(group => group.id === 'global');
    assert.deepEqual(global.entries.map(entry => entry.id), ['switch-next', 'switch-back', 'lock']);
    assert.deepEqual(global.entries[0].keys, [['Alt', 'Tab']]);
    assert.ok(!plasma.some(group => group.id === 'switcher'), 'the shell switcher is standalone only');
    assert.ok(plasma.some(group => group.id === 'sheet'));
});

test('the shortcut guide reads the generated custom mapping', () => {
    const context = {standalone: true, profileShortcuts: true,
        profileKeymap: {apps: "Super+Ctrl+K", files: "Super+Ctrl+F"}};
    const entries = catalog.visibleGroups(context).find(group => group.id === "global").entries;
    const keys = id => entries.find(entry => entry.id === id).keys.map(chordKey).join(",");
    assert.equal(keys("apps"), "Super,Super+Ctrl+K");
    assert.equal(keys("files"), "Super+Ctrl+F");
    assert.equal(keys("controls"), "Super+C");
});
