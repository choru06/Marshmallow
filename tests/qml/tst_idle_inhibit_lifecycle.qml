// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell/standalone" as Standalone

Item {
    Standalone.IdleInhibitState { id: lease; screenAvailable: true }
    TestCase {
        name: "IdleInhibitLifecycle"
        function worker() { return findChild(lease,"idleInhibitWorker"); }
        function init() {
            lease.sessionAllowed=true;
            lease.screenAvailable=true;
            worker().sentSignals=[];
        }
        function cleanup() {
            if (lease.busy) lease.stop();
            worker().running=false;
            tryCompare(lease,"phase","idle");
        }
        function test_command_change_revocation_does_not_launch() {
            const revoke = () => {
                lease.sessionAllowed=false;
                lease.sessionAllowed=true;
            };
            worker().commandChanged.connect(revoke);
            try {
                verify(!lease.start(15));
                compare(lease.phase,"idle");
                verify(!worker().running);
            } finally { worker().commandChanged.disconnect(revoke); }
            verify(lease.start(30));
        }
        function test_screen_activation_revocation_is_not_reported_successful() {
            const revoke = () => {
                if (lease.phase==="active") {
                    lease.sessionAllowed=false;
                    lease.sessionAllowed=true;
                }
            };
            lease.phaseChanged.connect(revoke);
            try {
                verify(!lease.startScreen(15));
                verify(!lease.screenRequested);
                compare(lease.phase,"idle");
                verify(lease.message.includes("해제"));
            } finally { lease.phaseChanged.disconnect(revoke); }
        }
        function test_revocation_during_mode_publication_clears_state() {
            const revoke = () => {
                if (lease.mode!=="") {
                    lease.sessionAllowed=false;
                    lease.sessionAllowed=true;
                }
            };
            lease.modeChanged.connect(revoke);
            try {
                verify(!lease.startScreen(15));
                compare(lease.minutes,0);
                compare(lease.screenDeadline,0);
                verify(!lease.start(15));
                compare(lease.phase,"idle");
                compare(lease.minutes,0);
                verify(!worker().running);
            } finally { lease.modeChanged.disconnect(revoke); }
        }
        function test_late_started_signal_after_revocation_is_terminated() {
            verify(lease.start(15));
            lease.sessionAllowed=false;
            compare(lease.phase,"stopping");
            const count=worker().sentSignals.length;
            worker().started();
            compare(worker().sentSignals.length,count+1);
            compare(worker().sentSignals.slice(-1)[0],15);
        }
    }
}
