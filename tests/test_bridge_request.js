// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");
const logic = vm.runInNewContext(fs.readFileSync(path.join(__dirname,"../companion-shell/BridgeRequestLogic.js"),"utf8")
    .replace(/^\.pragma library\s*$/m, "") + "\n({copyLaunch})");

test("helper launches reject invalid executable and argv without coercion", () => {
    for (const command of [null, {}, "helper", [], [""], [null], [42], ["helper", 42],
        ["helper", false], ["helper", {}], ["helper", undefined], ["helper", , "x"],
        ["hel\0per"], ["helper", "arg\0tail"]]) {
        assert.equal(logic.copyLaunch(command, {}), null);
    }
});

test("environment preserves literal strings and explicit unsets, rejects malformed entries", () => {
    for (const environment of [null, [], new Date(), {A: undefined}, {A: true}, {A: 1}, {A: {}},
        {A: []}, {"": "x"}, {"A=B": "x"}, {"A\0B": "x"}, {A: "x\0y"}]) {
        assert.equal(logic.copyLaunch(["helper"], environment), null);
    }
    const environment = JSON.parse('{"EMPTY":"","REMOVE":null,"space name":"a=b","__proto__":"literal"}');
    const result = logic.copyLaunch(["/a path/helper", "", "$HOME", "a b", "줄\n바꿈"], environment);
    assert.deepEqual(JSON.parse(JSON.stringify(result)), {command: ["/a path/helper", "", "$HOME", "a b", "줄\n바꿈"], environment});
    assert.equal(Object.prototype.hasOwnProperty.call(result.environment, "__proto__"), true);
    assert.equal(result.environment.__proto__, "literal");
});

test("a validated launch owns its own argv and environment snapshot", () => {
    const args = ["helper", "one"];
    const environment = {PAYLOAD: "old", REMOVE: null};
    const result = logic.copyLaunch(args, environment);
    args[0] = "other";
    args.push("extra");
    environment.PAYLOAD = "new";
    delete environment.REMOVE;
    assert.deepEqual(JSON.parse(JSON.stringify(result)), {command: ["helper", "one"], environment: {PAYLOAD: "old", REMOVE: null}});
});

test("argv shape changes during accessors cannot drop or append launch arguments", () => {
    const shortened = ["helper", "--dry-run"];
    Object.defineProperty(shortened, 0, {get() { shortened.length = 1; return "helper"; }});
    assert.equal(logic.copyLaunch(shortened, {}), null);
    const extended = ["helper"];
    Object.defineProperty(extended, 0, {get() { extended.push("--unexpected"); return "helper"; }});
    assert.equal(logic.copyLaunch(extended, {}), null);
});

test("a changing or invalid proxy length cannot validate an empty argv", () => {
    let reads = 0;
    const command = new Proxy(["helper"], {get(target, key, receiver) {
        if (key === "length") return ++reads === 1 ? 1 : 0;
        return Reflect.get(target, key, receiver);
    }});
    assert.equal(logic.copyLaunch(command, {}), null);
    for (const length of [-1, 1.5, "1", NaN, Infinity, 0x100000000]) {
        const invalid = new Proxy(["helper"], {get(target, key, receiver) {
            return key === "length" ? length : Reflect.get(target, key, receiver);
        }});
        assert.equal(logic.copyLaunch(invalid, {}), null);
    }
});

test("deleted environment entries cannot fall through to inherited values", () => {
    const environment = Object.create({SECOND: "inherited"});
    Object.defineProperty(environment, "FIRST", {enumerable: true, get() {
        delete environment.SECOND;
        return "first";
    }});
    environment.SECOND = "own";
    assert.equal(logic.copyLaunch(["helper"], environment), null);
});

test("stable accessors retain literal launch values", () => {
    const command = ["helper", "--dry-run"];
    Object.defineProperty(command, 0, {get() { return "helper"; }});
    const environment = {get PAYLOAD() { return "literal"; }};
    assert.deepEqual(JSON.parse(JSON.stringify(logic.copyLaunch(command, environment))),
        {command: ["helper", "--dry-run"], environment: {PAYLOAD: "literal"}});
});

