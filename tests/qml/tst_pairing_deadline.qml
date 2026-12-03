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
