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
    const block = profile.match(/^SHORTCUTS = \(([\s\S]*?)\)\r?\n#/m)[1];
    const bound = [...block.matchAll(/\("([A-Z])", "[a-z]+", "[A-Za-z]+"\)/g)].map(match => 'Super+' + match[1]);
    assert.ok(bound.length >= 9, 'profile shortcut table was found');
    const global = groups.find(group => group.id === 'global').entries;
    const listed = new Set(global.flatMap(entry => entry.keys.map(chordKey)));
    for (const chord of bound) assert.ok(listed.has(chord), chord + ' is bound but missing from the guide');
    // Everything else listed as global is one of the profile's other bindings.
    const extra = ['Super', 'Alt+Tab', 'Super+Tab', 'Alt+Shift+Tab', 'Super+Shift+Tab', 'Super+Shift+S', 'PrtSc',
        'Ctrl+Shift+Esc', 'Super+Alt+0'];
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

test('shortcut search matches action names, group names and complete key combinations', () => {
    const visible = catalog.visibleGroups({standalone:true,profileShortcuts:true});
    const ids = query => Array.from(catalog.filterGroups(visible,query).flatMap(g=>g.entries.map(e=>g.id+'/'+e.id)));
    assert.equal(catalog.filterGroups(visible,'  '),visible);
    assert.deepEqual(ids('알림 센터'),['global/notifications']);
    assert.deepEqual(ids('ＣＴＲＬ＋Ｆ'),['apps/find']);
    assert.deepEqual(ids('super + shift + s'),['global/capture-region']);
    assert.deepEqual(ids('alt super'),[], 'alternatives are not one chord');
    assert.deepEqual(ids('달력 왼쪽 화살표'),['calendar/day']);
    assert.ok(ids('달력').includes('calendar/month'));
    assert.deepEqual(ids('없는 단축키'),[]);
    assert.equal(visible.length,9);
});

test('shortcut search uses only the effective session bindings and preserves catalog identity', () => {
    const custom = catalog.visibleGroups({standalone:true,profileShortcuts:true,
        profileKeymap:{apps:'Super+Ctrl+K',files:'Super+Ctrl+F'}});
    const ids = (visible,query) => Array.from(catalog.filterGroups(visible,query).flatMap(g=>g.entries.map(e=>g.id+'/'+e.id)));
    assert.deepEqual(ids(custom,'Super+Ctrl+K'),['global/apps']);
    assert.deepEqual(ids(custom,'Super+A'),[]);
    assert.deepEqual(ids(custom,'Super+Ctrl+F'),['global/files']);
    const plasma = catalog.visibleGroups({standalone:false,profileShortcuts:false});
    assert.deepEqual(ids(plasma,'Super+E'),[]);
    assert.deepEqual(ids(plasma,'Alt+Tab'),['global/switch-next']);
    const found = catalog.filterGroups(custom,'Super+Ctrl+K');
    assert.equal(found[0].entries[0],custom[0].entries[0]);
    assert.ok(custom[0].entries.length>1);
});

test('shortcut search accepts familiar key names and unordered complete chords', () => {
    const visible = catalog.visibleGroups({standalone:true,profileShortcuts:true});
    const ids = query => Array.from(catalog.filterGroups(visible,query).flatMap(g=>g.entries.map(e=>g.id+'/'+e.id)));
    assert.deepEqual(ids('Win + E'), ['global/files']);
    assert.deepEqual(ids('윈도우 + V'), ['global/clipboard']);
    assert.deepEqual(ids('Shift + Windows + S'), ['global/capture-region']);
    assert.deepEqual(ids('Control + F'), ['apps/find']);
    assert.deepEqual(ids('PrintScreen'), ['global/capture-full']);
    assert.deepEqual(ids('Ctrl + Left'), ['island/track']);
    assert.deepEqual(ids('Shift + Alt + Tab'), ['global/switch-back']);
    assert.deepEqual(ids('Win + Win + E'), []);
    assert.deepEqual(ids('Win + Alt + Tab'), []);
    assert.deepEqual(ids('Shift + Super'), []);
    assert.deepEqual(ids('Win +'), []);
    const plasma = catalog.visibleGroups({standalone:false,profileShortcuts:false});
    assert.equal(catalog.filterGroups(plasma, 'Win + E').length, 0);
    const custom = catalog.visibleGroups({standalone:true,profileShortcuts:true,profileKeymap:{files:'Super+Ctrl+F'}});
    assert.equal(catalog.filterGroups(custom,'Win+E').length,0);
    assert.equal(catalog.filterGroups(custom,'Control+Win+F')[0].entries[0].id,'files');
});

test('niri never advertises the ungenerated modifier-only launcher shortcut', () => {
    const context = {standalone: true, profileShortcuts: true, profileBackend: 'niri',
        profileKeymap: {apps: 'Super+Ctrl+K'}};
    const global = catalog.visibleGroups(context)[0].entries;
    const apps = global.find(entry => entry.id === 'apps');
    assert.equal(apps.keys.map(chordKey).join(','), 'Super+Ctrl+K');
    assert.equal(catalog.accessibleName(apps), '앱 보관함 열기, Super + Ctrl + K 키');
    assert.equal(catalog.filterGroups(catalog.visibleGroups(context), 'Super+A').length, 0);
    context.profileKeymap = {};
    assert.equal(catalog.visibleGroups(context)[0].entries.find(e => e.id === 'apps').keys.map(chordKey).join(','), 'Super+A');
    for (const backend of ['wayfire','labwc','hyprland']) {
        context.profileBackend = backend;
        assert.equal(catalog.visibleGroups(context)[0].entries.find(e => e.id === 'apps').keys.map(chordKey).join(','), 'Super,Super+A');
    }
});

test('optional task manager and magnifier reflect actual backend capabilities', () => {
    const ids = (ctx, query) => Array.from(catalog.filterGroups(catalog.visibleGroups(ctx), query)
        .flatMap(g => g.entries.map(e => g.id + '/' + e.id)));
    for (const backend of ['wayfire','labwc','hyprland','niri','kwin','']) {
        for (const standalone of [true,false]) for (const profileShortcuts of [true,false])
            for (const taskManagerShortcut of [true,false]) for (const magnifierAvailable of [true,false]) {
                const ctx = {standalone,profileShortcuts,profileBackend:backend,taskManagerShortcut,magnifierAvailable};
                const task = standalone && profileShortcuts && taskManagerShortcut && ['wayfire','labwc','hyprland','niri'].includes(backend);
                const magnifier = standalone && profileShortcuts && magnifierAvailable && backend === 'hyprland';
                assert.deepEqual(ids(ctx,'Ctrl+Shift+Esc'),task ? ['global/task-manager'] : []);
                assert.deepEqual(ids(ctx,'Win+Alt+0'),magnifier ? ['global/magnifier-reset'] : []);
            }
    }
});
