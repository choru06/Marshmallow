// SPDX-License-Identifier: MIT
// Check that every scroll owner used by PointerPull honors its token contract.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");
const shell = path.join(__dirname, "../companion-shell");
const logic = fs.readFileSync(path.join(shell, "ScrollContactLogic.js"), "utf8").replace(/^\.pragma library\s*/m, "");
const ctx = vm.createContext({});
vm.runInContext(logic, ctx);
const files = { "Launcher.qml": 3, "DockScene.qml": 2, "Island.qml": 1 };
for (const [file, expected] of Object.entries(files)) {
    test(file + " returns and releases exact scroll contact leases", () => {
        const src = fs.readFileSync(path.join(shell, file), "utf8");
        if (file === "Launcher.qml") {
            // Category and recent rows share the implementation, each with
            // its own lock. Still require all four actual scroll owners.
            assert.match(src, /component BrowseStrip: Flickable\s*\{[^]*?HoldLock\s*\{\s*id: hold; view: strip/);
            assert.deepEqual([...src.matchAll(/\bBrowseStrip\s*\{\s*id: (\w+)/g)].map(m => m[1]),
                ["filterStrip", "recentScroll"]);
        }
        const acquire = [...src.matchAll(/function acquireScrollLock\(([^)]*)\)\s*\{([^}]*)\}/g)];
        const release = [...src.matchAll(/function releaseScrollLock\(([^)]*)\)\s*\{([^}]*)\}/g)];
        assert.equal(acquire.length, expected);
        assert.equal(release.length, expected);
        for (let i=0; i<expected; ++i) {
            let state = ctx.fresh();
            const owner = {
                acquire(immediate) {
                    const result = ctx.acquire(state);
                    state = immediate ? ctx.begin(result.state) : result.state;
                    return result.token;
                },
                release(token) { state = ctx.release(state, token); }
            };
            const names = Object.fromEntries(["hold","actionHold","gridHold","pinnedHold","previewHold","activityHold"].map(n=>[n,owner]));
            const build = m => new Function(...Object.keys(names), "return function("+m[1]+"){"+m[2]+"}")(...Object.values(names));
            const take = build(acquire[i]), drop = build(release[i]);
            const first = take(false), second = take(true);
            assert.ok(Number.isSafeInteger(first) && first > 0);
            assert.ok(Number.isSafeInteger(second) && second > first);
            assert.equal(state.leases.length, 2);
            assert.equal(state.locked, true);
            drop(first);
            drop(first);
            assert.equal(state.leases.length, 1);
            assert.equal(state.locked, true);
            state = ctx.clear(state);
            const third = take(true);
            drop(second);
            assert.ok(third > second);
            assert.equal(state.leases.length, 1);
            drop(third);
            assert.equal(state.leases.length, 0);
            assert.equal(state.locked, false);
        }
    });
}
