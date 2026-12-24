// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const test = require("node:test");
const logic = require("./qml_js_loader")("standalone/SwitchUserLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));
// `session switch-user --check` replies (session_switch.rs in the daemon).
const check = (value) => ({ok: true, value});
const ready = check({available: true, manager: "gdm", localSession: true, locker: true});

test("사용자 전환 is offered only after a check that found a route and a lock", () => {
    assert.deepEqual(plain(logic.offeredActions(["lock", "logout"], ready, false)), ["lock", "logout", "switch-user"]);
    const noLocker = check({available: true, manager: "display-manager", localSession: true, locker: false});
    assert.deepEqual(plain(logic.offeredActions(["lock"], noLocker, false)), ["lock"], "it locks first");
    assert.deepEqual(plain(logic.offeredActions(["lock"], noLocker, true)), ["lock", "switch-user"], "the shell's own lock");
    for (const result of [null, {ok: false, error: "switch-user-unchecked"}, check(null), check("ready"),
                          check({available: false, manager: null, localSession: true, locker: true}),
                          check({available: true, manager: "gdm", localSession: false, locker: true}),
                          check({available: "true", manager: "gdm", localSession: true, locker: true}),
                          check({available: true, manager: "gdm", localSession: 1, locker: true})])
        assert.deepEqual(plain(logic.offeredActions(["lock"], result, true)), ["lock"], JSON.stringify(result));
    // Never from the capability list itself, and never twice.
    assert.deepEqual(plain(logic.offeredActions(["lock", "switch-user"], null, true)), ["lock"]);
    assert.deepEqual(plain(logic.offeredActions(["lock", "switch-user", 3], ready, false)), ["lock", "switch-user"]);
    assert.deepEqual(plain(logic.offeredActions(null, ready, false)), ["switch-user"]);
});

test("the diagnostic row says why the button is hidden, in Korean", () => {
    assert.deepEqual(plain(logic.diagnosticRow(ready, false)), {label: "사용자 전환", value: "사용 가능"});
    assert.equal(logic.diagnosticRow(check({available: true, manager: "gdm", localSession: true, locker: false}), false).value,
        "숨김 · 사용할 수 있는 잠금 도구가 없습니다");
    assert.match(logic.diagnosticRow(check({available: false, manager: null, localSession: true, locker: true}), false).value,
        /^숨김 · .*로그인 관리자/);
    assert.match(logic.diagnosticRow(check({available: false, manager: null, localSession: false, locker: true}), false).value,
        /활성 로컬 세션이 아닙니다/);
    assert.equal(logic.diagnosticRow({ok: false, error: "switch-user-unchecked", message: "사용자 전환 경로를 확인하지 못했습니다."}, false).value,
        "숨김 · 사용자 전환 경로를 확인하지 못했습니다.", "the daemon's own message");
    for (const value of [undefined, null, {ok: false}, check("<b>x</b>"), check({constructor: true})])
        assert.equal(logic.diagnosticRow(value, false).value, "숨김 · 확인하지 못했습니다", JSON.stringify(value));
});

test("the requests are fixed daemon commands", () => {
    assert.deepEqual(plain(logic.checkCommand("/usr/bin/marshmallow-daemon")),
        ["/usr/bin/marshmallow-daemon", "--helper", "session", "switch-user", "--check"]);
    assert.deepEqual(plain(logic.command("/usr/bin/marshmallow-daemon", "/shell/shell.qml", false)),
        ["/usr/bin/marshmallow-daemon", "--helper", "session", "switch-user", "--confirm"]);
    assert.deepEqual(plain(logic.command("/usr/bin/marshmallow-daemon", "/shell/shell.qml", true)),
        ["/usr/bin/marshmallow-daemon", "--helper", "session", "switch-user-locked", "/shell/shell.qml", "--confirm"]);
    for (const daemon of ["", null, 1, "a\0b"]) {
        assert.equal(logic.checkCommand(daemon), null, String(daemon));
        assert.equal(logic.command(daemon, "/s", false), null, String(daemon));
    }
    for (const shell of ["", null, "a\0b"])
        assert.equal(logic.command("d", shell, true), null, String(shell));
});

test("failures keep the daemon's Korean message and only an unavailable answer re-reads --check", () => {
    assert.equal(logic.failureMessage({ok: false, error: "switch-user-failed", message: "거절했습니다."}), "거절했습니다.");
    assert.match(logic.failureMessage({ok: false, error: "switch-user-failed"}), /로그인 화면 전환을 거절했습니다/);
    assert.match(logic.failureMessage({ok: false, error: "switch-user-lock-unconfirmed"}), /화면 잠금을 확인하지 못해/);
    assert.match(logic.failureMessage({ok: false, error: "lock-unavailable"}), /잠금 도구가 없어/);
    assert.match(logic.failureMessage({ok: false, error: "timeout"}), /^사용자를 전환하지 못했습니다/);
    assert.match(logic.failureMessage({ok: false, error: "constructor"}), /^사용자를 전환하지 못했습니다/);
    assert.match(logic.failureMessage(null), /^사용자를 전환하지 못했습니다/);
    for (const error of ["switch-user-unavailable", "switch-user-unsupported", "switch-user-unchecked", "switch-user-changed", "lock-unavailable"])
        assert.equal(logic.refreshAfter({ok: false, error}), true, error);
    for (const result of [{ok: true}, {ok: false, error: "switch-user-failed"}, {ok: false, error: "switch-user-unconfirmed"},
                          {ok: false, error: "switch-user-lock-unconfirmed"}, null])
        assert.equal(logic.refreshAfter(result), false, JSON.stringify(result));
});
