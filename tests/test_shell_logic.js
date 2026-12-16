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
    assert.equal(settings.normalize({memo: '가'.repeat(1999) + '🍓'}).memo, '가'.repeat(1999));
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

test('a selected Wi-Fi activation cannot be queued or replayed', () => {
    const id = '11111111-1111-1111-1111-111111111111@7';
    const pending = [['brightness', '20']];
    assert.equal(queue.append(pending, 'wifi-disconnect', id, 8), null);
    assert.equal(queue.append([], 'wifi-disconnect', id, 8), null);
    assert.deepEqual(pending, [['brightness', '20']]);
});

test('a full queue still accepts the latest level but rejects unrelated extra work', () => {
    const pending = [['home', ''], ['brightness', '20']];
    assert.equal(queue.append(pending, 'wifi', 'on', 2), null);
    assert.deepEqual(plain(queue.append(pending, 'brightness', '90', 2)), [['home', ''], ['brightness', '90']]);
});

test('explicit radio, sink and mic settings can replace a full queue tail while toggles keep their order', () => {
    for (const [verb, before, after] of [['wifi', 'on', 'off'], ['bluetooth', 'off', 'on'],
        ['dnd', 'on', 'off'], ['set-sink', '42', '51'], ['mic', 'mute', 'unmute'], ['mic-volume', '20', '80']]) {
        const original = [['sound', 'up'], [verb, before]];
        assert.deepEqual(plain(queue.append(original, verb, after, 2)), [['sound', 'up'], [verb, after]]);
        assert.equal(original[1][1], before);
    }
    const toggling = [['mic', 'toggle'], ['mic', 'mute']];
    assert.equal(queue.append(toggling, 'mic', 'toggle', 2), null);
    assert.deepEqual(plain(queue.append(toggling, 'mic', 'toggle', 3)), [...toggling, ['mic', 'toggle']]);
    assert.equal(queue.append([['mic', 'toggle']], 'mic', 'unmute', 1), null);
});

test('microphone gain is coalesced without reordering mute or speaker volume', () => {
    const original = [['mic-volume', '20']];
    let pending = queue.append(original, 'mic-volume', '80', 1);
    assert.deepEqual(plain(pending), [['mic-volume', '80']]);
    pending = queue.append(pending, 'mic', 'toggle', 4);
    pending = queue.append(pending, 'volume', '40', 4);
    pending = queue.append(pending, 'mic-volume', '50', 4);
    assert.deepEqual(plain(pending), [['mic-volume', '80'], ['mic', 'toggle'], ['volume', '40'], ['mic-volume', '50']]);
    assert.deepEqual(original, [['mic-volume', '20']]);
});

test('malformed or unrelated helper output becomes a controlled failure', () => {
    for (const output of ['', 'null', '[]', '42', '"text"', '{"ok":"true"}', 'traceback'])
        assert.deepEqual(plain(queue.response(output)), {ok: false}, output);
    assert.deepEqual(plain(queue.response('{"ok":true,"value":{"brightness":70}}')),
        {ok: true, value: {brightness: 70}});
});

test('capability answers only add features and report whether shortcuts are known', () => {
    const early = queue.capabilities({}, {ok: true, value: {shortcuts: [], homeAction: '', modules: ['kcm_kscreen'],
        session: ['lock'], capture: true, pairing: false, windowState: true, notifications: true}});
    assert.equal(early.complete, false, 'kglobalaccel not ready yet: try again');
    assert.equal(early.windowState, true);
    const failed = queue.capabilities(early, {ok: false});
    assert.deepEqual(plain(failed.modules), ['kcm_kscreen'], 'a failed answer keeps what was known');
    assert.equal(failed.capture, true);
    const ready = queue.capabilities(failed, {ok: true, value: {shortcuts: ['Overview', 3, 'Show Desktop'],
        homeAction: 'Show Desktop', modules: 'kcm_kscreen', session: ['lock', 'logout'], pairing: true,
        windowState: false}});
    assert.equal(ready.complete, true);
    assert.deepEqual(plain(ready.shortcuts), ['Overview', 'Show Desktop'], 'non-string names are dropped');
    assert.deepEqual(plain(ready.modules), ['kcm_kscreen'], 'a malformed list does not erase modules');
    assert.equal(ready.windowState, true, 'a found module is never turned off');
    assert.equal(ready.pairing, true);
    assert.deepEqual(plain(queue.capabilities(null, null)), {shortcuts: [], homeAction: '', modules: [], session: [], sessionBlocked: [],
        nativeSuspend: false, capture: false, pairing: false, windowState: false, notifications: false, complete: false});
});

