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

test("optional battery state and estimate are source-consistent and bounded", () => {
    const entries = [
        [true, "charging", 3601, "charging", 3601],
        [false, "discharging", 1, "discharging", 1],
        [true, "full", 60, "full", undefined],
        [false, "empty", 60, "empty", undefined],
        [true, "pending-charge", 60, "pending-charge", undefined],
        [false, "pending-discharge", 60, "pending-discharge", undefined],
        [false, "charging", 120, undefined, undefined],
        [true, "discharging", 120, undefined, undefined],
        [true, "unknown", 120, undefined, undefined],
        [true, "charging", 0, "charging", undefined],
        [true, "charging", -1, "charging", undefined],
        [true, "charging", 1.5, "charging", undefined],
        [true, "charging", "60", "charging", undefined],
        [false, "discharging", 604801, "discharging", undefined],
        [false, "discharging", 604800, "discharging", 604800],
    ];
    for (const [plugged, state, seconds, expectedState, expectedSeconds] of entries) {
        const result = policy.reading(undefined, {...row(50, plugged), state, remainingSeconds: seconds});
        assert.equal(result.state, expectedState);
        assert.equal(result.remainingSeconds, expectedSeconds);
        assert.equal(result.percent, 50);
    }
    const native = {...row(50, true), state: "charging", remainingSeconds: 120};
    assert.deepEqual(plain(policy.reading(native, row(50, true))), row(50, true));
    assert.equal(policy.reading(native, null), null);
    for (const [seconds, expected] of [[1,1],[60,1],[61,2],[3601,61],[604800,10080],[0,0],[null,0],[604801,0]])
        assert.equal(policy.estimateMinutes(seconds), expected);
});

test('quick power summary hides invalid readings and does not invent an estimate', () => {
    for (const value of [null, undefined, row(-1), row(101), {present:false,plugged:true,percent:50}, {present:true,plugged:1,percent:50}])
        assert.equal(policy.presentation(value), null);
    assert.deepEqual(plain(policy.presentation(row(50,true))), {...row(50,true), minutes:0, low:false});
    assert.deepEqual(plain(policy.presentation({...row(20),state:'discharging',remainingSeconds:3661})), {...row(20),state:'discharging',remainingSeconds:3661,minutes:62,low:true});
    assert.deepEqual(plain(policy.presentation({...row(5,true),state:'discharging',remainingSeconds:60})), {...row(5,true),minutes:0,low:false});
    for (const seconds of [0, -1, 1.5, '60', 604801])
        assert.equal(policy.presentation({...row(50,true),state:'charging',remainingSeconds:seconds}).minutes,0);
    assert.equal(policy.presentation({...row(100,true),state:'full',remainingSeconds:60}).minutes,0);
    assert.equal(policy.presentation({...row(50,true),state:'charging',remainingSeconds:1}).minutes,1);
    assert.equal(policy.presentation(row(21)).low,false);
});

test("spoken summary is one sentence a screen reader can read", () => {
    const entries = [
        [{...row(42, true), state: "charging"}, "배터리 42%, 충전 중"],
        [{...row(100, true), state: "full"}, "배터리 100%, 충전 완료"],
        [{...row(80, true), state: "pending-charge"}, "배터리 80%, 충전 대기"],
        [row(60, true), "배터리 60%, 전원 연결됨"],
        [{...row(60), state: "discharging"}, "배터리 60%, 배터리 사용 중"],
        [row(20), "배터리 20%, 배터리 부족"],
        [row(5), "배터리 5%, 배터리 매우 부족"],
        [row(0), "배터리 0%, 배터리 매우 부족"],
        [null, ""],
        [undefined, ""],
        [{present: true, plugged: false, percent: Number.NaN}, ""],
    ];
    for (const [value, expected] of entries) assert.equal(policy.spokenSummary(value), expected);
});

