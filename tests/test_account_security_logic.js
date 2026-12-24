// SPDX-License-Identifier: MIT
// Settings → 계정 and 키 저장소 only word what the daemon observed. Other
// people are counted, never named, and a host tool opens only through a
// desktop entry that runs exactly the command the daemon listed.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');

function load(name) {
    const context = vm.createContext({});
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', name), 'utf8');
    vm.runInContext(source.replace(/^\.pragma library\s*/m, ''), context);
    return context;
}
const accounts = load('AccountsLogic.js');
const keyring = load('KeyringLogic.js');

function user(patch) {
    return {uid: 1000, name: 'minji', realName: '김민지', icon: null, admin: true, locked: false,
            current: true, lastAdmin: true, sessions: 1, ...patch};
}
function listing(users, patch) {
    const current = users.find(row => row.current);
    return {users, currentUser: current ? current.name : null,
            adminCount: users.filter(row => row.admin).length, sessionsKnown: true, ...patch};
}

test('the current account, its type and the last administrator note', () => {
    const snapshot = accounts.observed(listing([user(), user({uid: 1001, name: 'guest', realName: '', admin: false,
        current: false, lastAdmin: false, sessions: 2}), user({uid: 1002, name: 'kid', realName: '아이', admin: false,
        current: false, lastAdmin: false, sessions: 0})]));
    assert.equal(accounts.displayName(snapshot.current), '김민지 (minji)');
    assert.equal(accounts.typeText(snapshot.current), '관리자');
    assert.match(accounts.lastAdminText(snapshot.current), /^이 계정은 마지막 관리자입니다/);
    // One person with two sessions counts once; nobody else is named.
    assert.equal(snapshot.othersSignedIn, 1);
    assert.equal(accounts.othersText(snapshot), '다른 사용자 1명이 로그인해 있습니다. 그 사용자의 계정을 바꾸기 전에 로그아웃하도록 알려 주세요.');
    assert.ok(!JSON.stringify(snapshot).includes('guest') && !JSON.stringify(snapshot).includes('아이'));

    const standard = accounts.observed(listing([user({admin: false, lastAdmin: false, realName: ''}),
        user({uid: 0 + 1001, name: 'admin', current: false, sessions: 0})]));
    assert.equal(accounts.displayName(standard.current), 'minji');
    assert.equal(accounts.typeText(standard.current), '표준 사용자');
    assert.equal(accounts.lastAdminText(standard.current), '');
    assert.equal(accounts.othersText(standard), '로그인해 있는 다른 사용자가 없습니다.');
});

test('unknown sessions are never read as none', () => {
    const unknown = accounts.observed(listing([user({sessions: null}), user({uid: 1001, name: 'b', current: false,
        admin: false, lastAdmin: false, sessions: null})], {sessionsKnown: false}));
    assert.equal(unknown.othersSignedIn, null);
    assert.match(accounts.othersText(unknown), /확인하지 못했습니다/);
    // A count where logind was not read, or null where it was, is not this daemon's reply.
    assert.equal(accounts.observed(listing([user({sessions: 0})], {sessionsKnown: false})), null);
    assert.equal(accounts.observed(listing([user({sessions: null})])), null);
});

test('replies the daemon would not send are refused whole', () => {
    for (const bad of [null, [], {}, listing([user()], {adminCount: 2}), listing([user()], {currentUser: 'other'}),
            listing([user(), user({uid: 1001, name: 'b'})]), listing([user({admin: false})]),
            listing([user({name: 'a b'})]), listing([user({name: '../x'})]), listing([user({realName: 'a\u202eb'})]),
            listing([user({uid: -1})]), listing([user({locked: 'no'})]), listing([user({sessions: 1.5})])])
        assert.equal(accounts.observed(bad), null, JSON.stringify(bad));
    const missing = accounts.observed(listing([user({current: false})]));
    assert.equal(missing.current, null, 'a listing without the current user is still shown as such');
    assert.equal(accounts.failureText('accounts-unavailable', ''), '계정 서비스(AccountsService)가 없어 계정 정보를 표시할 수 없습니다.');
    assert.equal(accounts.failureText('accounts-unconfirmed', '계정 목록을 확인하지 못했습니다. 다시 확인하세요.'),
                 '계정 목록을 확인하지 못했습니다. 다시 확인하세요.');
    assert.equal(accounts.failureText('process-exit', 'x'), '계정 정보를 확인하지 못했습니다. 다시 확인하세요.');
});

const toolValue = {tools: [
    {id: 'gnome', command: ['gnome-control-center', 'user-accounts'], tasks: ['password', 'users'], terminal: false, available: false},
    {id: 'plasma', command: ['systemsettings', 'kcm_users'], tasks: ['password', 'users'], terminal: false, available: true},
    {id: 'plasma-module', command: ['kcmshell6', 'kcm_users'], tasks: ['password', 'users'], terminal: false, available: true},
    {id: 'lxqt', command: ['lxqt-admin-user'], tasks: ['users'], terminal: false, available: false},
    {id: 'passwd', command: ['passwd'], tasks: ['password'], terminal: true, available: true}]};

