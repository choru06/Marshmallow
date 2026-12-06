// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

// The pairing helper is a stub Process: tests decide when (and whether) it answers.
Item {
    id: root
    width: 520
    height: 700
    Shell.PairingPanel {
        id: panel
        width: 480
        capability: true
        helperPath: "/fixture/pairctl.py"
    }
    TestCase {
        name: "PairingDeadline"
        when: windowShown
        function helper() {
            for (const item of panel.resources) if (item && item.hasOwnProperty("sentSignals")) return item;
            return null;
        }
        function test_arrangement_phase_uses_shared_motion_and_fixed_action_slot() {
            const process = helper();
            panel.theme = Object.assign({}, panel.stockThemes.Strawberry,
                {motionEnabled: true, reducedMotion: false, travel: 12, fades: true});
            const pose = findChild(panel, "pairStatusTransition");
            const slot = findChild(panel, "pairActionSlot");
            panel.refresh();
            verify(pose.running);
            const height = slot.height;
            const reply = JSON.stringify({ok: true, capability: true, canRestore: true,
                canClear: true, ratio: "1:1", orientation: "landscape", windows: [], liveIds: []});
            process.stdout.text = reply;
            process.running = false;
            process.exited(0, 0);
            tryCompare(panel, "busy", false);
            compare(panel.presentationPhase, "clear");
            verify(findChild(panel, "pairClear").visible);
            verify(!findChild(panel, "pairApply").enabled);
            compare(slot.height, height);
            panel.reducedMotion = true;
            tryCompare(pose, "running", false);
            compare(pose.poseY, 0);
            compare(pose.poseScale, 1);
            // Restore the fixture for the remaining deadline tests.
            panel.theme = panel.stockThemes.Strawberry;
            panel.reducedMotion = false;
        }
        function test_a_helper_that_never_answers_is_stopped() {
            const process = helper();
            verify(process !== null);
            panel.refresh();
            verify(panel.busy);
            compare(process.command[2], "list");
            const deadline = findChild(panel, "pairingDeadline");
            verify(deadline.running);
            deadline.triggered();
            verify(process.sentSignals.indexOf(15) >= 0, "the stuck helper is asked to stop");
            process.running = false;
            tryCompare(panel, "busy", false);
        }
        function test_output_arriving_after_the_exit_is_still_read() {
            const process = helper();
            panel.refresh();
            const reply = JSON.stringify({ok: true, capability: true, canRestore: false, ratio: "1:1",
                                          orientation: "landscape", windows: [], liveIds: []});
            process.stdout.text = reply.slice(0, 20);
            process.running = false;
            process.exited(0, 0);
            wait(50);
            verify(panel.busy, "a half reply waits for the rest");
            process.stdout.text = reply;
            tryCompare(panel, "busy", false);
            compare(findChild(panel, "pairingDeadline").running, false);
        }
    }
}