test('the Marshmallow lock suspend permission is standalone-only and revocable', () => {
    const answer = nativeSuspend => ({ok: true, value: {session: ['lock'], nativeSuspend, pending: []}});
    assert.equal(queue.capabilities({}, answer(true), true).nativeSuspend, true);
    assert.equal(queue.capabilities({}, answer(true), false).nativeSuspend, false, 'never in Plasma');
    assert.equal(queue.capabilities({nativeSuspend: true}, answer(false), true).nativeSuspend, false, 'a later answer revokes it');
    assert.equal(queue.capabilities({nativeSuspend: true}, {ok: false}, true).nativeSuspend, false, 'a failed probe revokes it');
    assert.equal(queue.capabilities({}, answer('yes'), true).nativeSuspend, false);
});

test('partial capability replies merge names rather than replacing equally sized lists', () => {
    const early = queue.capabilities({}, {ok: true, value: {
        shortcuts: ['Overview'], modules: ['kcm_kscreen', 'kcm_audio'],
        session: ['lock'], pending: ['shortcuts']
    }});
    const later = queue.capabilities(early, {ok: true, value: {
        shortcuts: ['Show Desktop'], modules: ['kcm_bluetooth'],
        session: ['logout', 'logout'], pending: []
    }});
    assert.deepEqual(plain(later.shortcuts), ['Overview', 'Show Desktop']);
    assert.deepEqual(plain(later.modules), ['kcm_kscreen', 'kcm_audio', 'kcm_bluetooth']);
    assert.deepEqual(plain(later.session), ['lock', 'logout']);
    assert.equal(later.complete, true);
});

test('a helper that lists pending probes is asked again until nothing is pending', () => {
    const base = {shortcuts: [], homeAction: '', modules: [], session: ['lock'], capture: false,
        windowState: true, notifications: true};
    const early = queue.capabilities({}, {ok: true, value: Object.assign({}, base, {pairing: false, pending: ['shortcuts', 'pairing']})});
    assert.equal(early.complete, false, 'kglobalaccel and KWin scripting have not answered yet');
    const half = queue.capabilities(early, {ok: true, value: Object.assign({}, base, {shortcuts: ['Overview'],
        homeAction: 'Overview', pairing: false, pending: ['pairing']})});
    assert.equal(half.complete, false, 'shortcuts alone are not enough while pairing is pending');
    assert.equal(half.homeAction, 'Overview');
    const done = queue.capabilities(half, {ok: true, value: Object.assign({}, base, {pairing: true, pending: []})});
    assert.equal(done.complete, true);
    assert.equal(done.pairing, true, 'a probe that answers later turns its feature on');
    assert.deepEqual(plain(done.shortcuts), ['Overview'], 'an emptier answer keeps what was found');
    const none = queue.capabilities({}, {ok: true, value: Object.assign({}, base, {pairing: false, pending: []})});
    assert.equal(none.complete, true, 'a session without global shortcuts is a final answer, not a reason to retry');
    assert.equal(queue.capabilities({}, {ok: false, value: {pending: []}}).complete, false);
});


test('standalone session capabilities are authoritative and fail closed',()=>{
    const ready=queue.capabilities({}, {ok:true,value:{session:["lock","suspend","suspend","reboot","logout"],pending:[]}},true);
    assert.deepEqual(plain(ready.session),["lock","suspend","logout"]);
    const revoked=queue.capabilities(ready,{ok:true,value:{session:["lock"],pending:[]}},true);
    assert.deepEqual(plain(revoked.session),["lock"]);
    assert.deepEqual(plain(queue.capabilities(ready,{ok:false},true).session),[]);
    assert.deepEqual(plain(queue.capabilities(ready,{ok:true,value:{session:"lock"}},true).session),[]);
});


