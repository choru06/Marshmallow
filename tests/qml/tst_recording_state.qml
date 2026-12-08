// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    Shell.RecordingState { id: recording; allowed: true }
    Component { id: freshRecording; Shell.RecordingState {} }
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
        function test_unused_worker_is_created_only_after_allowed_start() {
            const fresh = createTemporaryObject(freshRecording, root);
            verify(fresh !== null);
            compare(findChild(fresh, "recordingWorker"), null);
            verify(!fresh.start());
            compare(findChild(fresh, "recordingWorker"), null);
            fresh.allowed = true;
            verify(fresh.start());
            const job = findChild(fresh, "recordingWorker");
            verify(job !== null && job.running);
            job.running = false;
            job.exited(1, 0);
            tryCompare(fresh, "phase", "idle");
            verify(fresh.start());
            compare(findChild(fresh, "recordingWorker"), job);
            job.running = false;
            job.exited(1, 0);
            tryCompare(fresh, "phase", "idle");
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
