// SPDX-License-Identifier: MIT
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const owners = [
    {file: "FocusScrollView.qml", id: "view", method: "scheduleReveal"},
    {file: "ToolPage.qml", id: "page", method: "revealAfterLayout"}
];
function handler(source, signal, id) {
    const match = source.match(new RegExp("(^ +)function " + signal + "\\(\\) \\{([^]*?)\\n\\1\\}", "m"));
    // The baseline has no cursor-position listener.
    return match ? new Function(id, match[2]) : () => {};
}
for (const owner of owners) {
    const source = fs.readFileSync(path.join(__dirname, "../companion-shell", owner.file), "utf8");
    const move = handler(source, "onCursorPositionChanged", owner.id);
    const layout = handler(source, "onCursorRectangleChanged", owner.id);
    test(owner.file + ": cursor navigation activates caret reveal only for a following, presented descendant", () => {
        for (const active of [false, true]) {
            for (const following of [false, true]) {
                for (const descendant of [false, true]) {
                    for (const locked of [false, true]) {
                        let requests = 0;
                        const state = {
                            presentationActive: active, followFocus: following,
                            focusPath: descendant ? [{}] : [],
                            focusedDescendant: () => descendant ? {} : null,
                            interactionLocked: locked, revealPending: false,
                            revealCaret: false, alignTallOnReveal: true,
                            [owner.method]() { if (locked) this.revealPending = true; else requests++; }
                        };
                        layout(state);
                        assert.equal(requests, 0);
                        assert.equal(state.revealPending, false);
                        assert.equal(state.revealCaret, false);
                        move(state);
                        const eligible = active && following && descendant;
                        assert.equal(state.revealCaret, eligible);
                        assert.equal(state.alignTallOnReveal, !eligible);
                        assert.equal(state.followFocus, following);
                        assert.equal(state.revealPending, eligible && locked);
                        assert.equal(requests, eligible && !locked ? 1 : 0);
                    }
                }
            }
        }
    });
}
