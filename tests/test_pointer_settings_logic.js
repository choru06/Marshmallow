// SPDX-License-Identifier: MIT
// What the mouse and touchpad card accepts from its helper, what it asks the
// helper for, and what it says. The helper itself is tests/test_pointer_settings.py.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Logic = require("./qml_js_loader")("PointerSettingsLogic.js");

const plain = value => JSON.parse(JSON.stringify(value));
const revision = "ab".repeat(32);
const values = {touchpad_gestures: true, natural_scroll: true, tap_to_click: true, disable_while_typing: true,
                left_handed: false, accel_speed: 0, accel_profile: "adaptive"};
const installed = {touchpad_gestures: "config", natural_scroll: "config", tap_to_click: "config",
                   disable_while_typing: "device", left_handed: "device", accel_speed: "device",
                   accel_profile: "device"};
const allSet = Object.fromEntries(Object.keys(values).map(key => [key, "config"]));
function reply(change) {
    return Object.assign({ok: true, values: Object.assign({}, values), sources: Object.assign({}, installed),
                          revision, writable: true, reason: "", accepted: true, path: "/c/marshmallow/compositor.toml"},
                         change || {});
}
function known(change) { return Logic.state(reply(change)); }
// One connected mouse with a setting of its own, as `get --device` reports it.
const mouse = "Logitech USB Optical Mouse";
const pad = "ELAN0001:00 04F3:3140 Touchpad";
function deviceReply(change) {
    return reply(Object.assign({device: mouse, overrides: ["natural_scroll"],
                                values: Object.assign({}, values, {natural_scroll: false})}, change || {}));
}
function knownDevice(change) { return Logic.state(deviceReply(change)); }
function listed(rows, reason) { return {ok: true, devices: rows, reason: reason === undefined ? "" : reason}; }
const padRow = {name: pad, kind: "touchpad", configured: false,
                supports: ["natural_scroll", "tap_to_click", "disable_while_typing", "left_handed", "accel_speed",
                           "accel_profile"]};
const mouseRow = {name: mouse, kind: "mouse", configured: true,
                  supports: ["natural_scroll", "left_handed", "accel_speed", "accel_profile"]};
function line(kind, change) {
    return JSON.stringify(Object.assign({ok: true, event: kind, values: Object.assign({}, values),
                                         sources: Object.assign({}, installed), revision}, change || {}));
}

test("a complete reply is kept as it is", () => {
    assert.deepEqual(plain(known()), {values, sources: installed, revision, writable: true, reason: "", accepted: true});
    assert.equal(known({accepted: null}).accepted, null);
    assert.equal(known({accepted: "yes"}).accepted, null, "only a plain true or false says what the compositor thinks");
    assert.equal(known({revision: "missing"}).revision, "missing");
    const blocked = known({writable: false, reason: "unsupported-layout", revision: ""});
    assert.deepEqual([blocked.writable, blocked.revision, Logic.editable(blocked)], [false, "", false]);
});

test("a reply that is incomplete or at odds with itself is not used", () => {
    const broken = [
        null, [], "ok", {ok: true},
        reply({ok: false}), reply({ok: 1}),
        reply({writable: "yes"}), reply({reason: 5}), reply({reason: "x".repeat(65)}),
        reply({values: null}), reply({sources: []}),
        reply({values: Object.assign({}, values, {left_handed: 1})}),
        reply({values: Object.assign({}, values, {accel_speed: 1.5})}),
        reply({values: Object.assign({}, values, {accel_speed: "0"})}),
        reply({values: Object.assign({}, values, {accel_profile: "fast"})}),
        reply({values: Object.assign({}, values, {tap_to_click: undefined})}),
        reply({sources: Object.assign({}, installed, {left_handed: "file"})}),
        reply({revision: "AB".repeat(32)}), reply({revision: "latest"}), reply({revision: 12}),
        reply({revision: ""}),  // writable, yet nothing to hold a change against
    ];
    for (const value of broken) assert.equal(Logic.state(value), null, JSON.stringify(value));
});

test("changes are possible only from a file that can be edited and that the compositor takes", () => {
    assert.equal(Logic.editable(known()), true);
    assert.equal(Logic.editable(known({accepted: null})), true, "no compositor to ask is not a refusal");
    assert.equal(Logic.editable(known({accepted: false})), false);
    assert.equal(Logic.editable(known({writable: false, reason: "safe-mode"})), false);
    assert.equal(Logic.editable(null), false);
});

