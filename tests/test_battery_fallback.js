// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const policy = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/BatteryLogic.js'), 'utf8')
    .replace(/^\.pragma library\s*/, ''), policy);
const plain = value => JSON.parse(JSON.stringify(value));
const native = (deviceState, timeToEmpty, timeToFull, plugged = false) =>
    ({present:true, plugged, percent:80, deviceState, timeToEmpty, timeToFull});

test('fallback warns on short runtime even with high charge', () => {
    let history = policy.initial();
    const events = [601,600,599,180,179,0,180,900,180].map(seconds => {
        const value = policy.reading(native(2,seconds,0), undefined);
        const result = policy.advance(history,value);
        history = result.history;
        return result.event;
    });
    assert.deepEqual(events, ['', 'low', '', 'critical', '', '', '', '', 'critical']);
});

test('fallback preserves supported states and uses only matching time direction', () => {
    for (const [state, plugged, expected, seconds] of [
        [1,true,'charging',3601], [2,false,'discharging',120], [3,false,'empty',undefined],
        [4,true,'full',undefined], [5,true,'pending-charge',undefined], [6,false,'pending-discharge',undefined]
    ]) {
        const value = policy.reading(native(state,120,3601,plugged), undefined);
        assert.equal(value.state,expected);
        assert.equal(value.remainingSeconds,seconds);
    }
    const full = policy.reading(native(4,120,3601,true),undefined);
    assert.equal(policy.spokenSummary(full),'배터리 80%, 충전 완료');
});

test('unknown, malformed or contradictory native estimates do not invent warnings', () => {
    for (const state of [undefined,0,7,-1,'2',2.5,NaN]) {
        const value = policy.reading(native(state,120,3601),undefined);
        assert.equal(value.state,undefined);
        assert.equal(value.remainingSeconds,undefined);
        assert.equal(policy.warningLevel(value),0);
    }
    for (const seconds of [undefined,0,-1,1.5,'120',NaN,Infinity,604801]) {
        const value = policy.reading(native(2,seconds,3601),undefined);
        assert.equal(value.state,'discharging');
        assert.equal(value.remainingSeconds,undefined);
        assert.equal(policy.warningLevel(value),0);
    }
    for (const value of [native(1,120,3601,false),native(2,120,3601,true)]) {
        const reading = policy.reading(value,undefined);
        assert.equal(reading.state,undefined);
        assert.equal(reading.remainingSeconds,undefined);
        assert.equal(policy.warningLevel(reading),0);
    }
});

test('daemon precedence, source transitions and explicit absence remain intact', () => {
    const fallback = native(2,180,0);
    const daemon = {present:true,plugged:false,percent:80,state:'discharging',remainingSeconds:180};
    assert.deepEqual(plain(policy.reading(fallback,daemon)),daemon);
    assert.deepEqual(plain(policy.reading(fallback,{present:true,plugged:false,percent:80})),
        {present:true,plugged:false,percent:80});
    assert.equal(policy.reading(fallback,null),null);
    let history = policy.initial();
    const events = [daemon,undefined,{present:true,plugged:false,percent:101},daemon].map(source => {
        const result = policy.advance(history,policy.reading(fallback,source));
        history = result.history;
        return result.event;
    });
    assert.deepEqual(events,['critical','','','']);
    assert.equal(policy.reading({...fallback,present:false},undefined),null);
    assert.equal(policy.reading(fallback,{present:true,plugged:false,percent:101}).remainingSeconds,180);
});
