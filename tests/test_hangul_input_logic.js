// SPDX-License-Identifier: MIT
// What the guide says about typing Korean, decided from the replies of
// `marshmallow-daemon --helper hangul-input`. No process and no bus is used:
// the replies below are written the way hangul_input.rs writes them.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { test } = require('node:test');
const load = require('./qml_js_loader.js');

const Logic = load('HangulInputLogic.js');
const plain = value => JSON.parse(JSON.stringify(value));
const rust = name => fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/rust/src', name), 'utf8');

function report(state, extra) {
    const base = {schema: 1, state, framework: 'running', installed: true, configured: null, available: null,
                  canAdd: false, group: null, ids: null, toggleKeys: null};
    return Object.assign(base, extra || {});
}
const missing = extra => report('engine-missing', Object.assign(
    {configured: false, available: true, canAdd: true, group: '기본', ids: ['keyboard-us', 'mozc']}, extra || {}));
const ready = extra => report('ready', Object.assign(
    {configured: true, available: true, group: '기본', ids: ['keyboard-us', 'mozc', 'hangul']}, extra || {}));
const stopped = extra => report('framework-missing', Object.assign({framework: 'not-running'}, extra || {}));
const ok = value => ({ok: true, value});
const refused = (error, status) => status ? {ok: false, error, message: '무시되는 문장', value: {status}} : {ok: false, error, message: '무시되는 문장'};
const after = (...steps) => steps.reduce((known, [kind, result]) => Logic.reduce(known, kind, result), null);

test('a report is used only when it is whole and agrees with itself', () => {
    assert.deepEqual(plain(Logic.status(missing({toggleKeys: ['Control+space']}))), {
        state: 'engine-missing', installed: true, available: true, canAdd: true,
        group: '기본', ids: ['keyboard-us', 'mozc'], keys: ['Ctrl+Space']});
    assert.equal(Logic.status(ready()).state, 'ready');
    assert.equal(Logic.status(stopped({installed: false})).installed, false);
    assert.equal(Logic.status(report('other-framework', {framework: 'not-running'})).state, 'other-framework');
    assert.equal(Logic.status(report('unknown', {framework: 'unknown'})).state, 'unknown');
    const long = 'x'.repeat(129);
    for (const broken of [null, undefined, 'ready', [], {}, report('ready'), missing({schema: 2}), missing({state: 'installed'}),
        missing({ids: null}), missing({group: ''}), missing({group: 'a\tb'}), missing({group: '가'.repeat(257)}),
        missing({ids: ['keyboard-us', 'keyboard-us']}), missing({ids: ['a b']}), missing({ids: ['한글']}), missing({ids: [long]}),
        missing({ids: [1]}), missing({ids: 'keyboard-us'}), missing({ids: Array.from({length: 129}, (_, i) => 'k' + i)}),
        // The state and the list it came with contradict each other.
        missing({ids: ['keyboard-us', 'hangul']}), ready({ids: ['keyboard-us']}),
        stopped({group: '기본', ids: ['keyboard-us']}), report('unknown', {group: '기본', ids: []})]) {
        assert.equal(Logic.status(broken), null, JSON.stringify(broken));
    }
    assert.equal(Logic.status(missing({group: '가'.repeat(256)})).group.length, 256);
});

test('one tap is offered only when the report itself allows it', () => {
    assert.equal(Logic.status(missing()).canAdd, true);
    for (const extra of [{canAdd: false}, {canAdd: 'yes'}, {available: false}, {available: null}, {ids: []}])
        assert.equal(Logic.status(missing(extra)).canAdd, false, JSON.stringify(extra));
    assert.equal(Logic.status(ready({canAdd: true})).canAdd, false, 'never once the engine is listed');
    assert.equal(Logic.status(missing({available: false})).available, false);
    assert.equal(Logic.status(missing({available: 'no'})).available, null);
});