test("one setting becomes one request, and an unchanged one becomes none", () => {
    const seen = known();
    assert.deepEqual(plain(Logic.change(seen, "tap_to_click", false)), {tap_to_click: false});
    assert.equal(Logic.change(seen, "tap_to_click", true), null, "already written that way");
    // Shown as off, but only because nothing is written: writing it down is a change.
    assert.deepEqual(plain(Logic.change(seen, "left_handed", false)), {left_handed: false});
    assert.deepEqual(plain(Logic.change(seen, "accel_speed", 0.349)), {accel_speed: 0.35});
    assert.deepEqual(plain(Logic.change(seen, "accel_speed", 7)), {accel_speed: 1});
    assert.deepEqual(plain(Logic.change(seen, "accel_profile", "flat")), {accel_profile: "flat"});
    for (const [key, value] of [["left_handed", "true"], ["left_handed", 1], ["accel_speed", NaN],
                                ["accel_speed", "0.5"], ["accel_profile", "fast"], ["scroll_factor", 2]])
        assert.equal(Logic.change(seen, key, value), null, key + " " + value);
    assert.equal(Logic.change(known({accepted: false}), "tap_to_click", false), null);
    assert.equal(Logic.change(null, "tap_to_click", false), null);
});

test("a speed is rounded the way the helper writes it", () => {
    assert.equal(Logic.roundedSpeed(0.333), 0.33);
    assert.equal(Logic.roundedSpeed(-2), -1);
    assert.ok(Object.is(Logic.roundedSpeed(-0.001), 0), "never minus zero");
    assert.equal(Logic.speedLabel(0), "보통");
    assert.equal(Logic.speedLabel(0.35), "+35%");
    assert.equal(Logic.speedLabel(-0.8), "-80%");
    assert.equal(Logic.speedLabel(-0.001), "보통");
});

test("reset is offered while anything differs from the written defaults", () => {
    assert.equal(Logic.differs(known()), true, "values the file does not state yet");
    assert.equal(Logic.differs(known({sources: allSet})), false);
    assert.equal(Logic.differs(known({sources: allSet, values: Object.assign({}, values, {accel_speed: 0.05})})), true);
    assert.equal(Logic.differs(null), false);
});

test("the helper is asked with an exact command", () => {
    const script = "/shell/standalone/pointer_settings.py";
    assert.deepEqual(plain(Logic.command(script, "get")), ["python3", "-B", script, "get"]);
    assert.deepEqual(plain(Logic.command(script, "set", {left_handed: true}, revision)),
                     ["python3", "-B", script, "set", '{"left_handed":true}', "--expected", revision, "--interactive"]);
    assert.deepEqual(plain(Logic.command(script, "reset", null, "missing")),
                     ["python3", "-B", script, "reset", "--expected", "missing", "--interactive"]);
    for (const args of [["", "get"], [null, "get"], ["a\0b", "get"], [script, "set", {left_handed: true}, ""],
                        [script, "set", {left_handed: true}, "latest"], [script, "set", {}, revision],
                        [script, "set", null, revision], [script, "set", {left_handed: 1}, revision],
                        [script, "set", {speed: 1}, revision], [script, "remove", null, revision]])
        assert.equal(Logic.command(...args), null, JSON.stringify(args));
});

test("only whole, known lines of a change are taken", () => {
    const applied = Logic.event(line("applied", {reload: "confirmed"}));
    assert.deepEqual(plain(applied), {kind: "applied", snapshot: {values, sources: installed, revision}});
    const pending = Logic.event(line("pending", {seconds: 10, guard: ["left_handed", "accel_speed"]}));
    assert.deepEqual([pending.kind, pending.seconds, plain(pending.guard)], ["pending", 10, ["left_handed", "accel_speed"]]);
    assert.equal(Logic.event(line("kept")).kind, "kept");
    assert.equal(Logic.event(line("reverted", {cause: "requested"})).asked, true);
    assert.equal(Logic.event(line("reverted", {cause: "timeout"})).asked, false);
    assert.equal(Logic.event(line("reverted", {cause: "closed"})).asked, false);
    assert.deepEqual(plain(Logic.event('{"ok": false, "event": "failed", "error": "conflict"}')),
                     {kind: "failed", error: "conflict"});
    const refused = [
        "", "not json", "[]", "null", '{"ok": true}', line("done"), line("applied", {ok: false}),
        line("applied", {revision: ""}), line("applied", {values: {}}),
        line("pending"), line("pending", {seconds: 30, guard: ["left_handed"]}),
        line("pending", {seconds: 10, guard: []}), line("pending", {seconds: 10, guard: ["natural_scroll"]}),
        line("pending", {seconds: 10, guard: "left_handed"}),
        '{"ok": true, "event": "failed", "error": "conflict"}', '{"ok": false, "event": "failed"}',
        '{"ok": false, "event": "failed", "error": "Something went wrong!"}',
        line("applied") + " ".repeat(4096), 12, null,
    ];
    for (const text of refused) assert.equal(Logic.event(text), null, String(text).slice(0, 80));
});

