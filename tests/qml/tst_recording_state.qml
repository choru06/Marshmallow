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
            failOnWarning(/.*/);
            recording.allowed=true;
            recording.nativeMode=false;
            recording.lastPath="";
            recording.recentRecordings=[];
            recording.resultInfo=null;
        }
        function cleanup() {
            const process=resultProcess();
            if (process.running) {
                process.stdout.text=JSON.stringify({ok:false});
                process.stdout.streamFinished();
                process.running=false;
                process.exited(1,0);
                tryCompare(recording,"resultBusy",false);
            }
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
        function test_result_launch_revoked_before_helper_dispatch() {
            save(savedPath(1));
            const target=recording.recentRecordings[0];
            const process=resultProcess();
            let nested=null;
            const revoke=()=>{
                if (!recording.resultTarget) return;
                nested=recording.start();
                recording.allowed=false;
                recording.allowed=true;
            };
            recording.resultTargetChanged.connect(revoke);
            try {
                verify(!recording.runResult("play",target.path));
                compare(nested,false);
                verify(!process.running);
                compare(recording.resultTarget,null);
            } finally { recording.resultTargetChanged.disconnect(revoke); }
            verify(recording.runResult("inspect",target.path));
            finishResult({ok:true,value:{path:target.path,bytes:1024,duration:1}});
            compare(recording.resultInfo.target,target);
        }
        function test_transient_history_removal_retires_result() {
            save(savedPath(1));
            const rows=recording.recentRecordings;
            const target=rows[0];
            verify(recording.runResult("inspect",target.path));
            recording.recentRecordings=[];
            recording.recentRecordings=rows;
            finishResult({ok:true,value:{path:target.path,bytes:1024,duration:1}});
            compare(recording.resultInfo,null);
            verify(recording.runResult("inspect",target.path));
            finishResult({ok:true,value:{path:target.path,bytes:1024,duration:1}});
            compare(recording.resultInfo.target,target);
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
        function test_result_path_modes_do_not_accept_the_other_backend() {
            const portalPath = savedPath(1);
            const nativePath = "/tmp/Recordings/marshmallow-native-1760000000-123456789-12-0.webm";
            verify(recording.validPath(portalPath));
            verify(recording.validPath(nativePath));
            verify(recording.validPath(portalPath, false));
            verify(recording.validPath(nativePath, true));
            verify(!recording.validPath(portalPath, true));
            verify(!recording.validPath(nativePath, false));
            for (const bad of ["", "relative/Recordings/x.webm", "/tmp/../Recordings/x.webm",
                    portalPath + "/extra", portalPath + "\u0000", null, 12]) {
                verify(!recording.validPath(bad));
                verify(!recording.validPath(bad, true));
                verify(!recording.validPath(bad, false));
            }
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
        function test_native_elapsed_label_stops_at_native_limit() {
            recording.nativeMode=true;
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"recording"});
            recording.startedAt=Date.now()-120000;
            tryCompare(recording,"elapsed",60,1500);
            compare(recording.elapsedLabel,"01:00");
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
        function test_failed_first_exit_cannot_publish_native_history() {
            recording.nativeMode=true;
            verify(recording.start());
            line({phase:"connecting"});
            line({phase:"stopping"});
            worker().running=false;
            worker().exited(1,0);
            worker().exited(0,0);
            line({phase:"saved",path:"/tmp/Recordings/marshmallow-native-1760000000-123456789-12-0.webm"});
            tryCompare(recording,"phase","idle");
            compare(recording.lastPath,"");
            compare(recording.recentRecordings.length,0);
        }
        function test_replaced_history_row_discards_pending_metadata() {
            save(savedPath(1));
            verify(recording.runResult("inspect",savedPath(1)));
            recording.recentRecordings=[{path:savedPath(1),savedAt:Date.now()}];
            finishResult({ok:true,value:{path:savedPath(1),bytes:1024,duration:1}});
            compare(recording.resultInfo,null);
        }
        function test_failed_result_exit_never_accepts_success_payload() {
            save(savedPath(1));
            verify(recording.runResult("inspect",savedPath(1)));
            const process=resultProcess();
            process.stdout.text=JSON.stringify({ok:true,value:{path:savedPath(1),bytes:1024,duration:1}});
            process.stdout.streamFinished();
            process.running=false;
            process.exited(1,0);
            tryCompare(recording,"resultBusy",false);
            compare(recording.resultInfo,null);
            verify(recording.message.includes("확인하세요"));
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
        function test_backend_changes_during_start_prevent_dispatch() {
            const w=worker();
            for (const boundary of ["generation","phase","command"]) {
                const change=()=>{
                    if (boundary==="phase" && recording.phase!=="selecting") return;
                    recording.nativeMode=!recording.nativeMode;
                };
                const signal=boundary==="generation" ? recording.generationChanged
                    : boundary==="phase" ? recording.phaseChanged : w.commandChanged;
                w.command=["fixture"];
                signal.connect(change);
                try {
                    verify(!recording.start());
                    compare(recording.phase,"idle");
                    verify(!w.running);
                } finally { signal.disconnect(change); }
            }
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
        function test_starting_pid_zero_is_never_signalled_and_late_child_is_drained() {
            const w=worker();
            w.processId=0;
            try {
                verify(recording.start());
                const before=w.sentSignals.length;
                verify(recording.stop());
                compare(w.sentSignals.length,before);
                compare(recording.phase,"stopping");
                w.processId=4321;
                w.running=true;
                w.started();
                compare(w.sentSignals.slice(-1)[0],2);
                recording.allowed=false;
                compare(w.sentSignals.slice(-1)[0],15);
                finish(1,0);
            } finally { w.processId=Qt.binding(()=>w.running ? 1234 : null); }
        }
        function test_expired_shutdown_reaches_late_positive_pid() {
            const w=worker();
            w.processId=0;
            try {
                verify(recording.start());
                const before=w.sentSignals.length;
                verify(recording.stop());
                findChild(recording,"recordingShutdown").triggered();
                compare(w.sentSignals.length,before);
                w.processId=4321;
                w.running=true;
                w.started();
                compare(w.sentSignals.slice(-1)[0],9);
                finish(1,0);
            } finally { w.processId=Qt.binding(()=>w.running ? 1234 : null); }
        }
        function test_late_failed_start_rearms_watchdog() {
            verify(recording.start());
            const startup=findChild(recording,"recordingStartup");
            startup.stop();
            startup.triggered();
            compare(recording.phase,"selecting");
            worker().running=false;
            verify(startup.running);
            tryCompare(recording,"phase","idle",2000);
            verify(recording.start());
            finish(1,0);
        }
        function test_running_false_after_drain_releases_recording() {
            verify(recording.start());
            const w=worker();
            w.exited(1,0);
            wait(600);
            compare(recording.phase,"selecting");
            w.running=false;
            tryCompare(recording,"phase","idle",2000);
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
        function test_completion_revocation_preserves_previous_receipt() {
            for (const key of ["lastPath","recentRecordings","message","phase"]) {
                recording.allowed=true;
                recording.lastPath="";
                recording.recentRecordings=[];
                save(savedPath(1));
                const prior=recording.recentRecordings;
                let armed=true;
                const revoke=()=>{
                    const hit=key==="lastPath" ? recording.lastPath===savedPath(2)
                        : key==="recentRecordings" ? recording.recentRecordings[0]?.path===savedPath(2)
                        : key==="message" ? recording.message.includes("저장했습니다")
                        : recording.phase==="idle";
                    if (!armed || !hit) return;
                    armed=false;
                    recording.allowed=false;
                    recording.allowed=true;
                };
                const signal=recording[key+"Changed"];
                signal.connect(revoke);
                try { save(savedPath(2)); }
                finally { signal.disconnect(revoke); }
                verify(!armed);
                compare(recording.lastPath,savedPath(1));
                compare(recording.recentRecordings,prior);
                verify(!recording.message.includes("저장했습니다"));
                save(savedPath(3));
                compare(recording.lastPath,savedPath(3));
                compare(recording.recentRecordings.length,2);
            }
        }
        function test_progress_revocation_keeps_abort_state_and_deadline() {
            for (const target of ["connecting","recording","stopping"]) {
                verify(recording.start());
                if (target!=="connecting") line({phase:"connecting"});
                if (target==="stopping") line({phase:"recording"});
                let armed=true;
                const revoke=()=>{
                    if (!armed || recording.phase!==target) return;
                    armed=false;
                    recording.allowed=false;
                    recording.allowed=true;
                };
                recording.phaseChanged.connect(revoke);
                try { line({phase:target,reason:"time-limit"}); }
                finally { recording.phaseChanged.disconnect(revoke); }
                verify(!armed);
                compare(recording.phase,"stopping");
                verify(recording.message.includes("잠겼거나"));
                verify(!findChild(recording,"recordingPreparation").running);
                compare(worker().sentSignals.slice(-1)[0],15);
                finish(1,0);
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
