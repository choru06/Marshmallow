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
            recording.nativeMode=false;
            recording.lastPath="";
            recording.recentRecordings=[];
            recording.resultInfo=null;
        }
        function cleanup() {
            if (recording.busy) {
                worker().running=false;
                worker().exited(1,0);
                tryCompare(recording,"phase","idle");
            }
        }
        function savedPath(i) {
            return "/tmp/Recordings/marshmallow-20261207-123456-"+String(i).padStart(32,"0")+".webm";
        }
        function save(path) {
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"stopping"});
            line({phase:"saved",path:path});
            finish(0,0);
        }
        function resultProcess() {
            return findChild(findChild(recording,"recordingResultWorker"),"bridgeWorker");
        }
        function finishResult(value) {
            const process=resultProcess();
            process.stdout.text=JSON.stringify(value);
            process.stdout.streamFinished();
            process.running=false;
            process.exited(0,0);
            tryCompare(recording,"resultBusy",false);
        }
        function test_history_is_bounded_and_result_actions_are_scoped() {
            for (let i=0;i<9;i++) save(savedPath(i));
            compare(recording.recentRecordings.length,8);
            compare(recording.recentRecordings[0].path,savedPath(8));
            verify(!recording.runResult("play",savedPath(0)));
            verify(!recording.runResult("play","/tmp/invalid.webm"));
            verify(recording.runResult("inspect",savedPath(1)));
            verify(!recording.start());
            verify(!recording.runResult("play",savedPath(8)));
            compare(resultProcess().command.slice(-2),["inspect",savedPath(1)]);
            finishResult({ok:true,value:{path:savedPath(1),bytes:1024,duration:1.25}});
            compare(recording.resultInfo.bytes,1024);
            compare(recording.resultInfo.duration,1.25);
            verify(recording.runResult("play",savedPath(8)));
            finishResult({ok:true,value:{path:savedPath(1),requested:true}});
            verify(recording.message.includes("확인하세요"));
        }
        function test_late_metadata_after_lock_is_discarded() {
            save(savedPath(1));
            verify(recording.runResult("inspect",savedPath(1)));
            recording.allowed=false;
            recording.allowed=true;
            finishResult({ok:true,value:{path:savedPath(1),bytes:1024,duration:1.0}});
            compare(recording.resultInfo,null);
            compare(recording.recentRecordings.length,1);
        }
        function test_native_request_uses_approval_and_native_result_path() {
            recording.nativeMode=true;
            verify(recording.start());
            verify(worker().command[2].endsWith("/native_record.py"));
            line({phase:"selecting"});
            verify(recording.message.includes("Super+Alt+R"));
            compare(recording.phase,"selecting");
            line({phase:"connecting"});
            line({phase:"recording"});
            verify(recording.stop());
            line({phase:"stopping"});
            const nativePath="/tmp/Recordings/marshmallow-native-1760000000-123456789-12-0.webm";
            line({phase:"saved",path:"/tmp/Recordings/marshmallow-20261207-123456-"+"a".repeat(32)+".webm"});
            compare(recording.terminal,null);
            line({phase:"saved",path:nativePath});
            compare(recording.lastPath,"");
            finish(0,0);
            compare(recording.lastPath,nativePath);
        }
        function test_backend_change_cancels_active_lease() {
            verify(recording.start());
            verify(worker().command[2].endsWith("/portal_record.py"));
            recording.nativeMode=true;
            compare(recording.phase,"stopping");
            compare(worker().sentSignals.slice(-1)[0],15);
            finish(0,0);
            compare(recording.lastPath,"");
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