test("an event replaces what is known and keeps what only a read can tell", () => {
    const seen = known({accepted: null});
    const next = Logic.event(line("applied", {values: Object.assign({}, values, {natural_scroll: false}),
                                              revision: "cd".repeat(32)}));
    const merged = Logic.merged(seen, next);
    assert.deepEqual([merged.values.natural_scroll, merged.revision, merged.writable, merged.accepted],
                     [false, "cd".repeat(32), true, null]);
    assert.equal(seen.values.natural_scroll, true, "the earlier state is not edited");
    assert.equal(Logic.merged(seen, Logic.event('{"ok": false, "event": "failed", "error": "busy"}')), seen);
    assert.equal(Logic.merged(null, next), null);
});

test("every sentence is the card's own", () => {
    assert.equal(Logic.reasonText(known()), "");
    assert.equal(Logic.reasonText(null), "");
    assert.match(Logic.reasonText(known({accepted: false})), /컴포지터가 받아들이지 않는/);
    assert.match(Logic.reasonText(known({writable: false, reason: "safe-mode"})), /안전 모드/);
    assert.match(Logic.reasonText(known({writable: false, reason: "unsupported-layout", revision: ""})), /형식/);
    assert.match(Logic.reasonText(known({writable: false, reason: "symlink"})), /파일에서 직접/);
    assert.equal(Logic.reasonText(known({writable: false, reason: "<b>rm -rf</b>"})), "지금은 여기서 바꿀 수 없어요.");

    for (const code of ["conflict", "busy", "config-rejected", "reload-failed", "reload-timeout",
                        "compositor-unavailable", "revert-failed", "restore-failed", "safe-mode",
                        "unsupported-layout", "unsupported-file", "symlink", "confirm-required", "anything-else"]) {
        const text = Logic.failureText(code);
        assert.ok(text.length > 0 && !text.includes(code), code);
    }
    assert.notEqual(Logic.failureText("revert-failed"), Logic.failureText("reload-failed"));

    assert.equal(Logic.guardText(["left_handed", "accel_speed"]), "마우스 좌우 버튼을 바꿨어요.");
    assert.equal(Logic.guardText(["tap_to_click"]), "탭으로 클릭을 껐어요.");
    assert.equal(Logic.guardText(["accel_speed"]), "포인터 속도를 크게 바꿨어요.");
    assert.equal(Logic.guardText(["accel_profile"]), "포인터 속도를 크게 바꿨어요.");
    assert.equal(Logic.guardText(null), "설정을 바꿨어요.");

    assert.equal(Logic.outcomeText(Logic.event(line("applied"))), "바꿨어요.");
    assert.equal(Logic.outcomeText(Logic.event(line("kept"))), "바꾼 설정을 유지했어요.");
    assert.equal(Logic.outcomeText(Logic.event(line("reverted", {cause: "requested"}))), "원래 설정으로 되돌렸어요.");
    assert.match(Logic.outcomeText(Logic.event(line("reverted", {cause: "timeout"}))), /유지를 누르지 않아/);
    assert.equal(Logic.outcomeText({kind: "failed", error: "busy"}), Logic.failureText("busy"));
    assert.equal(Logic.outcomeText(null), "");
});

test("unset and wrongly written values are said, not hidden", () => {
    const seen = known({sources: Object.assign({}, installed, {accel_speed: "invalid"})});
    assert.equal(Logic.sourceNote(seen, "accel_speed", ""), "파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.sourceNote(seen, "accel_speed", "설명."), "설명. 파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.sourceNote(seen, "tap_to_click", "설명."), "설명.");
    assert.equal(Logic.sourceNote(null, "tap_to_click"), "");
    assert.match(Logic.unsetNote(seen), /기기마다/);
    assert.equal(Logic.unsetNote(known({sources: allSet})), "");
    assert.equal(Logic.unsetNote(null), "");
});