test('session actions cannot enter the delayed action queue', () => {
    const pending = [['brightness', '60']];
    for (const kind of ['lock', 'logout', 'reboot', 'shutdown', 'suspend', 'poweroff']) {
        assert.equal(queue.append([], 'session', kind, 8), null);
        assert.equal(queue.append(pending, 'session', kind, 8), null);
    }
    assert.deepEqual(pending, [['brightness', '60']]);
    assert.deepEqual(plain(queue.append(pending, 'volume', '70', 8)),
        [['brightness', '60'], ['volume', '70']]);
});

test('changing the microphone discards only pending microphone gain writes', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function discardPendingMicLevels(');
    const end = source.indexOf('\n    }', start);
    assert.ok(start >= 0 && end > start);
    const scope = {actionQueue: [['volume', '20'], ['mic-volume', '80'], ['wifi', 'on'], ['mic-volume', '30'], ['sound', 'mute']]};
    const original = scope.actionQueue;
    const discard = new Function('scope', 'with (scope) {' + source.slice(start, end + 6) + '; return discardPendingMicLevels;}')(scope);
    discard();
    assert.deepEqual(scope.actionQueue, [['volume', '20'], ['wifi', 'on'], ['sound', 'mute']]);
    assert.equal(original.length, 5);
    discard();
    assert.deepEqual(scope.actionQueue, [['volume', '20'], ['wifi', 'on'], ['sound', 'mute']]);
    assert.match(source, /onMicrophoneTargetChanged: discardPendingMicLevels\(\)/);
    assert.match(source, /onMicrophoneSelectionBusyChanged: if \(microphoneSelectionBusy\) discardPendingMicLevels\(\)/);
    const runStart = source.indexOf('    function runAction(');
    const runEnd = source.indexOf('\n    }', runStart);
    const run = new Function('scope', 'with (scope) {' + source.slice(runStart, runEnd + 6) + '; return runAction;}')({actionDispatchGate: {launching: false, finishing: false}, microphoneSelectionBusy: true});
    assert.equal(run('mic-volume', '95'), false);
});

test('production session dispatch refuses busy requests in Plasma and standalone', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function runAction(');
    const end = source.indexOf('\n    }', start);
    assert.ok(start >= 0 && end > start);
    const makeRun = new Function('scope', 'with (scope) {' + source.slice(start, end + 6) + '; return runAction;}');
    for (const standaloneMode of [false, true]) {
        const kinds = standaloneMode ? ['lock', 'logout', 'suspend'] : ['lock', 'logout', 'reboot', 'shutdown'];
        for (const kind of kinds) {
            for (const busy of ['running', 'mutationToken', 'queue', 'shared', ...(standaloneMode ? ['orphan-radio','recovering'] : [])]) {
                const pending = busy === 'queue' ? [['volume', '65']] : [];
                const calls = [];
                const scope = {
                    actionDispatchGate: {launching: false, finishing: false},
                    standaloneMode, standaloneMonitor: standaloneMode,
                    taskMonitor: {radioBusy: busy === 'orphan-radio', windowRecoveryPending: busy === 'recovering', terminating: false},
                    sessionActions: kinds, actionMessage: '', lockRouter: null, page: '', microphoneSelectionBusy: false,
                    action: {running: busy === 'running', mutationToken: busy === 'mutationToken' ? 1 : 0},
                    actionQueue: pending.slice(), deviceState: {mutationBusy: busy === 'shared'},
                    ActionQueue: queue, deviceActionBlocked: () => false,
                    Qt: {callLater() {}}, nextAction() {},
                    startAction(verb, arg) { calls.push([verb, arg]); return true; }
                };
                const run = makeRun(scope);
                assert.equal(run('session', kind), false, kind + ' / ' + busy);
                assert.deepEqual(scope.actionQueue, pending);
                assert.deepEqual(calls, []);
                assert.match(scope.actionMessage, /다시 시도/);
                // Merely becoming idle must not dispatch a session action.
                scope.action = {running: false, mutationToken: 0};
                scope.deviceState.mutationBusy = false;
                scope.taskMonitor.radioBusy = false;
                scope.taskMonitor.windowRecoveryPending = false;
                scope.actionQueue = [];
                assert.deepEqual(calls, []);
                assert.equal(run('session', kind), true);
                assert.deepEqual(calls, [['session', kind]]);
                const startAction = scope.startAction;
                scope.startAction = () => false;
                assert.equal(run('session', kind), false, 'a refused bridge start must reach the caller');
                scope.startAction = startAction;
                // The Marshmallow lock takes lock/suspend only in standalone mode,
                // after the same busy checks; everything else keeps the bridge.
                const routed = [];
                scope.lockRouter = {handles: k => k === 'lock' || k === 'suspend', request(k) { routed.push(k); return true; }};
                calls.length = 0;
                assert.equal(run('session', kind), true);
                const native = standaloneMode && (kind === 'lock' || kind === 'suspend');
                assert.deepEqual(routed, native ? [kind] : []);
                assert.deepEqual(calls, native ? [] : [['session', kind]]);
                scope.lockRouter = null;
            }
        }
    }
});

