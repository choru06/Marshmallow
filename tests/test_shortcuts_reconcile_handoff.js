// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../companion-shell/ShortcutsWidget.qml"), "utf8");
const navigation = fs.readFileSync(path.join(__dirname, "../companion-shell/ShortcutsNavigation.js"), "utf8");
const method = name => {
    const start = source.indexOf("    function " + name + "(");
    assert.ok(start >= 0, name);
    return source.slice(start, source.indexOf("\n    }", start) + 6);
};
function fixture() {
    const items = Array.from({length: 12}, (_, i) => ({id: String(i)}));
    let pageSnapshot = {size: 6, pages: 1, page: 0, entries: []};
    let requestedPage = 0;
    let changed = null, scheduled = false, rows = [], nesting = 0, maxNesting = 0;
    const ctx = vm.createContext({
        allEntries: items, compact: false, rowsReady: true, reconciling: false,
        pendingReconcile: null, publishingPage: -1, rowRecords: [], nextRowKey: 0,
        inputActive: true, focusedPin: () => null, focusPin: () => false,
        pager: {activeFocus: false}, openApps: {activeFocus: false},
        appModel: {},
        ListSync: {syncKeyed(model, role, keys) {
            assert.equal(role, "entryKey");
            rows = Array.from(keys);
        }},
        reconcileTimer: {start() { scheduled = true; }, stop() { scheduled = false; }}
    });
    ctx.ShortcutsNavigation = vm.runInContext(navigation.replace(/^\.pragma library\s*$/m, "") + "\n({pageLayout})", ctx);
    Object.defineProperties(ctx, {
        pageSnapshot: {get: () => pageSnapshot, set: value => {
            pageSnapshot = value;
            nesting++;
            maxNesting = Math.max(nesting, maxNesting);
            if (changed) changed();
            nesting--;
        }},
        entries: {get: () => pageSnapshot.entries},
        requestedPage: {get: () => requestedPage, set: value => {
            if (value === requestedPage) return;
            requestedPage = value;
            // Execute the actual property-change handler, including the
            // suppression of our own writes but not a nested external write.
            vm.runInContext(source.match(/^    onRequestedPageChanged: (.+)$/m)[1], ctx);
        }}
    });
    for (const name of ["reconcile", "flushReconcile", "goToPage"]) {
        if (source.includes("    function " + name + "(")) vm.runInContext(method(name), ctx);
    }
    ctx.reconcile(false, "");
    return {
        ctx, items,
        onPublish(fn) { changed = fn; },
        reflow() { ctx.reconcile(false, ""); },
        flush() {
            let passes = 0;
            while (scheduled) {
                assert.ok(++passes <= 8, "deferred work must converge");
                scheduled = false;
                ctx.flushReconcile();
            }
        },
        check(expected) {
            assert.deepEqual(Array.from(pageSnapshot.entries, x => x.id), expected);
            assert.deepEqual(rows, Array.from(ctx.rowRecords, x => x.key));
            assert.deepEqual(Array.from(ctx.rowRecords, x => x.entry.id), expected);
            assert.equal(requestedPage, pageSnapshot.page);
            assert.equal(maxNesting, 1, "never publish a nested reconciliation");
        }
    };
}
test("model changes during a page publication are reconciled, including a capacity change", () => {
    const f = fixture();
    f.onPublish(() => {
        f.onPublish(null);
        f.ctx.allEntries = [f.items[11], f.items[10], f.items[9], f.items[8]];
        f.reflow();
        f.ctx.compact = true;
        f.reflow();
    });
    f.ctx.goToPage(1, "");
    f.flush();
    f.check(["11","10","9","8"]);
    assert.equal(f.ctx.pageSnapshot.size, 4);
});
test("a newer explicit navigation queued during publication wins without nested row writes", () => {
    const f = fixture();
    f.onPublish(() => {
        f.onPublish(null);
        f.ctx.goToPage(0, "");
        f.ctx.goToPage(2, "11");
        f.ctx.allEntries = f.items.slice().reverse();
        f.reflow();
    });
    f.ctx.goToPage(1, "");
    f.flush();
    f.check(["11","10","9","8","7"]);
    assert.equal(f.ctx.pageSnapshot.page, 0, "resolve queued destination against latest model");
});
test("external requestedPage change during publication is not lost to internal page write", () => {
    const f = fixture();
    f.onPublish(() => {
        f.onPublish(null);
        f.ctx.requestedPage = 2;
    });
    f.ctx.goToPage(1, "");
    f.flush();
    f.check(["10","11"]);
});
test("ordinary navigation stays synchronous and preserves the live row key", () => {
    const f = fixture();
    const first = f.ctx.rowRecords[0].key;
    f.ctx.goToPage(0, "");
    f.check(["0","1","2","3","4"]);
    assert.equal(f.ctx.rowRecords[0].key, first);
    f.ctx.goToPage(2, "");
    f.check(["10","11"]);
});
