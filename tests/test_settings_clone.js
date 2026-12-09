// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const vm = require("node:vm");
const schema = require("./qml_js_loader")("SettingsSchema.js");

test("ordinary and special own keys preserve their descriptors and order", () => {
    const original = JSON.parse('{"z":1,"__proto__":{"polluted":true},"constructor":{"x":2},"toString":"test","1":3,"nested":[{"y":5}]}');
    const copied = schema.clone(original);
    assert.equal(JSON.stringify(copied), JSON.stringify(original));
    assert.equal(Object.getPrototypeOf(copied), Object.getPrototypeOf(schema.clone({})));
    for (const k of Object.keys(original)) {
        const d = Object.getOwnPropertyDescriptor(copied, k);
        assert.equal(d.enumerable && d.writable && d.configurable, true);
    }
    assert.equal(copied.polluted, undefined);
    copied.nested[0].y = 9;
    assert.equal(original.nested[0].y, 5);
});

test("inherited setters and non-writable inherited keys cannot intercept copying", () => {
    vm.runInContext(`
        var setterCalls = 0;
        Object.defineProperty(Object.prototype, "marshmallowTestSetter", {
            configurable: true, set() { setterCalls++; }
        });
        Object.defineProperty(Object.prototype, "marshmallowTestReadonly", {
            configurable: true, writable: false, value: 7
        });
    `, schema);
    try {
        const original = JSON.parse('{"marshmallowTestSetter":1,"marshmallowTestReadonly":2}');
        original.tasks = [{id:"a"}];
        for (const copied of [schema.clone(original), schema.copyOptions(original)]) {
            assert.equal(JSON.stringify(copied), JSON.stringify(original));
            assert.equal(Object.hasOwn(copied, "marshmallowTestSetter"), true);
            assert.equal(Object.hasOwn(copied, "marshmallowTestReadonly"), true);
        }
        assert.equal(schema.setterCalls, 0);
        assert.equal(schema.copyOptions(original).tasks, original.tasks);
    } finally {
        vm.runInContext('delete Object.prototype.marshmallowTestSetter; delete Object.prototype.marshmallowTestReadonly;', schema);
    }
});

test("copyOptions retains inherited task array as an own property only", () => {
    const tasks = [{id:"a"}];
    const input = Object.create({tasks});
    input.nested = {value: 1};
    const result = schema.copyOptions(input);
    assert.equal(Object.hasOwn(result, "tasks"), true);
    assert.equal(result.tasks, tasks);
    assert.notEqual(result.nested, input.nested);
    assert.equal(schema.clone(input).tasks, undefined);
});
