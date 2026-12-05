// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

// C26: the blur helper exits when KWin restarts; translucent finishes must
// come back instead of staying opaque for the rest of the session.
Item {
    id: root
    Shell.BlurMonitor { id: monitor }
    TestCase {
        name: "BlurMonitor"
        function cleanup() {
            monitor.wanted = false;
            monitor.available = false;
        }
        function test_exited_helper_is_started_again() {
            monitor.wanted = true;
            compare(monitor.running, true);
            monitor.stdout.read("1");
            compare(monitor.available, true);
            // KWin restarted: the helper's socket closed and it exited.
            monitor.running = false;
            compare(monitor.available, false, "no blur is claimed while the helper is gone");
            compare(monitor.retry.running, true);
            tryCompare(monitor, "running", true, 3000, "the helper is started again");
            monitor.running = false;
            compare(monitor.retry.interval, 2000, "repeated exits wait longer");
        }
        function test_late_output_does_not_enable_disabled_blur() {
            monitor.wanted = true;
            monitor.stdout.read("1");
            compare(monitor.available, true);
            monitor.wanted = false;
            monitor.stdout.read("1");
            compare(monitor.available, false);
        }
        function test_not_restarted_when_blur_is_not_wanted() {
            monitor.wanted = true;
            monitor.wanted = false;
            compare(monitor.running, false);
            compare(monitor.retry.running, false);
            wait(1200);
            compare(monitor.running, false);
        }
    }
}
