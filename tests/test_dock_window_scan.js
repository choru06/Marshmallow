// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const {chooseWindow, dockAction} = require("./qml_js_loader")("standalone/StandaloneLogic.js");

// Pre-indexing policy, retained as an equivalence oracle.
function previousChooseWindow(windows, appId, output) {
    const matches = windows.filter(row => row.appId === appId);
    const local = matches.filter(row => row.output === output);
    const rows = local.length ? local : matches;
    if (!rows.length) return null;
    const active = rows.findIndex(row => row.active);
    return rows[(active + 1) % rows.length];
}
function previousDockAction(windows, appId, output, capabilities) {
    const row = previousChooseWindow(windows, appId, output);
    if (!row) return null;
    const matches = windows.filter(w => w.appId === appId);
    if (matches.length === 1 && row.active && (!output || row.output === output) && row.minimized === false && row.minimizable !== false && capabilities.includes("window-minimize"))
        return {verb: "minimize", row: row};
    return capabilities.includes("window-focus") ? {verb: "activate", row: row} : null;
}

test("dock reads each window app identity once even with thousands of windows", () => {
    let reads = 0;
    const windows = Array.from({length: 4096}, (_, i) => ({
        id: String(i), get appId() { reads++; return i % 3 ? "editor" : "browser"; },
        output: i % 2 ? "DP-1" : "DP-2", active: i === 1, minimized: false
    }));
    const result = dockAction(windows, "editor", "DP-1", ["window-focus"]);
    assert.equal(result.row.id, "5");
    assert.equal(reads, windows.length);
});

test("window identity and action match the previous policy across focus, output and permission cases", () => {
    let seed = 1234567;
    const random = n => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) % n);
    for (let t = 0; t < 5000; t++) {
        const n = random(50), active = random(n + 1);
        const rows = Array.from({length: n}, (_, i) => ({
            id: String(i), appId: ["editor", "browser", ""][random(3)],
            output: ["DP-1", "DP-2", null, ""][random(4)], active: i === active,
            minimized: [true, false, undefined][random(3)],
            minimizable: [true, false, undefined][random(3)]
        }));
        for (const app of ["editor", "browser", "absent", ""]) for (const output of ["DP-1", "DP-2", null, ""]) {
            const caps = [[], ["window-focus"], ["window-minimize"], ["window-focus", "window-minimize"]][random(4)];
            assert.equal(chooseWindow(rows, app, output), previousChooseWindow(rows, app, output));
            const a = dockAction(rows, app, output, caps), b = previousDockAction(rows, app, output, caps);
            assert.equal(a?.verb, b?.verb);
            assert.equal(a?.row, b?.row);
        }
    }
});

module.exports = {previousDockAction};