test('a host tool opens only through an entry running exactly its command', () => {
    const rows = accounts.tools(toolValue);
    const settings = {id: 'systemsettings', command: ['systemsettings'], runInTerminal: false};
    const users = {id: 'kcm_users', command: ['/usr/bin/systemsettings', 'kcm_users'], runInTerminal: false};
    assert.equal(accounts.toolFor('password', rows, [settings]), null, 'the plain settings app is not the users page');
    const found = accounts.toolFor('password', rows, [settings, users]);
    assert.equal(found.entry, users);
    assert.equal(found.tool.id, 'plasma');
    assert.equal(accounts.toolFor('users', rows, [users]).entry, users);
    for (const near of [{command: ['systemsettings', 'kcm_users', '--x']}, {command: ['systemsettings', 'kcm_users'], runInTerminal: true},
                        {command: ['bin/systemsettings', 'kcm_users']}, {command: ['gnome-control-center', 'user-accounts']},
                        {command: ['passwd']}, {command: null}])
        assert.equal(accounts.toolFor('password', rows, [near]), null, JSON.stringify(near));
    // passwd needs a terminal: the shell names it but never opens one.
    assert.equal(accounts.missingText('password', rows, []), '암호 변경 창을 여는 도구가 없습니다. 터미널에서 passwd 명령으로 변경할 수 있습니다.');
    assert.equal(accounts.missingText('users', rows, []), '사용자 관리 도구를 찾지 못했습니다. 배포판 설정에서 관리하세요.');
    assert.equal(accounts.missingText('password', [], []), '암호 변경 도구를 찾지 못했습니다. 배포판 설정에서 변경하세요.');
    assert.equal(accounts.missingText('password', null, []), '도구 목록을 확인하지 못했습니다. 다시 확인하세요.');
    assert.equal(accounts.missingText('users', rows, [users]), '');
    for (const bad of [null, {}, {tools: [{...toolValue.tools[0], command: ['sh', '-c', 'x y']}]},
                       {tools: [{...toolValue.tools[0], tasks: ['delete']}]}, {tools: [{...toolValue.tools[0], available: 1}]}])
        assert.equal(accounts.tools(bad), null, JSON.stringify(bad));
});

function collection(patch) {
    return {id: 'login', label: '로그인', locked: false, default: true, ...patch};
}

test('keyring states: absent, locked, open and no default', () => {
    const absent = keyring.observed({state: 'absent', default: null, collections: [], activatable: true});
    assert.equal(absent.state, 'absent');
    assert.match(keyring.summaryText(absent), /요청하면 시작됩니다/);
    assert.match(keyring.summaryText(keyring.observed({state: 'absent', default: null, collections: [], activatable: false})),
                 /Secret Service\)가 없어/);
    const open = keyring.observed({state: 'unlocked', default: 'login', collections: [collection(), collection({id: 'work', label: '업무', locked: true, default: false})]});
    assert.equal(keyring.summaryText(open), '기본 키 저장소: 열림');
    assert.equal(keyring.rowName(open.collections[0]), '로그인 · 기본');
    assert.equal(keyring.stateText(open.collections[1]), '잠김');
    assert.equal(keyring.lockable(open, 'login').id, 'login');
    assert.equal(keyring.lockable(open, 'work'), null, 'a locked collection offers no lock');
    assert.equal(keyring.lockable(open, 'gone'), null);
    const locked = keyring.observed({state: 'locked', default: 'login', collections: [collection({locked: true})]});
    assert.equal(keyring.summaryText(locked), '기본 키 저장소: 잠김');
    assert.equal(keyring.lockedText(locked, 'login', '로그인'), '‘로그인’ 키 저장소를 잠갔습니다. 다시 열 때는 키 저장소가 직접 암호를 묻습니다.');
    assert.equal(keyring.lockedText(open, 'login', '로그인'), '잠금 결과를 확인하지 못했습니다. 다시 확인하세요.');
    const none = keyring.observed({state: 'no-default', default: null, collections: [collection({default: false})]});
    assert.equal(keyring.summaryText(none), '기본 키 저장소가 지정되어 있지 않습니다.');
    assert.equal(keyring.summaryText(keyring.observed({state: 'no-default', default: null, collections: []})), '만들어진 키 저장소가 없습니다.');
});

test('keyring replies that contradict themselves are refused', () => {
    for (const bad of [null, {state: 'open', default: null, collections: []},
            {state: 'locked', default: 'login', collections: [collection()]},
            {state: 'unlocked', default: 'other', collections: [collection()]},
            {state: 'unlocked', default: 'login', collections: [collection(), collection()]},
            {state: 'unlocked', default: 'login', collections: [collection({id: 'a/b'})]},
            {state: 'unlocked', default: 'login', collections: [collection({label: ''})]},
            {state: 'absent', default: null, collections: [collection()]}])
        assert.equal(keyring.observed(bad), null, JSON.stringify(bad));
    assert.equal(keyring.failureText('keyring-lock-prompt', '키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요.'),
                 '키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요.');
    assert.equal(keyring.failureText('other', 'anything'), '키 저장소 상태를 확인하지 못했습니다. 다시 확인하세요.');
    assert.equal(keyring.failureText('timeout'), '키 저장소가 제때 응답하지 않았습니다. 다시 확인하세요.');
});
