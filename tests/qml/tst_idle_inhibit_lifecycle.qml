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
            worker().processId=1234;
        }
        function cleanup() {
            if (lease.busy) lease.stop();
            worker().running=false;
            tryCompare(lease,"phase","idle");
        }
        function test_old_tick_cannot_expire_new_screen_lease() {
            verify(lease.startScreen(60));
            let replaced=false;
            const replaceLease=()=>{
                if (lease.lastScreenTick!==3600000 || replaced) return;
                replaced=true;
                verify(lease.stop());
                verify(lease.startScreen(15));
            };
            lease.lastScreenTickChanged.connect(replaceLease);
            try {
                lease.tickScreen(3600000);
                verify(replaced);
                verify(lease.screenRequested);
                compare(lease.minutes,15);
                compare(lease.lastScreenTick,0);
                compare(lease.screenDeadline,900000);
            } finally { lease.lastScreenTickChanged.disconnect(replaceLease); }
        }
        function test_exit_notification_cannot_admit_a_nested_lease() {
            verify(lease.start(15));
            worker().running=false;
            let attempted=false, nested=null;
            const reenter=()=>{
                if (attempted || !lease.message.includes("연결이 종료")) return;
                attempted=true;
                lease.stop();
                nested=lease.start(30);
            };
            lease.messageChanged.connect(reenter);
            try {
                lease.finish(lease.ticket);
                verify(attempted);
                compare(nested,false);
                verify(!worker().running);
                compare(lease.phase,"idle");
                compare(lease.minutes,0);
            } finally { lease.messageChanged.disconnect(reenter); }
            verify(lease.start(30));
        }
        function test_startup_timeout_does_not_cancel_replacement() {
            verify(lease.start(15));
            worker().running=false;
            let attempted=false, nested=null;
            const reenter=()=>{
                if (attempted || !lease.message.includes("응답이 없습니다")) return;
                attempted=true;
                lease.stop();
                nested=lease.start(30);
            };
            lease.messageChanged.connect(reenter);
            try {
                findChild(lease,"idleInhibitStartup").triggered();
                verify(attempted);
                compare(nested,false);
                compare(lease.phase,"idle");
                compare(worker().sentSignals.length,0);
                verify(lease.message.includes("응답이 없습니다"));
                verify(!findChild(lease,"idleInhibitShutdown").running);
            } finally { lease.messageChanged.disconnect(reenter); }
            verify(lease.start(30));
        }
        function test_terminal_phase_observer_cannot_replace_worker() {
            verify(lease.start(15));
            worker().running=false;
            let attempted=false, nested=null;
            const reenter=()=>{
                if (attempted || lease.phase!=="stopping") return;
                attempted=true;
                lease.finish(lease.ticket);
                nested=lease.start(30);
            };
            lease.phaseChanged.connect(reenter);
            try {
                lease.accept(JSON.stringify({version:1,kind:"idle-inhibit",state:"expired"}));
                verify(attempted);
                compare(nested,false);
                compare(lease.phase,"idle");
                compare(lease.minutes,0);
                compare(worker().sentSignals.length,0);
                verify(!findChild(lease,"idleInhibitShutdown").running);
            } finally { lease.phaseChanged.disconnect(reenter); }
            verify(lease.start(30));
        }
        function test_elapsed_clock_is_reset_per_request_and_expiry_is_exact() {
            const clock=findChild(lease,"idleInhibitElapsedClock");
            verify(clock!==null);
            clock.sample=123456;
            verify(lease.startScreen(15));
            compare(clock.sample,0);
            compare(lease.screenDeadline,900000);
            lease.tickScreen(899999);
            compare(lease.remainingMinutes,1);
            lease.tickScreen(1);
            compare(lease.lastScreenTick,899999);
            compare(lease.screenDeadline,900000);
            lease.tickScreen(900000);
            compare(lease.phase,"idle");
            clock.sample=999999;
            verify(lease.startScreen(30));
            compare(clock.sample,0);
            compare(lease.remainingMinutes,30);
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
        function test_pre_pid_cancellation_never_signals_process_group() {
            worker().processId=0;
            verify(lease.start(15));
            verify(lease.stop());
            compare(worker().sentSignals.length,0);
            tryCompare(lease,"phase","idle");
            worker().processId=1234;
            verify(lease.start(30));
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
        function test_ticket_revocation_and_reentry_do_not_dispatch() {
            for (const method of ["start","startScreen"]) {
                let nested=null;
                const revoke=()=>{
                    nested=lease.start(30);
                    lease.sessionAllowed=false;
                    lease.sessionAllowed=true;
                };
                lease.ticketChanged.connect(revoke);
                try {
                    verify(!lease[method](15));
                    compare(nested,false);
                    compare(lease.phase,"idle");
                    verify(!worker().running);
                } finally { lease.ticketChanged.disconnect(revoke); }
            }
        }
        function test_late_start_after_failed_launch_is_kill_bounded() {
            verify(lease.start(15));
            worker().running=false;
            lease.finish(lease.ticket);
            compare(lease.phase,"idle");
            worker().running=true;
            worker().started();
            compare(lease.phase,"stopping");
            const shutdown=findChild(lease,"idleInhibitShutdown");
            verify(shutdown.running);
            compare(worker().sentSignals.slice(-1)[0],15);
            shutdown.triggered();
            compare(worker().sentSignals.slice(-1)[0],9);
            verify(!lease.start(30));
        }
        function test_screen_protocol_loss_during_initial_publication_is_permanent() {
            for (const boundary of ["ticket","phase","mode"]) {
                const disconnect=()=>{
                    if (boundary==="phase" && lease.phase!=="starting") return;
                    if (boundary==="mode" && lease.mode!=="screen") return;
                    lease.screenAvailable=false;
                    lease.screenAvailable=true;
                };
                const signal=boundary==="ticket" ? lease.ticketChanged
                    : boundary==="phase" ? lease.phaseChanged : lease.modeChanged;
                signal.connect(disconnect);
                try {
                    verify(!lease.startScreen(15));
                    compare(lease.phase,"idle");
                    verify(!lease.screenRequested);
                } finally { signal.disconnect(disconnect); }
            }
        }
    }
}