test("environment shape changes cannot silently omit a new explicit unset", () => {
    const environment = {get PAYLOAD() {
        this.REMOVE = null;
        return "literal";
    }};
    assert.equal(logic.copyLaunch(["helper"], environment), null);
});

for (const replace of [false, true]) {
    test(replace ? "an environment accessor cannot swap the key set at equal size"
        : "an environment accessor cannot retain a deleted key", () => {
        const environment = {REMOVE: null, get PAYLOAD() {
            delete this.REMOVE;
            if (replace) this.OTHER = null;
            return "literal";
        }};
        assert.equal(logic.copyLaunch(["helper"], environment), null);
    });
}

test("environment enumeration changes cannot retain a newly hidden key", () => {
    const environment = {REMOVE: null, get PAYLOAD() {
        Object.defineProperty(this, "REMOVE", {enumerable: false});
        return "literal";
    }};
    assert.equal(logic.copyLaunch(["helper"], environment), null);
});

test("environment key order and nonenumerable metadata are not part of the launch shape", () => {
    const target = {get PAYLOAD() {
        Object.defineProperty(this, "metadata", {value: 42, configurable: true});
        return "literal";
    }, REMOVE: null};
    let reads = 0;
    const environment = new Proxy(target, {ownKeys(obj) {
        const keys = Reflect.ownKeys(obj);
        return ++reads % 2 ? keys : keys.reverse();
    }});
    assert.deepEqual(JSON.parse(JSON.stringify(logic.copyLaunch(["helper"], environment))),
        {command: ["helper"], environment: {PAYLOAD: "literal", REMOVE: null}});
});

test("the standalone daemon replaces only ported Python helpers", () => {
    const native = (command, daemon = "/opt/daemon", compositor = "hyprland") => [...logic.copyLaunch(command, {}, daemon, compositor).command];
    const script = name => ["python3", "-B", "/opt/shell/" + name];
    assert.deepEqual(native([...script("bridge.py"), "time-settings", "zone", "UTC", "Asia/Seoul"]),
        ["/opt/daemon", "--helper", "time-settings", "zone", "UTC", "Asia/Seoul"]);
    assert.deepEqual(native(["python3", "bridge.py", "storage"]), ["/opt/daemon", "--helper", "storage"]);
    for (const verb of ["lock-external-storage", "power-off-external-storage"])
        assert.deepEqual(native([...script("bridge.py"), verb, "sdc1", "a".repeat(64)]),
            ["/opt/daemon", "--helper", verb, "sdc1", "a".repeat(64)]);
    // A passphrase request is never routed through argv-only helpers.
    assert.deepEqual(native([...script("bridge.py"), "unlock-external-storage", "sdc1", "a".repeat(64)]),
        [...script("bridge.py"), "unlock-external-storage", "sdc1", "a".repeat(64)]);
    assert.deepEqual(native([...script("recording_result.py"), "play", "/x.webm"]),
        ["/opt/daemon", "--helper", "recording", "play", "/x.webm"]);
    assert.deepEqual(native([...script("snap_zone_profile.py"), "slot-read", "everyday"]),
        ["/opt/daemon", "--helper", "snap-zones", "slot-read", "everyday"]);
    for (const [file, prefix, verb] of [["recent_files.py", ["recent"], "list"], ["favorite_folders.py", ["folders"], "validate"],
            ["session_extras.py", [], "palette-pick"], ["originals.py", ["icons"], "--bridge-catalogue"], ["bridge.py", [], "wifi-nearby"],
            ["bridge.py", [], "startup-apps-run"], ["bridge.py", [], "default-app"], ["bridge.py", [], "printers"]])
        assert.deepEqual(native([...script(file), verb]), ["/opt/daemon", "--helper", ...prefix, verb]);
    assert.deepEqual(native([...script("bridge.py"), "session", "suspend-locked"]),
        ["/opt/daemon", "--helper", "session", "suspend-locked", "/opt/shell/shell.qml"]);
    for (const verb of [["session", "lock"], ["capabilities"]]) {
        assert.deepEqual(native([...script("bridge.py"), ...verb]), ["/opt/daemon", "--helper", ...verb]);
        assert.deepEqual(native([...script("bridge.py"), ...verb], "/opt/daemon", "kwin"), [...script("bridge.py"), ...verb]);
    }
    assert.deepEqual(native([...script("standalone/session_diagnostics.py"), "--bridge"]),
        ["/opt/daemon", "--helper", "diagnostics", "--bridge", "/opt/shell/shell.qml"]);
    const lab = ["python3", "/opt/apps/lab/cli.py", "--request"];
    assert.deepEqual(native([...lab, '{"op":"overrides"}']), ["/opt/daemon", "--helper", "app-overrides", "/opt/apps/lab/cli.py"]);
    assert.deepEqual(native([...lab, '{"op":"list"}']), [...lab, '{"op":"list"}']);
    for (const command of [[...script("bridge.py"), "magnifier"], [...script("other.py"), "storage"],
                           script("bridge.py"), ["gio", "bridge.py", "storage"], [...script("bridge.py"), "toString"]])
        assert.deepEqual(native(command), command);
    for (const daemon of ["", null])
        assert.deepEqual(native([...script("bridge.py"), "storage"], daemon), [...script("bridge.py"), "storage"]);
});