test('switch keys are named the way they are printed, or not at all', () => {
    assert.deepEqual(plain(Logic.keyCaps(['Control+space', 'Hangul', 'Alt_R', 'Shift+space', 'Super+k', 'Control+space'])),
                     ['Ctrl+Space', '한/영', '오른쪽 Alt', 'Shift+Space', 'Super+K']);
    assert.deepEqual(plain(Logic.keyCaps(['Shift_L', 'Hangul_Hanja', 'F9'])), ['왼쪽 Shift', '한자', 'F9']);
    for (const unread of [null, undefined, [], 'Hangul', [1], ['Control space'], ['Control++'], ['+space'], ['한영'],
        ['x'.repeat(49)], Array.from({length: 9}, (_, i) => 'F' + (i + 1)), ['constructor', 'Hangul', {}]])
        assert.deepEqual(plain(Logic.keyCaps(unread)), [], JSON.stringify(unread));
    assert.deepEqual(plain(Logic.keyCaps(['constructor'])), ['constructor'], 'an unknown name is shown as it is, not looked up');
    // Keys that cannot be read never make the rest of the report unusable.
    assert.deepEqual(plain(Logic.status(ready({toggleKeys: ['Control space']})).keys), []);
});

test('a request names the list exactly as the report showed it', () => {
    assert.deepEqual(plain(Logic.command('/usr/bin/marshmallow-daemon', 'status', null)),
                     ['/usr/bin/marshmallow-daemon', '--helper', 'hangul-input', 'status']);
    const seen = Logic.status(missing());
    const list = Logic.expected(seen);
    assert.deepEqual(JSON.parse(list), {group: '기본', ids: ['keyboard-us', 'mozc']});
    assert.deepEqual(plain(Logic.command('/d', 'add', list)), ['/d', '--helper', 'hangul-input', 'add', list]);
    assert.deepEqual(plain(Logic.command('/d', 'restore', list)), ['/d', '--helper', 'hangul-input', 'restore', list]);
    assert.equal(Logic.expected(Logic.status(stopped())), null, 'nothing to describe without a list');
    assert.equal(Logic.expected(null), null);
    for (const [daemon, verb, text] of [['', 'status', null], [null, 'status', null], ['/d\0', 'status', null], ['/d', 'install', list],
        ['/d', 'add', null], ['/d', 'add', ''], ['/d', 'restore', {group: '기본'}]])
        assert.equal(Logic.command(daemon, verb, text), null, JSON.stringify([daemon, verb]));
});

test('nothing is shown until something is known', () => {
    assert.equal(Logic.notice(null), null);
    assert.equal(Logic.notice(Logic.start), null);
    assert.equal(Logic.notice(after(['status', {ok: false, error: 'process-exit'}])), null, 'a daemon that cannot answer');
    assert.equal(Logic.notice(after(['status', ok({state: 'ready'})])), null, 'a reply that is not a report');
    assert.equal(Logic.notice(after(['status', ok(report('unknown', {framework: 'unknown'}))])), null, 'an unreadable session');
    assert.equal(Logic.notice(after(['status', refused('unsupported')])), null, 'another kind of session');
});

