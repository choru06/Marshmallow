// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    Shell.RecordingState { id: recording; allowed: true }
    TestCase {
        name: "RecordingState"
        function worker() { return findChild(recording,"recordingWorker"); }
        function line(value) { worker().stdout.read(JSON.stringify(value)); }
        function finish(code,status) {
            worker().running=false;
            worker().exited(code,status);
            tryCompare(recording,"phase","idle");
        }
        function init() {
            recording.allowed=true;
            recording.lastPath="";
        }
        function cleanup() {
            if (recording.busy) {
                worker().running=false;
                worker().exited(1,0);
                tryCompare(recording,"phase","idle");
            }
        }
        function test_stopping_progress_does_not_rearm_after_exit() {
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"recording"});
            const preparation = findChild(recording,"recordingPreparation");
            const watchdog = findChild(recording,"recordingShutdown");
            preparation.triggered();
            compare(recording.phase,"recording");
            verify(recording.stop());
            verify(watchdog.running);
            line({phase:"stopping",reason:"manual"});
            // A single-shot timer becomes inactive after firing. Simulate that
            // state without killing the fixture process; later progress must
            // not establish another deadline.
            watchdog.stop();
            line({phase:"stopping",reason:"manual"});
            verify(!watchdog.running);
            worker().running=false;
            worker().exited(0,0);
            verify(!watchdog.running);
            line({phase:"stopping",reason:"manual"});
            verify(!watchdog.running);
            worker().exited(1,1);
            const path="/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm";
            line({phase:"saved",path:path});
            tryCompare(recording,"phase","idle");
            compare(recording.lastPath,path);
        }
        function test_revocation_during_start_prevents_portal_launch() {
            const w = worker();
            for (const boundary of ["generation","phase","command"]) {
                const revoke = () => {
                    if (boundary === "phase" && recording.phase !== "selecting") return;
                    recording.allowed=false;
                    recording.allowed=true;
                };
                const signal = boundary === "generation" ? recording.generationChanged
                    : boundary === "phase" ? recording.phaseChanged : w.commandChanged;
                signal.connect(revoke);
                try {
                    // Force a distinct command so the command signal is emitted.
                    if (boundary === "command") {
                        signal.disconnect(revoke);
                        w.command=["fixture"];
                        signal.connect(revoke);
                    }
                    verify(!recording.start());
                    compare(recording.phase,"idle");
                    verify(!w.running);
                    verify(!findChild(recording,"recordingPreparation").running);
                } finally { signal.disconnect(revoke); }
            }
            verify(recording.start());
            finish(1,0);
        }
        function test_late_started_after_revocation_is_terminated() {
            verify(recording.start());
            recording.allowed=false;
            recording.allowed=true;
            const count=worker().sentSignals.length;
            worker().started();
            compare(worker().sentSignals.length,count+1);
            compare(worker().sentSignals.slice(-1)[0],15);
            finish(1,0);
        }
        function test_late_start_after_failed_start_is_drained() {
            verify(recording.start());
            const w = worker();
            w.running=false;
            recording.finish(recording.generation);
            compare(recording.phase,"idle");
            w.running=true;
            w.started();
            compare(recording.phase,"stopping");
            verify(recording.aborting);
            const shutdown=findChild(recording,"recordingShutdown");
            verify(shutdown.running);
            compare(w.sentSignals.slice(-1)[0],15);
            verify(!recording.start());
            shutdown.triggered();
            compare(w.sentSignals.slice(-1)[0],9);
            finish(1,0);
            verify(recording.start());
            finish(1,0);
        }
        function test_progress_stop_and_exit_before_success() {
            verify(recording.start());
            verify(!recording.start());
            compare(recording.phase,"selecting");
            line({phase:"recording"});
            compare(recording.phase,"selecting");
            line({phase:"connecting"});
            line({phase:"recording"});
            compare(recording.phase,"recording");
            verify(recording.stop());
            compare(worker().sentSignals.slice(-1)[0],2);
            line({phase:"recording"});
            compare(recording.phase,"stopping");
            const path="/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm";
            line({phase:"saved",path:path});
            compare(recording.lastPath,"");
            verify(!recording.start());
            finish(0,0);
            compare(recording.lastPath,path);
        }
        function test_automatic_stop_explains_reason_only_after_verified_save() {
            const path="/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm";
            for (const [reason, label] of [["time-limit","30분"],["size-limit","용량"]]) {
                verify(recording.start());
                line({phase:"connecting"});
                line({phase:"recording"});
                line({phase:"stopping",reason:reason});
                verify(recording.message.includes(label));
                line({phase:"saved",path:path});
                verify(!recording.message.includes("저장했습니다"));
                finish(0,0);
                compare(recording.lastPath,path);
                verify(recording.message.includes(label) && recording.message.includes("저장했습니다"));
            }
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"recording"});
            line({phase:"stopping",reason:"time-limit"});
            line({phase:"saved",path:path});
            finish(1,0);
            verify(!recording.message.includes("저장했습니다"));
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"recording"});
            line({phase:"stopping",reason:"untrusted reason"});
            line({phase:"saved",path:path});
            finish(0,0);
            compare(recording.message,"녹화 영상을 저장했습니다.");
        }
        function test_lock_aborts_and_rejects_late_saved() {
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"recording"});
            recording.allowed=false;
            compare(recording.phase,"stopping");
            compare(worker().sentSignals.slice(-1)[0],15);
            line({phase:"saved",path:"/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm"});
            finish(0,0);
            compare(recording.lastPath,"");
            verify(!recording.start());
        }
        function test_session_revocation_during_selection_or_connection() {
            for (const phase of ["selecting","connecting"]) {
                recording.allowed=true;
                verify(recording.start());
                if (phase==="connecting") line({phase:"connecting"});
                compare(recording.phase,phase);
                recording.allowed=false;
                compare(recording.phase,"stopping");
                compare(worker().sentSignals.slice(-1)[0],15);
                // Returning to the foreground cannot restart the revoked request.
                recording.allowed=true;
                line({phase:"recording"});
                compare(recording.phase,"stopping");
                finish(1,0);
                compare(recording.lastPath,"");
            }
        }
        function test_invalid_path_and_failed_exit_do_not_publish() {
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"stopping"});
            line({phase:"saved",path:"/tmp/../Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm"});
            finish(0,0);
            compare(recording.lastPath,"");
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"stopping"});
            line({phase:"saved",path:"/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm"});
            finish(1,0);
            compare(recording.lastPath,"");
        }
    }
}
