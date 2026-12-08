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