test('power profile requests cannot enter the delayed action queue', () => {
    const pending = [['brightness', '60']];
    for (const profile of ['power-saver','balanced','performance']) {
        assert.equal(queue.append([], 'power-profile', profile, 8), null);
        assert.equal(queue.append(pending, 'power-profile', profile, 8), null);
    }
    assert.deepEqual(pending, [['brightness','60']]);
});

test('production power profile dispatch rejects contention and rechecks live support', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function runAction(');
    const end = source.indexOf('\n    }', start);
    const makeRun = new Function('scope', 'with (scope) {' + source.slice(start, end + 6) + '; return runAction;}');
    for (const reason of ['running','token','queue','shared','radio','fallback','revoked','unsupported','already-active']) {
        const pending = reason === 'queue' ? [['volume','65']] : [];
        const calls = [];
        const scope = {
            actionDispatchGate: {launching: false, finishing: false},
            standaloneMode:true,sessionActions:[],actionMessage:'',
            action:{running:reason==='running',mutationToken:reason==='token'?1:0},
            actionQueue:pending.slice(),deviceState:{mutationBusy:reason==='shared',powerProfileMessage:''},
            sessionExtras:{powerBusy:reason==='fallback'},
            deviceActionBlocked:()=>reason==='radio'||reason==='shared',
            ActionQueue:queue,Qt:{callLater(){}},nextAction(){},
            startAction(...args){calls.push(args);return true;},nativeRadio:()=>reason!=='revoked',
            taskMonitor:{deviceFields:{powerProfiles:reason==='unsupported'?['balanced']:['balanced','power-saver'],
                powerProfile:reason==='already-active'?'power-saver':'balanced'}}
        };
        const run = makeRun(scope);
        assert.equal(run('power-profile','power-saver'),false,reason);
        assert.deepEqual(scope.actionQueue,pending);
        assert.deepEqual(calls,[]);
        scope.action={running:false,mutationToken:0};
        scope.actionQueue=[];
        scope.deviceState.mutationBusy=false;
        scope.sessionExtras.powerBusy=false;
        scope.deviceActionBlocked=()=>false;
        scope.nativeRadio=()=>true;
        scope.taskMonitor.deviceFields={powerProfiles:['balanced','power-saver'],powerProfile:'balanced'};
        assert.deepEqual(calls,[], 'becoming ready cannot replay a request');
        assert.equal(run('power-profile','power-saver'),true,reason);
        assert.deepEqual(calls,[['power-profile','power-saver']]);
        scope.startAction=()=>false;
        assert.equal(run('power-profile','power-saver'),false,'a refused start must reach the caller');
    }
});

