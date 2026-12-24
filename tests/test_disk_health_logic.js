// SPDX-License-Identifier: MIT
// The helper owns SMART verdicts. The UI still must not turn an incomplete,
// contradictory or older helper receipt into an assurance of disk health.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(path.join(__dirname, '../companion-shell/DiskHealthLogic.js'), 'utf8');
const logic = vm.createContext({});
vm.runInContext(source.replace(/^\.pragma library\s*/m, ''), logic);

const updatedAt = 1700000000;
const now = (updatedAt + 3600) * 1000;
const ata = {source:'ata', state:'ok', updatedAt, temperatureC:35, powerOnHours:2000,
             failingAttributes:0, badSectors:0, attributesFailedInPast:0};
const nvme = {source:'nvme', state:'ok', updatedAt, temperatureC:40, powerOnHours:50,
              criticalWarnings:[], log:'read', availableSpare:95, spareThreshold:10, percentUsed:2, mediaErrors:0};
function drive(smart, node = 'sda') {
    return {devices:[node], vendor:'Example', model:'Synthetic', size:1000000, bus:'', removable:false, smart};
}
function snapshot(drives, patch = {}) {
    return logic.observed({drives, partial:false, truncated:false, ...patch}, now);
}

test('check the receipt, not the time its cached values were displayed', () => {
    const receipt = snapshot([drive(ata), drive(nvme, 'nvme0n1')]);
    assert.equal(receipt.partial, false);
    assert.equal(receipt.warnings, 0);
    assert.equal(receipt.rows.length, 2);
    for (const row of receipt.rows) {
        assert.equal(row.state, 'ok');
        assert.equal(row.updatedMs, updatedAt * 1000);
    }
    for (const invalid of [null, {}, [], {drives:[], truncated:false}, {drives:[], partial:false},
                           {drives:[], partial:'false', truncated:false}, {drives:[], partial:false, truncated:0}])
        assert.equal(logic.observed(invalid, now), null);
    assert.equal(snapshot(Array(33).fill(drive(ata))), null);
    assert.equal(snapshot([]).rows.length, 0);
    const truncated = snapshot([drive(ata)], {partial:true, truncated:true});
    assert.ok(truncated.truncated && truncated.partial);
});

test('do not repeat an optimistic ATA or NVMe verdict without supporting observations', () => {
    const common = [{updatedAt:undefined}, {updatedAt:0}, {updatedAt:now / 1000 + 86400},
                    {updatedAt:updatedAt * 1000}, {missing:['SmartUpdated']},
                    {temperatureC:undefined}, {temperatureC:-41}, {temperatureC:151}];
    for (const [valid, changes] of [
        [ata, [{badSectors:undefined}, {badSectors:1}, {badSectors:'0'},
               {failingAttributes:1}, {failingAttributes:undefined}]],
        [nvme, [{log:'denied'}, {log:'unavailable'}, {log:'skipped'}, {log:undefined},
                {criticalWarnings:['temperature']}, {criticalWarnings:undefined},
                {availableSpare:9}, {availableSpare:101}, {spareThreshold:undefined},
                {percentUsed:100}, {percentUsed:-1}, {mediaErrors:undefined}, {mediaErrors:1}]]
    ]) {
        for (const patch of common.concat(changes)) {
            const receipt = snapshot([drive({...valid, ...patch})]);
            const hint = valid.source + ' ' + Object.keys(patch)[0];
            assert.equal(receipt.partial, true, hint);
            assert.ok(receipt.rows.every(row => row.state !== 'ok'), hint);
        }
    }
});

test('warnings survive an incomplete sibling and retain their drive numbers without private metadata', () => {
    const failing = drive({...ata, state:'failing'}, 'sdc');
    Object.assign(failing, {serial:'PRIVATE', wwn:'PRIVATE', path:'/org/freedesktop/UDisks2/drives/PRIVATE'});
    const receipt = snapshot([drive(ata), null, drive({...ata, state:'warning', badSectors:3}, 'sdb'), failing]);
    assert.equal(receipt.partial, true);
    assert.equal(receipt.warnings, 2);
    assert.deepEqual(Array.from(receipt.rows, row => [row.ordinal, row.state]), [[4,'failing'], [3,'warning'], [1,'ok']]);
    assert.ok(!JSON.stringify(receipt.rows).includes('PRIVATE'));
});

test('no evidence must not expose leftover readings or a device path', () => {
    for (const state of ['disabled', 'unsupported', 'not-collected', 'not-reported']) {
        const untrusted = drive({...ata, source:state === 'not-reported' ? null : 'ata', state}, '/dev/PRIVATE');
        const result = snapshot([untrusted]);
        assert.equal(result.rows.length, 1);
        assert.equal(result.rows[0].state, state);
        assert.equal(result.rows[0].node, '');
        for (const field of ['updatedMs', 'powerOnHours', 'temperatureC', 'badSectors'])
            assert.equal(result.rows[0][field], null, field);
    }
});