test('each state has its own words and at most one action', () => {
    const shown = (value, keys) => plain(Logic.notice(after(['status', ok(value)])));
    const offer = shown(missing());
    assert.deepEqual([offer.title, offer.action, offer.actionLabel, offer.actionName, offer.note],
                     ['한글 입력이 아직 없어요', 'add', '한글 입력 추가', '한글 입력 추가', '']);
    assert.match(offer.body, /맨 뒤에 한글을 추가/);
    const uninstalled = shown(missing({available: false, canAdd: false}));
    assert.deepEqual([uninstalled.title, uninstalled.action, uninstalled.actionLabel],
                     ['한글 입력 엔진이 설치되어 있지 않아요', 'check', '다시 확인']);
    assert.match(uninstalled.body, /fcitx5-hangul/);
    const manual = shown(missing({ids: [], canAdd: false}));
    assert.deepEqual([manual.title, manual.action], ['한글 입력이 아직 없어요', 'check']);
    assert.match(manual.body, /Fcitx5 설정에서 한글을 직접 추가/);
    const off = shown(stopped());
    assert.deepEqual([off.title, off.action], ['입력기가 실행되고 있지 않아요', 'check']);
    const absent = shown(stopped({installed: false}));
    assert.deepEqual([absent.title, absent.action], ['한글 입력기가 설치되어 있지 않아요', 'check']);
    assert.match(absent.body, /Fcitx5와 한글 엔진\(fcitx5-hangul\)/);
    const other = shown(report('other-framework', {framework: 'not-running'}));
    assert.deepEqual([other.title, other.action, other.actionLabel], ['다른 입력기를 쓰고 있어요', '', '']);
    const fine = shown(ready({toggleKeys: ['Control+space', 'Hangul']}));
    assert.deepEqual([fine.title, fine.action], ['한글 입력이 준비되어 있어요', '']);
    assert.equal(fine.body, '한글을 입력할 수 있어요. 한영 전환은 Ctrl+Space 또는 한/영 키예요.');
    assert.equal(shown(ready()).body, '한글을 입력할 수 있어요.', 'keys the settings file does not list are never guessed');
});

test('adding offers the way back, and taking it back offers adding again', () => {
    const offered = after(['status', ok(missing())]);
    const added = Logic.reduce(offered, 'add', ok({added: true, undo: {group: '기본', ids: ['keyboard-us', 'mozc']},
                                                  status: ready({toggleKeys: ['Hangul']})}));
    assert.deepEqual(plain(added.undo), {group: '기본', ids: ['keyboard-us', 'mozc']});
    const shown = plain(Logic.notice(added));
    assert.deepEqual([shown.title, shown.action, shown.actionLabel, shown.actionName],
                     ['한글 입력을 추가했어요', 'restore', '되돌리기', '한글 입력 추가 되돌리기']);
    assert.equal(shown.body, '이제 한글을 입력할 수 있어요. 한영 전환은 한/영 키예요.');
    // Looking again keeps the way back while the list is still that one.
    assert.deepEqual(plain(Logic.reduce(added, 'status', ok(ready())).undo), plain(added.undo));
    for (const moved of [ready({ids: ['keyboard-us', 'hangul', 'mozc']}), ready({ids: ['keyboard-us', 'mozc', 'hangul', 'pinyin']}),
        ready({ids: ['mozc', 'keyboard-us', 'hangul']}), ready({group: '업무'}), missing()])
        assert.equal(Logic.reduce(added, 'status', ok(moved)).undo, null, JSON.stringify(moved.ids));
    const restored = Logic.reduce(added, 'restore', ok({restored: true, status: missing()}));
    assert.equal(restored.undo, null);
    const again = plain(Logic.notice(restored));
    assert.deepEqual([again.title, again.action], ['한글 입력이 아직 없어요', 'add']);
    assert.match(again.body, /^원래 목록으로 되돌렸어요\./);
    assert.match(Logic.notice(Logic.reduce(restored, 'status', ok(missing()))).body, /맨 뒤에 한글을 추가/, 'said once');
    // Already there when the tap arrived: nothing was changed, so nothing to undo.
    const already = Logic.reduce(offered, 'add', ok({added: false, undo: null, status: ready()}));
    assert.deepEqual([already.undo, Logic.notice(already).title, Logic.notice(already).action],
                     [null, '한글 입력이 준비되어 있어요', '']);
    // An undo the reply does not describe properly is not offered.
    for (const undo of [null, {group: '기본'}, {group: '', ids: []}, {group: '기본', ids: ['a', 'a']}, 'keyboard-us'])
        assert.equal(Logic.reduce(offered, 'add', ok({added: true, undo, status: ready()})).undo, null, JSON.stringify(undo));
});