test('queued native gestures keep their epoch through coalescing and cannot be replayed on a new service', () => {
    const old = queue.append([], 'brightness', '20', 1, '2:0');
    assert.deepEqual(plain(old), [['brightness','20','2:0']]);
    const pending = queue.append(old, 'brightness', '70', 1, '2:0');
    assert.deepEqual(plain(pending), [['brightness','70','2:0']]);
    assert.deepEqual(plain(old), [['brightness','20','2:0']]);
    assert.equal(queue.retiredNative(pending[0], '2:0', true), false);
    assert.equal(queue.retiredNative(pending[0], '2:0', false), true);
    // A service restart and a daemon restart both require a separate slot.
    for (const epoch of ['2:1', '3:0']) {
        assert.equal(queue.retiredNative(pending[0], epoch, true), true);
        assert.equal(queue.append(pending, 'brightness', '80', 1, epoch), null);
        assert.deepEqual(plain(queue.append(pending, 'brightness', '80', 2, epoch)),
            [['brightness', '70', '2:0'], ['brightness', '80', epoch]]);
        assert.deepEqual(plain(pending), [['brightness', '70', '2:0']]);
    }
    assert.equal(queue.retiredNative(['brightness','70'], '', false), false);
});

test('production admission frees a retired brightness slot before checking capacity', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function runAction(');
    const end = source.indexOf('\n    }', start);
    assert.ok(start >= 0 && end > start);
    const makeRun = new Function('scope', 'with (scope) {' + source.slice(start, end + 6) + '; return runAction;}');
    for (const [previous, current] of [['2:0', '2:1'], ['2:0', '3:0'], ['3:0', '4:0']]) {
        const legacy = Array.from({length: 7}, () => ['sound', 'up']);
        const scope = {
            actionDispatchGate: {launching: false, finishing: false}, action: {running: true},
            actionQueue: [['brightness', '20', previous], ...legacy], actionMessage: '',
            standaloneMode: true, standaloneMonitor: true, ActionQueue: queue,
            taskMonitor: {radioService: () => 'backlight', radioQueueEpoch: () => current},
            nativeRadio: verb => verb === 'brightness', audioAuthority: () => null,
            Qt: {callLater() {}}, nextAction() {}
        };
        const run = makeRun(scope);
        run('brightness', '80');
        assert.deepEqual(plain(scope.actionQueue), [...legacy, ['brightness', '80', current]]);
        assert.equal(scope.actionMessage, '');
    }
});

test('production queue pump discards stale native work before any fallback', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function nextAction()');
    const end = source.indexOf('\n    }', start);
    assert.ok(start >= 0 && end > start);
    const calls = [];
    const scope = {actionDispatchGate:{launching:false,finishing:false},action:{running:false,mutationToken:0},actionQueue:[['wifi','off','2:0'],['brightness','50']],
        actionMessage:'',ActionQueue:queue,standaloneMonitor:true,taskMonitor:{radioQueueEpoch:()=> '3:0'},
        nativeRadio:()=>false,nativeAudio:()=>false,audioConfirm:{token:0},nativeRadioBusy:false,
        deviceActionBlocked:()=>false,Qt:{callLater(){}},startAction(...args){calls.push(args)}};
    const pump = new Function('scope','with(scope){'+source.slice(start,end+6)+';return nextAction;}')(scope);
    pump();
    assert.deepEqual(calls,[]);
    assert.deepEqual(scope.actionQueue,[['brightness','50']]);
    pump();
    assert.deepEqual(calls,[['brightness','50']]);
    scope.actionQueue=[['wifi','on','3:0']];
    scope.nativeRadio=()=>true;
    pump();
    assert.deepEqual(calls,[['brightness','50'],['wifi','on']]);
});