test("short validated runtime warns even when the percentage is high", () => {
    const discharge = (percent, seconds) => ({...row(percent),state:"discharging",remainingSeconds:seconds});
    let history = policy.initial();
    const readings = [discharge(80,601), discharge(80,600), discharge(79,599),
        discharge(78,180), discharge(77,181), discharge(77,180), row(76),
        discharge(75,180), discharge(75,899), discharge(75,900), discharge(74,600)];
    const events = readings.map(value => {
        const result = policy.advance(history,value);
        history = result.history;
        return result.event;
    });
    assert.deepEqual(events, ["","low","","critical","","","","","","","low"]);
});

test("runtime and percentage warning levels share one escalation and recharge resets both", () => {
    const discharge = (percent, seconds) => ({...row(percent),state:"discharging",remainingSeconds:seconds});
    let history = policy.initial();
    const readings = [row(19), discharge(19,180), row(5), row(5,true),
        discharge(50,180), null, discharge(50,180), discharge(50,900), discharge(50,180)];
    assert.deepEqual(readings.map(value => {
        const result = policy.advance(history,value);
        history = result.history;
        return result.event;
    }), ["low","critical","","plugged","critical","","","","critical"]);
});

test("runtime warning ignores missing, invalid or non-discharging estimates", () => {
    const bad = [undefined, 0, -1, 1.5, "180", 604801, NaN];
    for (const seconds of bad)
        assert.equal(policy.advance(policy.initial(), {...row(80),state:"discharging",remainingSeconds:seconds}).event,"");
    for (const state of ["charging","full","pending-discharge",undefined])
        assert.equal(policy.advance(policy.initial(), {...row(80),state,remainingSeconds:60}).event,"");
    assert.equal(policy.advance(policy.initial(), {...row(80,true),state:"charging",remainingSeconds:60}).event,"");
});

test("short runtime is consistently reflected in the status and quick power summary", () => {
    const low = {...row(80),state:"discharging",remainingSeconds:600};
    const critical = {...low,remainingSeconds:180};
    assert.equal(policy.presentation(low).low,true);
    assert.equal(policy.presentation(critical).low,true);
    assert.equal(policy.spokenSummary(low),"배터리 80%, 배터리 부족");
    assert.equal(policy.spokenSummary(critical),"배터리 80%, 배터리 매우 부족");
    assert.equal(policy.presentation({...low,remainingSeconds:601}).low,false);
    assert.equal(policy.presentation({...low,plugged:true,state:"charging"}).low,false);
});

test("battery indicator validates geometry, external power and the shared warning", () => {
    for (const percent of [0,1,5,20,21,50,99,100]) {
        for (const plugged of [false, true]) {
            const input = row(percent, plugged);
            assert.deepEqual(plain(policy.indicator(input)),
                {fraction:percent/100, plugged, warningLevel:policy.warningLevel(input)});
        }
    }
    for (const value of [null,undefined,row(-1),row(101),row(NaN),row(1.5),row("50"),
                         {...row(50),present:false},{...row(50),plugged:1}])
        assert.equal(policy.indicator(value),null);
    assert.equal(policy.indicator(policy.reading(row(50),null)),null);
    for (const [seconds, warningLevel] of [[180,2],[181,1],[600,1],[601,0]]) {
        const value = {...row(80),state:"discharging",remainingSeconds:seconds};
        assert.equal(policy.indicator(value).warningLevel,warningLevel);
    }
    for (const state of ["charging","full","pending-charge",undefined]) {
        const value = {...row(3,true),state,remainingSeconds:60};
        assert.deepEqual(plain(policy.indicator(value)),{fraction:0.03,plugged:true,warningLevel:0});
    }
});

test("estimate parts describe the current, validated charge or discharge", () => {
    assert.deepEqual(plain(policy.estimateParts({...row(42),state:"discharging",remainingSeconds:3661})),
        {hours:1,minutes:2,charging:false});
    assert.deepEqual(plain(policy.estimateParts({...row(42,true),state:"charging",remainingSeconds:1})),
        {hours:0,minutes:1,charging:true});
    for (const invalid of [null,row(0),{...row(50,true),state:"discharging",remainingSeconds:1},
                           {...row(50,true),state:"full",remainingSeconds:60},
                           {...row(50,true),state:"pending-charge",remainingSeconds:60},
                           {...row(50),state:"discharging",remainingSeconds:604801}])
        assert.equal(policy.estimateParts(invalid),null);
});
