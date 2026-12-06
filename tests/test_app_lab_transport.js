// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const {transportFixture: fixture} = require("./app_lab_transport_fixture");

test("failed executable start permits deliberate retry, with no uncertain result", () => {
    const f = fixture(), s = f.state;
    assert.ok(f.run(1));
    f.running(false);
    assert.ok(s.finishFailedStart());
    assert.equal(s.available, true);
    assert.equal(s.results[0].result.ok, false);
    assert.notEqual(s.results[0].result.outcomeUnknown, true);
    assert.ok(f.run(2));
});

test("started child cannot be mistaken for an executable that never launched", () => {
    const f = fixture(), s = f.state;
    f.run(1); f.started(); f.running(false);
    assert.equal(s.launchCheck.running, false);
    assert.equal(s.finishFailedStart(), false);
    assert.equal(s.results.length, 0);
    f.output('{"ok":true}'); f.exit();
    assert.equal(s.results.length, 1);
    assert.equal(s.results[0].result.ok, true);
    f.run(2); f.running(false);
    assert.ok(s.finishFailedStart(), "start evidence must not carry over");
    assert.equal(s.results[1].result.ok, false);
});

test("EOF before a delayed exit cannot be replaced by a false start failure", () => {
    const f = fixture(), s = f.state;
    f.run(1); f.output('{"ok":true}'); f.running(false);
    assert.equal(s.finishFailedStart(), false);
    f.deadline();
    assert.equal(s.results.length, 1);
    assert.equal(s.results[0].result.outcomeUnknown, true);
    assert.equal(s.available, false);
    f.exit();
    assert.equal(s.available, true);
    assert.equal(s.results.length, 1);
});

test("confirmed exit without EOF replaces the dead worker and ignores stale callbacks", () => {
    const f = fixture(), s = f.state;
    f.run(1); const retired = s.process; f.running(false); f.exit();
    assert.ok(s.drainDeadline.running);
    assert.ok(f.recover());
    assert.notEqual(s.process, retired);
    assert.equal(s.results[0].result.outcomeUnknown, true);
    assert.deepEqual(s.process.command, []);
    f.run(2);
    s.acceptOutput(retired, '{"ok":true,"old":true}');
    s.acceptExit(retired, 0, 0);
    s.acceptStarted(retired);
    assert.equal(s.processStarted, false);
    f.output('{"ok":true,"new":true}'); f.running(false); f.exit();
    assert.equal(s.results.length, 2);
    assert.equal(s.results[1].result.new, true);
});

test("timeout waits for confirmed stopped worker before recovery and completes once", () => {
    const f = fixture(), s = f.state;
    f.run(1); f.started(); const retired = s.process;
    f.deadline();
    f.running(true);
    assert.equal(f.recover(), false);
    f.exit(9, 1);
    assert.equal(f.recover(), false);
    assert.equal(s.process, retired);
    f.running(false);
    assert.ok(f.recover());
    assert.equal(s.available, true);
    assert.equal(s.results.length, 1);
});

test("EOF arriving during grace preserves valid result without worker replacement", () => {
    const f = fixture(), s = f.state;
    f.run(1); const worker = s.process; f.running(false); f.exit();
    f.output('{"ok":true}');
    assert.equal(s.results[0].result.ok, true);
    assert.equal(s.process, worker);
    assert.equal(f.recover(), false);
    assert.equal(s.available, true);
});

test("crashed worker with an error payload remains uncertain", () => {
    const f = fixture(), s = f.state;
    f.run(1); f.output('{"ok":false,"message":"partial"}'); f.running(false); f.exit(1, 1);
    assert.equal(s.results[0].result.outcomeUnknown, true);
    assert.ok(s.available);
});

test("timeout after exit without EOF reports once and later recovery does not replay", () => {
    const f = fixture(), s = f.state;
    f.run(1); f.running(false); f.exit();
    f.deadline(); assert.equal(s.results.length, 1);
    assert.ok(f.recover());
    assert.equal(s.results.length, 1);
    assert.equal(s.available, true);
});