test("a reply about one device names it and what it sets itself", () => {
    const seen = knownDevice();
    assert.deepEqual(plain(seen), {values: Object.assign({}, values, {natural_scroll: false}), sources: installed,
                                   revision, writable: true, reason: "", accepted: true, device: mouse,
                                   overrides: ["natural_scroll"]});
    assert.equal(Logic.deviceOf(seen), mouse);
    assert.equal(Logic.deviceOf(known()), "");
    assert.equal(Logic.deviceOf(null), "");
    // In the helper's own order, whatever order the line had.
    assert.deepEqual(plain(knownDevice({overrides: ["accel_speed", "natural_scroll"]}).overrides),
                     ["natural_scroll", "accel_speed"]);
    assert.deepEqual(plain(knownDevice({overrides: []}).overrides), []);
    assert.equal(Logic.hasOverrides(seen), true);
    assert.equal(Logic.hasOverrides(knownDevice({overrides: []})), false);
    assert.equal(Logic.hasOverrides(known()), false, "every device has nothing to clear");
    assert.equal(Logic.hasOverrides(null), false);
    for (const change of [{device: ""}, {device: "*"}, {device: " padded"}, {device: "padded "}, {device: 7},
                          {device: "a\nb"}, {device: "a\u0085b"}, {device: "\ud83d"}, {device: "n".repeat(257)},
                          {device: "한".repeat(86)}, {device: undefined}, {overrides: undefined}, {overrides: "all"},
                          {overrides: ["touchpad_gestures"]}, {overrides: ["scroll_method"]},
                          {overrides: ["left_handed", "left_handed"]}, {overrides: [1]}])
        assert.equal(Logic.state(deviceReply(change)), null, JSON.stringify(change));
    assert.equal(Logic.state(reply({overrides: []})), null, "settings of its own, but of no device");
    for (const name of ["m", mouse, pad, "한".repeat(85), "n".repeat(256), "a b", "마우스 😀", "--device"])
        assert.equal(Logic.validDeviceName(name), true, name);
    // What the compositor would not trim is part of the name.
    assert.equal(Logic.validDeviceName("\ufeffm"), true);
    assert.equal(Logic.validDeviceName("\u3000m"), false);
});

test("a change for one device is asked for that device", () => {
    const seen = knownDevice();
    assert.deepEqual(plain(Logic.change(seen, "natural_scroll", true)), {natural_scroll: true});
    assert.equal(Logic.change(seen, "natural_scroll", false), null, "its own entry says so already");
    // Every device taps to click and the file says so: the same value sets nothing apart.
    assert.equal(Logic.change(seen, "tap_to_click", true), null);
    assert.deepEqual(plain(Logic.change(seen, "tap_to_click", false)), {tap_to_click: false});
    // Nothing states it anywhere: writing it down for this device is a change.
    assert.deepEqual(plain(Logic.change(seen, "left_handed", false)), {left_handed: false});
    assert.equal(Logic.change(seen, "touchpad_gestures", false), null, "the gestures are not one device's");
    assert.equal(Logic.change(knownDevice({writable: false, reason: "unsupported-layout"}), "natural_scroll", true), null);

    const script = "/shell/standalone/pointer_settings.py";
    assert.deepEqual(plain(Logic.command(script, "get", null, "", mouse)), ["python3", "-B", script, "get", "--device", mouse]);
    assert.deepEqual(plain(Logic.command(script, "get", null, "", "")), ["python3", "-B", script, "get"]);
    assert.deepEqual(plain(Logic.command(script, "get", null, "", null)), ["python3", "-B", script, "get"]);
    assert.deepEqual(plain(Logic.command(script, "set", {natural_scroll: true}, revision, mouse)),
                     ["python3", "-B", script, "set", '{"natural_scroll":true}', "--expected", revision, "--interactive",
                      "--device", mouse]);
    // For one device "reset" takes its own settings away.
    assert.deepEqual(plain(Logic.command(script, "reset", null, revision, mouse)),
                     ["python3", "-B", script, "reset", "--expected", revision, "--interactive", "--device", mouse]);
    assert.deepEqual(plain(Logic.command(script, "devices")), ["python3", "-B", script, "devices"]);
    assert.deepEqual(plain(Logic.command(script, "get", null, "", "--interactive")),
                     ["python3", "-B", script, "get", "--device", "--interactive"], "a name is one word of its own");
    for (const args of [[script, "get", null, "", "*"], [script, "get", null, "", " m"], [script, "get", null, "", 5],
                        [script, "get", null, "", "a\0b"], [script, "devices", null, "", mouse],
                        [script, "set", {touchpad_gestures: false}, revision, mouse],
                        [script, "set", {natural_scroll: true, touchpad_gestures: false}, revision, mouse],
                        [script, "set", {natural_scroll: true}, "", mouse], [script, "reset", null, "latest", mouse],
                        ["", "devices"]])
        assert.equal(Logic.command(...args), null, JSON.stringify(args));
});

