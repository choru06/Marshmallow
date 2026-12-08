// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

// Run the production QML function bodies without a Qt runtime, following
// test_timer_search.js. Qt Quick integration still belongs to the QML suites.
function loadFunctions(file, names, scope) {
    const source = fs.readFileSync(path.join(__dirname, "../companion-shell", file), "utf8");
    const bodies = names.map(name => {
        const start = source.indexOf("    function " + name + "(");
        const end = source.indexOf("\n    }", start);
        assert.ok(start >= 0 && end > start, name + " is present");
        return source.slice(start, end + 6);
    });
    return new Function("scope", "with (scope) {\n" + bodies.join("\n")
        + "\nreturn {" + names.join(",") + "};\n}")(scope);
}

function fixture({ownsFocus = false, openerAvailable = true, fallbackAvailable = true} = {}) {
    const events = [];
    const target = (name, available) => ({
        visible: available, enabled: available,
        forceActiveFocus() { events.push(name); }
    });
    const scope = {
        available: true, confirming: true, opener: target("opener", openerAvailable),
        focusFallback: target("fallback", fallbackAvailable),
        cancel: {activeFocus: ownsFocus}, confirm: {activeFocus: false},
        deadline: {stop() { events.push("stop"); }},
        Qt: {TabFocusReason: 1},
        canceled() { events.push("canceled"); },
        confirmed() { events.push("confirmed"); }
    };
    const logic = loadFunctions("templates/InlineConfirmBar.qml", ["close", "cancelConfirmation", "accept"], scope);
    return {scope, logic, events};
}

test("automatic cancellation does not steal unrelated focus, even with an available opener", () => {
    for (const openerAvailable of [true, false]) {
        const f = fixture({openerAvailable});
        f.logic.cancelConfirmation(false);
        assert.deepEqual(f.events, ["stop", "canceled"]);
        assert.equal(f.scope.confirming, false);
        assert.equal(f.scope.opener, null);
        f.logic.cancelConfirmation(false);
        f.logic.accept();
        assert.deepEqual(f.events, ["stop", "canceled"]);
    }
});

test("automatic cancellation restores focus only when its confirmation owned focus", () => {
    for (const openerAvailable of [true, false]) for (const fallbackAvailable of [true, false]) {
        const f = fixture({ownsFocus: true, openerAvailable, fallbackAvailable});
        const expected = openerAvailable ? ["opener"] : fallbackAvailable ? ["fallback"] : [];
        f.logic.cancelConfirmation(false);
        assert.deepEqual(f.events, ["stop", ...expected, "canceled"]);
    }
});

test("explicit cancel and accept retain their normal focus-return and signal contract", () => {
    for (const action of ["cancelConfirmation", "accept"]) for (const openerAvailable of [true, false]) {
        const f = fixture({openerAvailable});
        f.logic[action]();
        assert.deepEqual(f.events, ["stop", openerAvailable ? "opener" : "fallback",
            action === "accept" ? "confirmed" : "canceled"]);
    }
});

test("unavailable fallback or opener is never focused", () => {
    const f = fixture({ownsFocus: true, openerAvailable: false, fallbackAvailable: false});
    f.logic.cancelConfirmation(false);
    assert.deepEqual(f.events, ["stop", "canceled"]);
    const g = fixture({ownsFocus: true});
    g.scope.opener.enabled = false;
    g.logic.cancelConfirmation(false);
    assert.deepEqual(g.events, ["stop", "fallback", "canceled"]);
});

test("calendar selection focuses synchronously and defers only scrolling", () => {
    const events = [], queue = [];
    const scope = {
        monthAnchorDay: 0, copyMessage: "old", followingToday: true, selectedDate: null,
        dateAtNoon: (y, m, d) => new Date(y, m, d, 12),
        revealSelected: focus => events.push(["reveal", focus]),
        dateSelected: () => events.push(["selected"]),
        calendar: {revealSelected: focus => events.push(["reveal", focus])},
        Qt: {callLater: callback => queue.push(callback)}
    };
    const logic = loadFunctions("CalendarWidget.qml", ["select"], scope);
    assert.equal(logic.select(new Date(2024, 1, 29), true, 31), true);
    assert.equal(scope.monthAnchorDay, 31);
    assert.deepEqual(events, [["reveal", true], ["selected"]]);
    queue.shift()();
    assert.deepEqual(events.at(-1), ["reveal", false]);
    events.length = 0;
    assert.equal(logic.select(new Date(2024, 2, 1), false), true);
    queue.shift()();
    assert.deepEqual(events, [["selected"], ["reveal", false]]);
    assert.equal(logic.select(new Date(NaN), true), false);
    assert.equal(queue.length, 0);
});

test("task and clipboard snapshot invalidation uses automatic cancellation", () => {
    for (const confirming of [true, false]) for (const canClear of [true, false])
        for (const same of [true, false]) {
            const events = [];
            const scope = {clearBar: {confirming, cancelConfirmation: value => events.push(value)},
                canClear, clearTarget: [], tasks: {sameCompleted: () => same}};
            loadFunctions("TasksWidget.qml", ["checkClearConfirmation"], scope).checkClearConfirmation();
            assert.deepEqual(events, confirming && (!canClear || !same) ? [false] : []);
        }
    for (const confirming of [true, false]) {
        const events = [];
        const scope = {clearBar: {confirming, cancelConfirmation: value => events.push(value)}, clearSnapshot: {}};
        loadFunctions("SessionExtrasCard.qml", ["cancelClear"], scope).cancelClear();
        assert.deepEqual(events, confirming ? [false] : []);
        assert.equal(scope.clearSnapshot, null);
    }
});

test("calendar goal invalidation uses automatic cancellation and clears its target", () => {
    const events = [];
    const scope = {ddayBar: {confirming: true, cancelConfirmation: value => events.push(value)}, ddayTarget: {}};
    loadFunctions("CalendarWidget.qml", ["cancelDday"], scope).cancelDday();
    assert.deepEqual(events, [false]);
    assert.equal(scope.ddayTarget, null);
});