test('a refusal says what happened and shows what is true now', () => {
    const offered = after(['status', ok(missing())]);
    const changed = Logic.reduce(offered, 'add', refused('hangul-changed', missing({ids: ['keyboard-us']})));
    assert.deepEqual([changed.failure, changed.look, plain(changed.status.ids)], ['hangul-changed', false, ['keyboard-us']]);
    assert.equal(Logic.notice(changed).note, '그 사이 입력기 목록이 바뀌어서 그대로 두었어요.');
    assert.equal(Logic.notice(changed).action, 'add', 'the list as it is now can still be added to');
    const gone = Logic.reduce(offered, 'add', refused('hangul-engine-missing', missing({available: false, canAdd: false})));
    assert.deepEqual([Logic.notice(gone).title, Logic.notice(gone).note], ['한글 입력 엔진이 설치되어 있지 않아요', '']);
    const unwritten = Logic.reduce(offered, 'add', refused('hangul-write', missing()));
    assert.match(Logic.notice(unwritten).note, /바꾸지 못했어요\. Fcitx5 설정에서 직접/);
    const unconfirmed = Logic.reduce(offered, 'add', refused('hangul-unconfirmed', missing()));
    assert.equal(Logic.notice(unconfirmed).note, '바뀌었는지 확인하지 못했어요.');
    assert.equal(unconfirmed.look, false, 'the refusal carried the state');
    // The message in a reply is never shown: the words are the shell's own.
    assert.ok(!JSON.stringify(Logic.notice(changed)).includes('무시되는 문장'));
    // A refusal that says nothing about the state asks for one more look.
    for (const result of [refused('hangul-framework'), refused('hangul-bus'), refused('hangul-unread'), refused('hangul-not-addable'),
        {ok: false, error: 'timeout'}, {ok: false, error: 'process-exit'}, {ok: false, error: 'invalid-response'}, null,
        ok({added: true}), ok({added: true, undo: null, status: {state: 'ready'}})]) {
        const next = Logic.reduce(offered, 'add', result);
        assert.equal(next.look, true, JSON.stringify(result));
        assert.equal(next.status, offered.status);
        assert.equal(next.undo, null);
    }
    assert.equal(Logic.reduce(offered, 'add', {ok: false, error: 'timeout'}).failure, 'hangul-unconfirmed');
    assert.equal(Logic.reduce(offered, 'add', ok({added: true})).failure, 'hangul-unconfirmed', 'ok without a report confirms nothing');
    const stoppedNow = after(['status', ok(missing())], ['add', refused('hangul-framework')], ['after', ok(stopped())]);
    assert.deepEqual([Logic.notice(stoppedNow).title, Logic.notice(stoppedNow).note, stoppedNow.look],
                     ['입력기가 실행되고 있지 않아요', '', false]);
    // The follow-up look keeps the refusal's line only while the state is the same.
    const same = after(['status', ok(missing())], ['add', {ok: false, error: 'timeout'}], ['after', ok(missing())]);
    assert.equal(Logic.notice(same).note, '바뀌었는지 확인하지 못했어요.');
    const landed = after(['status', ok(missing())], ['add', {ok: false, error: 'timeout'}], ['after', ok(ready())]);
    assert.deepEqual([Logic.notice(landed).title, Logic.notice(landed).note], ['한글 입력이 준비되어 있어요', '']);
    const unseen = after(['status', ok(missing())], ['add', refused('hangul-bus')], ['after', {ok: false, error: 'timeout'}]);
    assert.deepEqual([unseen.failure, unseen.look, Logic.notice(unseen).note],
                     ['hangul-bus', false, '지금은 바꾸지 못했어요. 잠시 뒤 다시 해 보세요.']);
});