test('parallel queue dispatch preserves each service FIFO and legacy barriers', () => {
    const service = verb => ({wifi:'network','wifi-connect':'network',brightness:'backlight',bluetooth:'bluetooth','bt-connect':'bluetooth'})[verb] || '';
    const native = (verb,arg) => [verb,arg,'2:0'];
    const pending = [native('wifi','on'),native('wifi-connect','Home'),native('brightness','70')];
    const busy = new Set(['network']);
    const ready = entry => !busy.has(service(entry[0]));
    assert.equal(queue.nextIndex(pending,true,service,ready),2);
    assert.equal(queue.nextIndex(pending,false,service,ready),-1);
    assert.equal(queue.nextIndex([pending[0],['close','123'],pending[2]],true,service,ready),-1);
    assert.equal(queue.nextIndex([['wifi','on'],pending[2]],true,service,ready),-1);
    assert.equal(queue.nextIndex([],true,service,ready),-1);
    busy.clear();
    assert.equal(queue.nextIndex(pending,true,service,ready),0);
    assert.equal(queue.nextIndex([pending[0],pending[1]],true,service,entry => entry[0] === 'wifi-connect'),-1);
});

test('production queue pump runs independent native lanes without spinning or crossing CLI barriers', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const start = source.indexOf('    function nextAction()');
    const end = source.indexOf('\n    }', start);
    const service = verb => ({wifi:'network','wifi-connect':'network',brightness:'backlight',bluetooth:'bluetooth','bt-connect':'bluetooth'})[verb] || '';
    const native = (verb,arg) => [verb,arg,'2:0'];
    function fixture(entries, busy, parallel=true) {
        const calls=[], later=[];
        const scope={actionDispatchGate:{launching:false,finishing:false},action:{running:false,mutationToken:0},actionQueue:entries.slice(),actionMessage:'',ActionQueue:queue,
            standaloneMonitor:true,taskMonitor:{parallelRadioActions:parallel,radioService:service,radioQueueEpoch:()=> '2:0'},
            nativeRadio:verb=>!!service(verb),nativeAudio:()=>false,audioConfirm:{token:0},nativeRadioBusy:busy.size>0,
            deviceActionBlocked:verb=>busy.has(service(verb)),Qt:{callLater(fn){later.push(fn)}},
            startAction(verb,arg){calls.push([verb,arg]);if(service(verb))busy.add(service(verb));}};
        const pump=new Function('scope','with(scope){'+source.slice(start,end+6)+';return nextAction;}')(scope);
        scope.nextAction=pump;
        return {scope,calls,later,pump};
    }
    const a=native('wifi','on'), b=native('brightness','70'), c=native('bluetooth','off');
    const f=fixture([a,b,c],new Set(['network']));
    f.pump(); assert.deepEqual(f.calls,[['brightness','70']]); assert.deepEqual(f.scope.actionQueue,[a,c]);
    assert.equal(f.later.length,1); f.later.shift()();
    assert.deepEqual(f.calls,[['brightness','70'],['bluetooth','off']]); assert.deepEqual(f.scope.actionQueue,[a]);
    f.later.shift()(); assert.equal(f.later.length,0,'no spin on a blocked queue');
    const sameService=native('wifi-connect','Home');
    const ordered=fixture([a,sameService,b],new Set());
    ordered.pump(); ordered.later.shift()();
    assert.deepEqual(ordered.calls,[['wifi','on'],['brightness','70']]);
    assert.deepEqual(ordered.scope.actionQueue,[sameService]);
    for (const blocked of [fixture([a,['close','123'],b],new Set(['network'])),
                           fixture([a,b],new Set(['network']),false),
                           fixture([['wifi','on'],b],new Set(['network']))]) {
        blocked.pump(); assert.deepEqual(blocked.calls,[]); assert.equal(blocked.later.length,0);
    }
    const stale=fixture([a,['brightness','70','1:0']],new Set(['network']));
    stale.pump(); assert.deepEqual(stale.calls,[]); assert.deepEqual(stale.scope.actionQueue,[a]);
    assert.match(stale.scope.actionMessage,/다시 선택/);
});