test("native default groups preserve the format order and an unset association in either slot", () => {
    for (const [category, first, second] of [["web", "", "browser.desktop"], ["image", "photo.desktop", ""]]) {
        for (const args of [["default-apps", category],
                ["set-default-app", category, "new.desktop", "--confirm", first, second]]) {
            const command = ["python3", "-B", "/opt/shell/bridge.py", ...args];
            const native = logic.copyLaunch(command, {}, "/opt/daemon", "niri");
            assert.deepEqual([...native.command], ["/opt/daemon", "--helper", ...args]);
        }
    }
});

test("power inspection and checked confirmation have exact, native-only argv", () => {
    const daemon = "/opt/shell with spaces/bin/marshmallow-daemon";
    for (const prefix of [["python3", "bridge.py"], ["python3", "-B", "/opt/shell with spaces/bridge.py"]]) {
        for (const action of ["reboot", "poweroff"]) {
            for (const args of [["session-inhibitors", action], ["session", action, "--check"]]) {
                const request = [...prefix, ...args];
                const result = logic.copyLaunch(request, {}, daemon, "marshmallow", true);
                assert.deepEqual([...result.command], [daemon, "--helper", ...args]);
                for (const [binary, desktop] of [["", "marshmallow"], [daemon, "kwin"], ["", ""]])
                    assert.equal(logic.copyLaunch(request, {}, binary, desktop, true), null);
            }
            for (const args of [["session", action], ["session", action, "--force"],
                    ["session", action, "--check", "extra"], ["session-inhibitors", action, "--check"]])
                assert.equal(logic.copyLaunch([...prefix, ...args], {}, daemon, "marshmallow", true), null);
            const unchecked = [...prefix, "session", action];
            assert.equal(logic.copyLaunch(unchecked, {}, "", "marshmallow", true), null);
            assert.equal(logic.copyLaunch(unchecked, {}, "", "", true), null);
            assert.deepEqual([...logic.copyLaunch(unchecked, {}, daemon, "kwin", true).command], unchecked);
        }
    }
    const plasma = ["python3", "-B", "bridge.py", "session", "reboot"];
    assert.deepEqual([...logic.copyLaunch(plasma, {}, "", "", false).command], plasma);
    assert.equal(logic.copyLaunch([...plasma, "--check"], {}, "", "", false), null);
    assert.equal(logic.copyLaunch(["python3", "bridge.py", "session-inhibitors", "logout"], {}, daemon, "marshmallow", true), null);
});