test("events about one device keep its name and what it sets", () => {
    const own = {device: mouse, overrides: ["natural_scroll", "left_handed"]};
    const applied = Logic.event(line("applied", own));
    assert.deepEqual(plain(applied), {kind: "applied", snapshot: Object.assign({values, sources: installed, revision}, own)});
    const merged = Logic.merged(knownDevice({accepted: null}), applied);
    assert.deepEqual([merged.device, plain(merged.overrides), merged.accepted, merged.values.natural_scroll],
                     [mouse, ["natural_scroll", "left_handed"], null, true]);
    assert.equal(Logic.hasOverrides(Logic.merged(knownDevice(), Logic.event(line("applied", {device: mouse, overrides: []})))),
                 false, "cleared");
    const pending = Logic.event(line("pending", Object.assign({seconds: 10, guard: ["left_handed"]}, own)));
    assert.deepEqual([pending.kind, pending.snapshot.device], ["pending", mouse]);
    for (const change of [{device: mouse}, {overrides: []}, {device: "*", overrides: []},
                          {device: mouse, overrides: ["touchpad_gestures"]}])
        assert.equal(Logic.event(line("applied", change)), null, JSON.stringify(change));
    // An event about every device carries neither.
    assert.equal(Logic.deviceOf(Logic.merged(known(), Logic.event(line("applied")))), "");
    assert.equal("device" in Logic.merged(known(), Logic.event(line("applied"))), false);
});

test("only a whole list of touchpads and mice is offered", () => {
    assert.deepEqual(plain(Logic.deviceList(listed([padRow, mouseRow]))), [padRow, mouseRow]);
    assert.deepEqual(plain(Logic.deviceList(listed([]))), []);
    // Supported settings are kept in the helper's order.
    const shuffled = Object.assign({}, mouseRow, {supports: ["accel_profile", "natural_scroll"]});
    assert.deepEqual(plain(Logic.deviceList(listed([shuffled]))[0].supports), ["natural_scroll", "accel_profile"]);
    const unknown = [
        null, [], "ok", {ok: true}, {ok: true, devices: []}, {ok: false, devices: [], reason: ""},
        listed([], "unsupported"), listed([], "unavailable"), listed([], "safe-mode"), listed([padRow], "unavailable"),
        listed({}), listed("none"), listed([null]), listed(["mouse"]), listed([padRow, padRow]),
        listed([Object.assign({}, padRow, {name: "*"})]), listed([Object.assign({}, padRow, {name: ""})]),
        listed([Object.assign({}, padRow, {name: " pad"})]), listed([Object.assign({}, padRow, {name: 5})]),
        listed([Object.assign({}, padRow, {kind: "keyboard"})]), listed([Object.assign({}, padRow, {kind: "tablet"})]),
        listed([Object.assign({}, padRow, {supports: "all"})]),
        listed([Object.assign({}, padRow, {supports: ["touchpad_gestures"]})]),
        listed([Object.assign({}, padRow, {supports: ["left_handed", "left_handed"]})]),
        listed([Object.assign({}, padRow, {configured: "yes"})]), listed([Object.assign({}, padRow, {configured: undefined})]),
        listed(Array.from({length: Logic.maxDevices + 1}, (_, index) => Object.assign({}, mouseRow, {name: "m" + index}))),
    ];
    for (const value of unknown) assert.equal(Logic.deviceList(value), null, JSON.stringify(value).slice(0, 90));
    assert.equal(Logic.deviceList(listed(Array.from({length: Logic.maxDevices},
        (_, index) => Object.assign({}, mouseRow, {name: "m" + index})))).length, Logic.maxDevices);
    // A name that is also a word of plain objects is still only a name.
    assert.equal(Logic.deviceList(listed([Object.assign({}, mouseRow, {name: "__proto__"}),
                                          Object.assign({}, mouseRow, {name: "constructor"})])).length, 2);

    const list = Logic.deviceList(listed([padRow, mouseRow]));
    assert.equal(Logic.sameDevices(list, Logic.deviceList(listed([padRow, mouseRow]))), true);
    assert.equal(Logic.sameDevices(list, Logic.deviceList(listed([mouseRow, padRow]))), false);
    assert.equal(Logic.sameDevices(list, Logic.deviceList(listed([padRow, Object.assign({}, mouseRow, {configured: false})]))), false);
    assert.equal(Logic.sameDevices(list, null), false);
    assert.equal(Logic.sameDevices([], []), true);
    assert.equal(Logic.deviceNamed(list, mouse).kind, "mouse");
    for (const name of ["", "mouse", mouse.toLowerCase(), null, undefined])
        assert.equal(Logic.deviceNamed(list, name), null, String(name));
    assert.equal(Logic.deviceNamed(null, mouse), null);
});

