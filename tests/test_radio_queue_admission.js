const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const ActionQueue = require('./qml_js_loader.js')('ActionQueue.js');
const qml = fs.readFileSync(path.join(__dirname,'../companion-shell/ScreenShell.qml'),'utf8');
const start = qml.indexOf('            // Keep taps made while the helper is busy');
const finish = qml.indexOf('            return;',start)+'            return;'.length;
const block = qml.slice(start,finish);
const helperStart = qml.indexOf('    function retiredQueuedAction(');
const helper = helperStart < 0 ? '' : qml.slice(helperStart,qml.indexOf('\n    }',helperStart)+6);
const invoke = new Function('scene','verb','arg','with(scene){'+helper+'\n'+block+'}');
const entries = value => JSON.parse(JSON.stringify(value));

function scene(queue) {
    const epochs = {wifi:'network-new',bluetooth:'bt-live',brightness:'light-live'};
    return {actionQueue:queue, actionMessage:'', ActionQueue, audioIntent:null,
        standaloneMonitor:true, taskMonitor:{radioQueueEpoch: verb => epochs[verb] || ''},
        nativeRadio:verb => !!epochs[verb], audioAuthorityCurrent:token=>token.epoch===2,
        Qt:{callLater(){}},nextAction(){}};
}

test('retired radio gestures cannot fill the queue against a new connection',()=>{
    const s=scene(Array.from({length:8},()=>['wifi','toggle','network-old']));
    invoke(s,'wifi','on');
    assert.deepEqual(entries(s.actionQueue),[['wifi','on','network-new']]);
    assert.equal(s.actionMessage,'');
});

test('admission preserves legacy ordering and current native audio and radio gestures',()=>{
    const liveAudio={state:{},node:{},epoch:2};
    const s=scene([['wifi','toggle','network-old'],['volume','step'],['bluetooth','on','bt-live'],
        ['brightness','20','light-live'],['mic-volume','30',{epoch:1}],['volume','40',liveAudio],
        ['other','x','retired-service']]);
    invoke(s,'wifi','off');
    assert.deepEqual(entries(s.actionQueue),entries([['volume','step'],['bluetooth','on','bt-live'],
        ['brightness','20','light-live'],['volume','40',liveAudio],['wifi','off','network-new']]));
    assert.equal(s.actionQueue[3][2],liveAudio);
});

test('a full live queue still refuses new relative work',()=>{
    const before=Array.from({length:8},()=>['volume','step']);
    const s=scene(before);
    invoke(s,'wifi','toggle');
    assert.deepEqual(entries(s.actionQueue),before);
    assert.notEqual(s.actionMessage,'');
});

test('absolute writes coalesce only within the same native epoch',()=>{
    const old=[['wifi','on','network-old']];
    assert.deepEqual(entries(ActionQueue.append(old,'wifi','off',8,'network-new')),
        [['wifi','on','network-old'],['wifi','off','network-new']]);
    assert.deepEqual(entries(ActionQueue.append(old,'wifi','off',8,'network-old')),
        [['wifi','off','network-old']]);
    assert.deepEqual(entries(old),[['wifi','on','network-old']]);
});
