// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: root
    width: 600
    height: 400
    QtObject {
        id: testTheme
        property bool animationsEnabled: true
        property bool motionEnabled: true
        property bool reducedMotion: false
        property real speed: 1
        property bool fades: true
        property real motionStrength: 1
        property real motionDistance: 12
    }
    Component { id: sequence; Shell.StartupReveal { theme: testTheme } }
    Component { id: gate; Shell.ClipboardPasteGate {} }
    TestCase {
        name: "StartupAndPaste"
        when: windowShown
        function init() {
            failOnWarning(/.*/);
            testTheme.reducedMotion = false;
            testTheme.fades = true;
            testTheme.motionStrength = 1;
            testTheme.motionDistance = 12;
            testTheme.animationsEnabled = true;
            testTheme.speed = 1;
        }
        function test_startup_finishes_on_input_and_reduced_motion() {
            const reveal = createTemporaryObject(sequence, root);
            verify(reveal !== null);
            verify(reveal.bar < 1);
            reveal.finish();
            compare(reveal.bar, 1);
            compare(reveal.dock, 1);
            compare(reveal.widgets, 1);
            testTheme.reducedMotion = true;
            const reduced = createTemporaryObject(sequence, root);
            verify(reduced.finished);
            compare(reduced.widgets, 1);
        }
        function test_startup_respects_fade_and_spatial_policy() {
            testTheme.fades = false;
            const reveal = createTemporaryObject(sequence, root);
            verify(reveal !== null);
            compare(reveal.widgets, 1);
            verify(reveal.widgetsScale < 1);
            verify(reveal.widgetsY !== 0);
            reveal.finish();
            compare(reveal.widgetsScale, 1);
            compare(reveal.widgetsY, 0);
            testTheme.motionDistance = 0;
            const still = createTemporaryObject(sequence, root);
            verify(still.finished);
            compare(still.widgets, 1);
            compare(still.widgetsScale, 1);
            compare(still.widgetsY, 0);
        }
        function test_startup_preference_change_settles_every_pose() {
            testTheme.speed = 0.5;
            const reveal = createTemporaryObject(sequence, root);
            verify(reveal !== null);
            tryVerify(() => reveal.stage >= 1, 2000);
            testTheme.animationsEnabled = false;
            verify(reveal.finished);
            for (const value of [reveal.bar, reveal.dock, reveal.widgets,
                reveal.barScale, reveal.dockScale, reveal.widgetsScale])
                compare(value, 1);
            for (const value of [reveal.barY, reveal.dockY, reveal.widgetsY])
                compare(value, 0);
        }
        function test_startup_recipe_change_finishes_without_replaying() {
            testTheme.speed = 0.5;
            const reveal = createTemporaryObject(sequence, root);
            verify(reveal !== null);
            verify(!reveal.finished);
            testTheme.speed = 1;
            tryCompare(reveal, "finished", true);
            compare(reveal.stage, 3);
            compare(reveal.tick.running, false);
            compare(reveal.completion.running, false);
            compare(reveal.deadline.running, false);
            compare(reveal.barPose.running, false);
            compare(reveal.dockPose.running, false);
            compare(reveal.widgetsPose.running, false);
            wait(200);
            compare(reveal.stage, 3);
            compare(reveal.bar, 1);
            compare(reveal.dock, 1);
            compare(reveal.widgets, 1);
        }
        function test_paste_gate_retires_privacy_during_arm() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            paste.allowed = true;
            paste.shellFocused = true;
            paste.eligibleValues = ["fixture"];
            Quickshell.clipboardText = "fixture";
            let once = false;
            const retire = () => {
                if (once) return;
                once = true;
                paste.allowed = false;
                paste.allowed = true;
            };
            paste.expectedChanged.connect(retire);
            try {
                verify(!paste.arm("123","fixture"));
                verify(!paste.pending);
                compare(paste.expected,"");
                compare(paste.target,"");
                compare(paste.armedAt,0);
                paste.shellFocused = false;
                paste.activeKey = "123";
                verify(!paste.worker.running);
            } finally { paste.expectedChanged.disconnect(retire); }
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(paste.arm("123","fixture"));
            paste.shellFocused = false;
            paste.activeKey = "123";
            verify(paste.worker.running);
        }
        function test_paste_gate_waits_and_fires_only_once() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            const transport = findChild(paste, "pasteWorker");
            const worker = findChild(transport, "bridgeWorker");
            paste.allowed = true;
            paste.shellFocused = true;
            Quickshell.clipboardText = "한글";
            verify(paste.arm("123", "한글"));
            paste.activeKey = "123";
            verify(!worker.running);
            paste.shellFocused = false;
            verify(worker.running);
            compare(worker.command[1], "-B");
            compare(worker.command[3], "paste-key");
            compare(worker.command[4], "123");
            verify(!paste.pending);
            paste.activeKey = "";
            paste.activeKey = "123";
            compare(worker.command[4], "123");
        }
        function test_paste_gate_revalidates_during_pending_release() {
            for (const change of ["privacy", "history", "focus", "clipboard"]) {
                const paste = createTemporaryObject(gate, root);
                paste.allowed = true;
                paste.shellFocused = true;
                paste.eligibleValues = ["fixture"];
                Quickshell.clipboardText = "fixture";
                verify(paste.arm("123","fixture"));
                const retire = () => {
                    if (paste.pending) return;
                    if (change === "privacy") { paste.allowed=false; paste.allowed=true; }
                    if (change === "history") { paste.eligibleValues=[]; paste.eligibleValues=["fixture"]; }
                    if (change === "focus") { paste.activeKey="456"; paste.activeKey="123"; }
                    if (change === "clipboard") { Quickshell.clipboardText="other"; Quickshell.clipboardText="fixture"; }
                };
                paste.pendingChanged.connect(retire);
                try {
                    paste.shellFocused=false;
                    paste.activeKey="123";
                    verify(!paste.pending);
                    verify(!paste.worker.running, change);
                    compare(paste.handoff,null);
                    compare(paste.expected,"");
                } finally { paste.pendingChanged.disconnect(retire); }
            }
        }
        function test_paste_gate_cancels_when_shared_history_is_deleted() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            paste.allowed = true;
            paste.shellFocused = true;
            paste.eligibleValues = ["first", "second"];
            Quickshell.clipboardText = "first";
            verify(paste.arm("123", "first"));
            paste.eligibleValues = ["second", "first"];
            verify(paste.pending, "reordering does not invalidate the selection");
            paste.eligibleValues = ["second"];
            verify(!paste.pending);
            verify(paste.message.includes("삭제"));
            paste.activeKey = "123";
            paste.shellFocused = false;
            verify(!paste.worker.running);
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(!paste.arm("123", "first"));
            verify(paste.arm("123", "second"));
            paste.eligibleValues = [];
            verify(!paste.pending);
            verify(!paste.worker.running);
        }
        function test_paste_gate_cancels_immediately_and_never_resumes_after_restore() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            paste.allowed = true;
            paste.shellFocused = true;
            Quickshell.clipboardText = "old";
            verify(paste.arm("123", "old"));
            Quickshell.clipboardText = "other";
            verify(!paste.pending);
            verify(paste.message.includes("클립보드가 바뀌어"));
            Quickshell.clipboardText = "old";
            paste.shellFocused = false;
            paste.activeKey = "123";
            verify(!paste.worker.running);
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(paste.arm("123", "old"));
            Quickshell.clipboardText = "";
            verify(!paste.pending);
            Quickshell.clipboardText = "old";
            paste.activeKey = "123";
            paste.shellFocused = false;
            verify(!paste.worker.running);
        }
        function test_paste_gate_observed_changes_after_focus_loss() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            paste.allowed = true;
            paste.shellFocused = true;
            Quickshell.clipboardText = "old";
            verify(paste.arm("123", "old"));
            paste.shellFocused = false;
            Quickshell.clipboardText = "";
            verify(paste.pending, "Wayland may temporarily hide clipboard data");
            Quickshell.clipboardText = "new";
            verify(!paste.pending, "a different readable value invalidates the request");
            Quickshell.clipboardText = "old";
            paste.activeKey = "123";
            verify(!paste.worker.running);
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(paste.arm("123", "old"));
            paste.shellFocused = false;
            Quickshell.clipboardText = "";
            verify(paste.pending);
            paste.activeKey = "123";
            verify(!paste.pending, "the final comparison still fails closed");
            verify(!paste.worker.running);
            paste.activeKey = "";
            paste.shellFocused = true;
            Quickshell.clipboardText = "old";
            verify(paste.arm("123", "old"));
            paste.shellFocused = false;
            Quickshell.clipboardText = "";
            Quickshell.clipboardText = "old";
            verify(paste.pending);
            paste.activeKey = "123";
            verify(paste.worker.running, "a readable matching clipboard passes the existing final gate");
        }
        function test_paste_gate_rejects_elapsed_or_rolled_back_clock_before_timer_delivery() {
            const paste = createTemporaryObject(gate, root);
            verify(paste !== null);
            paste.allowed = true;
            Quickshell.clipboardText = "old";
            for (const offset of [-5000, 5000]) {
                paste.activeKey = "";
                paste.shellFocused = true;
                verify(paste.arm("123", "old"));
                paste.armedAt = Date.now() + offset;
                paste.shellFocused = false;
                paste.activeKey = "123";
                verify(!paste.pending);
                verify(!paste.worker.running);
                compare(paste.armedAt, 0);
                verify(paste.message.includes("시간"));
            }
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(paste.arm("123", "old"));
            const armed = paste.armedAt;
            paste.shellFocused = false;
            paste.activeKey = "123";
            verify(paste.worker.running);
            compare(paste.armedAt, 0);
            // The helper receives the original lease, not a refreshed timestamp.
            verify(armed > 0);
        }

        function test_paste_gate_cancels_on_focus_or_clipboard_change() {
            const paste = createTemporaryObject(gate, root);
            paste.allowed = true;
            paste.shellFocused = true;
            Quickshell.clipboardText = "old";
            verify(paste.arm("123", "old"));
            paste.activeKey = "456";
            verify(!paste.pending);
            paste.activeKey = "";
            verify(paste.arm("123", "old"));
            Quickshell.clipboardText = "new";
            paste.shellFocused = false;
            paste.activeKey = "123";
            verify(!paste.pending);
            verify(!paste.worker.running);
            paste.activeKey = "";
            paste.shellFocused = true;
            verify(paste.arm("123", "new"));
            paste.allowed = false;
            verify(!paste.pending);
        }
    }
}