test('the way back is dropped once the list is no longer the one it would restore', () => {
    const added = after(['status', ok(missing())],
                        ['add', ok({added: true, undo: {group: '기본', ids: ['keyboard-us', 'mozc']}, status: ready()})]);
    const moved = ready({ids: ['keyboard-us', 'mozc', 'hangul', 'pinyin']});
    const changed = Logic.reduce(added, 'restore', refused('hangul-changed', moved));
    assert.deepEqual([changed.undo, Logic.notice(changed).action, Logic.notice(changed).note],
                     [null, '', '그 사이 입력기 목록이 바뀌어서 그대로 두었어요.']);
    // fcitx5 refused the write: the list is still ours to restore.
    const unwritten = Logic.reduce(added, 'restore', refused('hangul-write', ready()));
    assert.deepEqual([plain(unwritten.undo), Logic.notice(unwritten).action], [plain(added.undo), 'restore']);
    const lost = Logic.reduce(added, 'restore', {ok: false, error: 'timeout'});
    assert.deepEqual([plain(lost.undo), lost.look, lost.failure], [plain(added.undo), true, 'hangul-unconfirmed']);
    assert.equal(Logic.reduce(lost, 'after', ok(missing())).undo, null, 'it did go back after all');
    assert.deepEqual(plain(Logic.reduce(lost, 'after', ok(ready())).undo), plain(added.undo));
    // A refusal whose carried list is another one leaves nothing to undo.
    assert.equal(Logic.reduce(added, 'restore', refused('hangul-unconfirmed', moved)).undo, null);
});

test('only a look the user asked for says that it failed', () => {
    const offered = after(['status', ok(stopped())]);
    const quiet = Logic.reduce(offered, 'status', {ok: false, error: 'timeout'});
    assert.deepEqual([quiet.status, quiet.failure], [offered.status, '']);
    const asked = Logic.reduce(offered, 'check', {ok: false, error: 'timeout'});
    assert.equal(Logic.notice(asked).note, '지금은 확인하지 못했어요. 잠시 뒤 다시 확인해 주세요.');
    assert.equal(Logic.notice(asked).action, 'check');
    const cleared = Logic.reduce(asked, 'check', ok(ready()));
    assert.deepEqual([cleared.failure, Logic.notice(cleared).title], ['', '한글 입력이 준비되어 있어요']);
    assert.equal(Logic.reduce(null, 'check', {ok: false, error: 'timeout'}).failure, '', 'nothing was shown to begin with');
    assert.equal(Logic.reduce(offered, 'reinstall', ok(ready())), offered, 'an unknown request changes nothing');
});

test('the shell knows every state and refusal the helper can send', () => {
    const plan = rust('hangul_plan.rs');
    const names = [...plan.matchAll(/State::\w+ => "([a-z-]+)"/g)].map(match => match[1]);
    assert.deepEqual(names.sort(), ['engine-missing', 'framework-missing', 'other-framework', 'ready', 'unknown']);
    for (const state of names) {
        const listed = state === 'ready' || state === 'engine-missing';
        const value = listed ? (state === 'ready' ? ready() : missing()) : report(state);
        assert.equal(Logic.status(value).state, state);
    }
    const helper = rust('hangul_input.rs');
    const codes = [...helper.matchAll(/refusal\("([a-z-]+)"/g)].map(match => match[1]);
    assert.ok(codes.length >= 10 && codes.includes('hangul-changed') && codes.includes('unsupported'), codes.join(' '));
    const sentences = new Set();
    for (const code of codes) {
        const text = Logic.failureText(code);
        assert.equal(typeof text, 'string', code);
        if (text) sentences.add(text);
    }
    // The refusals a tap can meet each have their own sentence.
    for (const code of ['hangul-changed', 'hangul-not-addable', 'hangul-write', 'hangul-unconfirmed'])
        assert.ok(Logic.failureText(code) && Logic.failureText(code) !== Logic.failureText('hangul-bus'), code);
    assert.equal(Logic.failureText(''), '');
    // The helper is asked with the same words it parses.
    for (const verb of ['status', 'add', 'restore']) assert.ok(helper.includes('["hangul-input", "' + verb + '"'), verb);
    assert.ok(rust('shell_helpers.rs').includes('["hangul-input", ..] => return hangul_input::dispatch(&args)'));
});