test('all output scenes consume one shell-owned capability monitor', () => {
    const read = file => fs.readFileSync(path.join(__dirname, '../companion-shell', file), 'utf8');
    const root = read('shell.qml');
    const screen = read('ScreenShell.qml');
    const monitor = read('CapabilityMonitor.qml');
    assert.equal((root.match(/CapabilityMonitor\s*\{/g) || []).length, 1);
    assert.match(root, /capabilityMonitor: sharedCapabilities/);
    assert.match(root, /available: sharedCapabilities\.state\.capture/);
    assert.doesNotMatch(screen, /"capabilities"\]/);
    assert.match(screen, /capabilityMonitor\.probe\(standaloneMode && \(page === "controls" \|\| page === "settings"\)\)/);
    assert.match(monitor, /ActionQueue\.capabilities\(state, result, standaloneMode\)/);
});


test('native and legacy writes never erase each other or a dispatch barrier', () => {
    const native = ['brightness', '20', '3:0'];
    const legacy = ['brightness', '40'];
    assert.deepEqual(plain(queue.append([native], 'brightness', '40', 8, '')), [native, legacy]);
    assert.deepEqual(plain(queue.append([legacy], 'brightness', '20', 8, '3:0')), [legacy, native]);
    assert.equal(queue.append([legacy], 'brightness', '20', 1, '3:0'), null);
    assert.equal(queue.append([native], 'brightness', '40', 1), null);
    const busy = ['wifi', 'on', '3:0'];
    const pending = queue.append([busy, legacy], 'brightness', '20', 8, '3:0');
    const service = verb => verb === 'wifi' ? 'network' : 'backlight';
    assert.equal(queue.nextIndex(pending, true, service, entry => entry[0] !== 'wifi'), -1);
    assert.deepEqual(plain(queue.append([native], 'brightness', '80', 1, '3:0')), [['brightness', '80', '3:0']]);
    assert.equal(queue.append([native], 'brightness', '80', 1, '4:0'), null);
    assert.deepEqual(plain(queue.append(pending, 'brightness', '80', 4, '4:0')),
        [busy, legacy, native, ['brightness', '80', '4:0']]);
    assert.deepEqual(plain(queue.append([legacy], 'brightness', '80', 1)), [['brightness', '80']]);
});

test('production dispatch and queue pump refuse synchronous legacy reentry', () => {
    const source = fs.readFileSync(path.join(__dirname, '../companion-shell', 'ScreenShell.qml'), 'utf8');
    const names=['runAction','nextAction'];
    const funcs=names.map(name=>{const start=source.indexOf('    function '+name+'(');
        return source.slice(start,source.indexOf('\n    }',start)+6);}).join('\n');
    for (const phase of ['launching','finishing']) {
        const scope={actionDispatchGate:{launching:false,finishing:false,[phase]:true},
            actionQueue:[['volume','30']],action:{running:false}};
        const {runAction,nextAction}=new Function('scope','with(scope){'+funcs+';return {runAction,nextAction};}')(scope);
        assert.equal(runAction('session','lock'),false);
        nextAction();
        assert.deepEqual(scope.actionQueue,[['volume','30']]);
    }
});

test('a blocked power reason is standalone, inspect-only and never retained after a failed probe', () => {
    const answer = {ok:true, value:{session:['lock','reboot'], sessionBlocked:['poweroff', 7, 'logout', 'poweroff', 'reboot']}};
    const current = queue.capabilities({}, answer, true);
    assert.deepEqual(plain(current.session), ['lock']);
    assert.deepEqual(plain(current.sessionBlocked), ['poweroff','reboot']);
    for (const reply of [{ok:false, value:answer.value}, null, {ok:true, value:{}},
            {ok:true, value:{sessionBlocked:'reboot'}}])
        assert.deepEqual(plain(queue.capabilities(current, reply, true).sessionBlocked), []);
    assert.deepEqual(plain(queue.capabilities(current, answer, false).sessionBlocked), []);
    assert.deepEqual(plain(queue.capabilities(current, {ok:true,value:{sessionBlocked:['poweroff']}}, true).sessionBlocked), ['poweroff']);
});
