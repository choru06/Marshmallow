// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const qml = fs.readFileSync(path.join(__dirname, "../companion-shell/ToolChoice.qml"), "utf8");
const scope = vm.createContext({});
for (const name of ["popupExtent", "popupHeight"]) {
    const match = qml.match(new RegExp("    function " + name + "\\([^]*?\\n    }"));
    assert.ok(match, name);
    vm.runInContext(match[0], scope);
}
test("closed and open menus have the same size from the option count", () => {
    assert.equal(scope.popupHeight(3,52,4,280,720,4),164);
    assert.equal(scope.popupHeight(0,52,4,280,720,4),8);
    assert.equal(scope.popupHeight(30,52,4,280,720,4),280);
    assert.equal(scope.popupHeight(30,52,4,280,36,4),28);
    assert.equal(scope.popupExtent(400,200,4),192);
});
test("viewport budgets remain finite and bounded under resize", () => {
    for (const n of [0,1,2,3,7,30,1000]) for (const w of [0,1,8,12,36,48,52,100,200,280,300,720,1920,NaN]) {
        for (const margin of [0,4,12]) for (const cap of [0,52,280,600]) {
            const h=scope.popupHeight(n,52,4,cap,w,margin);
            assert.ok(Number.isFinite(h) && h>=0 && h<=cap && h<=n*52+8);
            if (Number.isFinite(w)) assert.ok(h<=Math.max(0,w-2*margin));
            assert.equal(h, Math.min(n*52+8,cap,Number.isFinite(w)?Math.max(0,w-2*margin):Infinity));
        }
    }
    for (const v of [-1,NaN,Infinity]) {
        assert.equal(scope.popupExtent(v,200,4),0);
        assert.equal(scope.popupHeight(v,52,4,280,720,4),8);
    }
});