test("one device shows only what it can take, and never the gestures", () => {
    const list = Logic.deviceList(listed([padRow, mouseRow]));
    assert.deepEqual(plain(Logic.offeredKeys(list, "")), plain(Logic.keys));
    assert.deepEqual(plain(Logic.offeredKeys([], "")), plain(Logic.keys));
    assert.deepEqual(plain(Logic.offeredKeys(list, pad)), plain(Logic.deviceKeys));
    assert.deepEqual(plain(Logic.offeredKeys(list, mouse)), ["natural_scroll", "left_handed", "accel_speed", "accel_profile"]);
    assert.deepEqual(plain(Logic.offeredKeys(Logic.deviceList(listed([Object.assign({}, mouseRow, {supports: []})])), mouse)), []);
    // Unplugged a moment ago: its rows stay until every device is shown again.
    assert.deepEqual(plain(Logic.offeredKeys([], mouse)), plain(Logic.deviceKeys));
    assert.equal(Logic.offeredKeys(list, mouse).indexOf("touchpad_gestures"), -1);
    assert.deepEqual(plain(Logic.deviceKeys), plain(Logic.keys.filter(key => key !== "touchpad_gestures")));
});

test("a device is named in plain words and says whose setting a row follows", () => {
    assert.equal(Logic.kindText("touchpad"), "터치패드");
    assert.equal(Logic.kindText("mouse"), "마우스");
    assert.equal(Logic.kindText("tablet"), "");
    assert.equal(Logic.choiceText(null), "모든 기기");
    assert.equal(Logic.choiceText(padRow), "터치패드 · " + pad);
    assert.equal(Logic.choiceLabel(mouseRow), "마우스, " + mouse);
    assert.equal(Logic.choiceLabel(null), "모든 기기");
    const choices = Logic.choices(Logic.deviceList(listed([padRow, mouseRow])));
    assert.deepEqual(plain(choices.map(row => row.name)), ["", pad, mouse]);
    assert.deepEqual(plain(choices.map(Logic.choiceText)), ["모든 기기", "터치패드 · " + pad, "마우스 · " + mouse]);
    assert.deepEqual(plain(choices.map(Logic.choiceLabel)), ["모든 기기", "터치패드, " + pad, "마우스, " + mouse]);
    assert.deepEqual(plain(Logic.choices(null).map(row => row.name)), [""]);

    const seen = knownDevice();
    assert.equal(Logic.followText(seen, "natural_scroll"), "이 기기에만 따로 정했어요");
    assert.equal(Logic.followText(seen, "tap_to_click"), "모든 기기 설정을 따라요");
    assert.equal(Logic.followText(known(), "tap_to_click"), "");
    assert.equal(Logic.followText(null, "tap_to_click"), "");
    assert.equal(Logic.rowNote(seen, "tap_to_click", "설명."), "모든 기기 설정을 따라요.");
    assert.equal(Logic.rowNote(seen, "natural_scroll", "설명."), "이 기기에만 따로 정했어요.");
    assert.equal(Logic.rowNote(known(), "tap_to_click", "설명."), "설명.", "every device keeps its explanation");
    assert.equal(Logic.rowNote(null, "tap_to_click", "설명."), "설명.");
    const wrong = knownDevice({sources: Object.assign({}, installed, {natural_scroll: "invalid"})});
    assert.equal(Logic.rowNote(wrong, "natural_scroll", "설명."), "이 기기에만 따로 정했어요. 파일에 적힌 값이 올바르지 않아요.");
    assert.equal(Logic.rowTitle(seen, "accel_speed", "포인터 속도"), "포인터 속도 · 모든 기기 설정을 따라요");
    assert.equal(Logic.rowTitle(knownDevice({overrides: ["accel_speed"]}), "accel_speed", "포인터 속도"),
                 "포인터 속도 · 이 기기에만 따로 정했어요");
    assert.equal(Logic.rowTitle(known(), "accel_speed", "포인터 속도"), "포인터 속도");

    assert.match(Logic.scopeNote(known(), []), /^연결된 마우스와 터치패드에 모두 같이 적용돼요\. 기기가 지원하지 않는 항목은 바뀌지 않아요\.$/);
    assert.equal(Logic.scopeNote(known(), [padRow]), Logic.scopeNote(known(), []));
    assert.equal(Logic.scopeNote(known(), null), Logic.scopeNote(known(), []));
    assert.match(Logic.scopeNote(known(), [padRow, mouseRow]), /따로 정해 둔 기기에는/);
    assert.match(Logic.scopeNote(seen, [padRow, mouseRow]), /^이 기기에만 적용돼요\./);
    assert.match(Logic.reasonText(knownDevice({writable: false, reason: "unsupported-layout", revision: ""})), /이 기기 부분/);
    assert.match(Logic.reasonText(knownDevice({writable: false, reason: "safe-mode"})), /안전 모드/);

    // Only rows on screen are spoken for.
    const unset = knownDevice({sources: Object.assign({}, allSet, {tap_to_click: "device"})});
    assert.match(Logic.unsetNote(unset), /기기마다/);
    assert.match(Logic.unsetNote(unset, ["tap_to_click", "left_handed"]), /기기마다/);
    assert.equal(Logic.unsetNote(unset, ["natural_scroll", "left_handed"]), "");
    assert.equal(Logic.unsetNote(unset, []), "");
});

