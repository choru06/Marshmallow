// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const finish = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, "../companion-shell/ControlTileFinish.js"), "utf8")
    .replace(/^\.pragma library\s*$/m, ""), finish);
const plain = value => JSON.parse(JSON.stringify(value));
const off = {enabled: false, edge: 0, light: 0, shade: 0};

test("edge lighting leaves the central content strip untouched", () => {
    for (const width of [48, 60, 92, 140, 360]) {
        for (const height of [48, 60, 72, 96]) {
            for (const content of [30, 34, 40, 48, 64, 96]) {
                const p = finish.profile(width, height, content, 60, 45, false, false);
                if (!p.enabled) { assert.deepEqual(plain(p), off); continue; }
                assert.ok(p.edge >= 2 && p.edge <= 5);
                assert.ok(p.edge * 2 + content + 4 <= height + 1e-9);
                assert.ok(p.light <= 0.24 && p.shade <= 0.18);
            }
        }
    }
    assert.ok(finish.profile(140, 60, 34, 60, 45, false, false).enabled);
});

test("zero strengths, restricted quality and invalid geometry stay flat", () => {
    for (const args of [[140,60,34,0,0,false,false], [140,60,34,60,45,true,false],
        [0,60,34,60,45,false,false], [140,0,34,60,45,false,false],
        [140,60,60,60,45,false,false], [NaN,60,34,60,45,false,false],
        [140,60,-1,60,45,false,false]]) {
        assert.deepEqual(plain(finish.profile(...args)), off);
    }
});

test("gloss and texture are independent, bounded and hover only boosts the rim", () => {
    const gloss = finish.profile(140,60,34,100,0,false,false);
    const texture = finish.profile(140,60,34,0,100,false,false);
    const hover = finish.profile(140,60,34,60,45,false,true);
    const rest = finish.profile(140,60,34,60,45,false,false);
    assert.equal(gloss.shade, 0);
    assert.equal(texture.light, 0);
    assert.ok(gloss.light > 0 && texture.shade > 0);
    assert.equal(hover.edge, rest.edge);
    assert.ok(hover.light > rest.light && hover.shade === rest.shade);
    assert.deepEqual(plain(finish.profile(140,60,34,999,-40,false,true)),
        plain(finish.profile(140,60,34,100,0,false,true)));
});
