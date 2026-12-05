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

const cases = [
    {name: "validated daemon battery works without QML service", args: [undefined, {"present":true,"plugged":false,"percent":1}], expected: {"present":true,"plugged":false,"percent":1}},
    {name: "explicit daemon absence is authoritative", args: [{"present":true,"plugged":false,"percent":40}, null], expected: null},
    {name: "missing daemon uses valid native state", args: [{"present":true,"plugged":true,"percent":50}, undefined], expected: {"present":true,"plugged":true,"percent":50}},
    {name: "malformed daemon falls back", args: [{"present":true,"plugged":false,"percent":50}, {"present":true,"plugged":false,"percent":101}], expected: {"present":true,"plugged":false,"percent":50}},
    {name: "invalid native is unknown", args: [{"present":true,"plugged":false,"percent":-1}, undefined], expected: null},
    {name: "non-laptop native is unknown", args: [{"present":false,"plugged":false,"percent":0}, undefined], expected: null},
    {name: "no providers is unknown", args: [undefined, undefined], expected: null},
    {name: "invalid booleans rejected", args: [{"present":true,"plugged":0,"percent":10}, undefined], expected: null},
];
for (const entry of cases) test(entry.name, () => {
    assert.deepEqual(plain(policy.reading(...entry.args)), entry.expected);
});

const row = (percent, plugged = false) => ({present: true, plugged, percent});
const sequences = [
    {name: "low at login then critical, no threshold bounce", readings: [row(19), row(20), row(21), row(20), row(5), row(4), row(6), row(5)],
        events: ["low","","","","critical","","",""]},
    {name: "critical at login does not emit redundant low notice", readings: [row(5), row(19), row(5)],
        events: ["critical","",""]},
    {name: "unplug while low prioritizes warning", readings: [row(19, true), row(19), row(4, true), row(4)],
        events: ["","low","plugged","critical"]},
    {name: "ordinary power transitions and initial quiet", readings: [row(80), row(79, true), row(80, true), row(80)],
        events: ["","plugged","","unplugged"]},
    {name: "unknown does not reset warning or invent transition", readings: [row(19), null, row(19), null, row(4), null, row(4)],
        events: ["low","","","","critical","",""]},
    {name: "recover to 25 percent re-arms discharge warning", readings: [row(19), row(24), row(19), row(25), row(19), row(5)],
        events: ["low","","","","low","critical"]},
    {name: "suspend leap goes directly to highest warning", readings: [row(50), row(3)],
        events: ["","critical"]},
    {name: "plugged critical readings are quiet", readings: [row(1, true), row(0, true), row(0)],
        events: ["","","critical"]},
];
for (const entry of sequences) test(entry.name, () => {
    let history = policy.initial();
    const events = entry.readings.map(reading => {
        const before = plain(history);
        const result = policy.advance(history, reading);
        assert.deepEqual(plain(history), before, 'policy must not mutate the previous state');
        history = result.history;
        return result.event;
    });
    assert.deepEqual(events, entry.events);
});