test("names, defaults and the waiting time are the helper's", () => {
    const helper = fs.readFileSync(path.join(__dirname, "../companion-shell/standalone/pointer_settings.py"), "utf8");
    const block = name => new RegExp("^" + name + " = \\{\\n([\\s\\S]*?)\\n\\}", "m").exec(helper)[1];
    const names = [...block("KEYS").matchAll(/^\s+"([a-z_]+)":/gm)].map(match => match[1]);
    assert.deepEqual(plain(Logic.keys), names);
    const defaults = {};
    for (const match of block("DEFAULTS").matchAll(/^\s+"([a-z_]+)": ([^,\n]+),?$/gm))
        defaults[match[1]] = match[2] === "True" ? true : match[2] === "False" ? false
            : match[2].startsWith('"') ? JSON.parse(match[2]) : Number(match[2]);
    assert.deepEqual(plain(Logic.defaults), defaults);
    assert.equal(Number(/^CONFIRM_SECONDS = (\d+)$/m.exec(helper)[1]), Logic.confirmSeconds);
    assert.deepEqual(plain(Logic.profiles), [.../^ACCEL_PROFILES = \(([^)]*)\)$/m.exec(helper)[1].matchAll(/"([a-z]+)"/g)]
        .map(match => match[1]));
    for (const key of Logic.keys) assert.equal(Logic.validValue(key, Logic.defaults[key]), true, key);
    // One device's settings are the ones of the [input] table.
    const tables = Object.fromEntries([...block("KEYS").matchAll(/^\s+"([a-z_]+)": \("([a-z]*)",/gm)]
        .map(match => [match[1], match[2]]));
    assert.deepEqual(plain(Logic.deviceKeys), names.filter(name => tables[name] === "input"));
    assert.match(helper, /^DEVICE_KEYS = tuple\(setting for setting, \(table, _\) in KEYS\.items\(\) if table == "input"\)$/m);
    assert.deepEqual(plain(Logic.deviceKinds), [.../^DEVICE_KINDS = \(([^)]*)\)$/m.exec(helper)[1].matchAll(/"([a-z]+)"/g)]
        .map(match => match[1]));
    assert.equal(Number(/^MAX_DEVICE_NAME_BYTES = (\d+)$/m.exec(helper)[1]), Logic.maxDeviceNameBytes);
    assert.equal(Number(/^MAX_DEVICE_ROWS = (\d+)$/m.exec(helper)[1]), Logic.maxDevices);
});
