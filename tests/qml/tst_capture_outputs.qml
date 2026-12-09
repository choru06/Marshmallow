// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

// Two outputs share one CaptureState, as in shell.qml. Each output mirrors
// ScreenShell's hide handler: a busy window arrangement or notification
// hand-off keeps its page, and the shared capture must not run over it.
Item {
    id: root
    width: 200
    height: 200
    QtObject { id: oldScreen; property string name: "DP-1" }
    QtObject { id: newScreen; property string name: "DP-1" }
    QtObject { id: otherScreen; property string name: "DP-2" }
    Shell.CaptureState { id: capture; available: true; outputScreens: [oldScreen, otherScreen] }
    component Output: QtObject {
        id: output
        property string page: ""
        property bool busy: false
        property bool actionQueued: false
        property int hides: 0
        readonly property QtObject surface: Shell.CaptureSurface {
            captureState: capture
            operationBusy: output.busy
            actionBusy: output.actionQueued
            panelVisible: output.page !== ""
        }
        readonly property QtObject hideConnection: Connections {
            target: capture
            function onHideRequested() {
                output.hides++;
                if (output.busy) return;
                output.page = "";
            }
        }
    }
    Output { id: first }
    Output { id: second }
    SignalSpy { id: completed; target: capture; signalName: "completed" }
    TestCase {
        name: "CaptureOutputs"
        when: windowShown
        function worker() { return findChild(capture, "captureWorker"); }
        function finishWorker() {
            const job = worker();
            if (!job.running) return;
            job.stdout.text = JSON.stringify({ok: false, cancelled: true});
            job.stdout.streamFinished();
            job.running = false;
            job.exited(0, 0);
            wait(0);
        }
        function init() {
            if (capture.busy) capture.cancel();
            finishWorker();
            tryCompare(capture, "phase", "idle");
            first.page = "capture";
            second.page = "";
            first.busy = false;
            second.busy = false;
            first.actionQueued = false;
            second.actionQueued = false;
            first.hides = 0;
            second.hides = 0;
            capture.errorMessage = "";
            capture.standaloneMode = false;
            capture.outputScreens = [oldScreen, otherScreen];
            completed.clear();
        }
        function test_forget_undo_is_shared_single_use_and_invalidated_by_new_history() {
            const file="marshmallow-20261203-101500-undo.png";
            const row={file:file,path:"/tmp/shots/"+file,folder:"/tmp/shots",url:"file:///tmp/shots/"+file};
            capture.clearRecent();
            capture.presentResult({ok:true,value:row});
            verify(capture.forgetRecent(row.path));
            compare(capture.recentCaptures.length,0);
            const saved=capture.forgetUndo;
            verify(capture.canUndoForget);
            verify(capture.undoForget(saved));
            compare(capture.lastCapture.path,row.path);
            verify(!capture.undoForget(saved));
            verify(capture.forgetRecent(row.path));
            verify(!capture.undoForget(saved),"old press cannot restore a newer removal");
            capture.clearRecent();
            verify(!capture.canUndoForget);
            capture.presentResult({ok:true,value:row});
            verify(capture.forgetRecent(row.path));
            const stale=capture.forgetUndo;
            capture.presentResult({ok:true,value:row});
            verify(!capture.undoForget(stale));
            compare(capture.recentCaptures.length,1);
            verify(capture.forgetRecent(row.path));
            const deadline=findChild(capture,"captureForgetUndoDeadline");
            deadline.stop();
            deadline.triggered();
            verify(!capture.canUndoForget);
            capture.clearRecent();
        }
        function test_saved_toast_text_makes_sense_after_the_panel_closed() {
            verify(capture.start("full", 0, false));
            tryCompare(capture, "phase", "capturing");
            const job = worker();
            const file = "marshmallow-20261203-101500-abc123.png";
            job.stdout.text = JSON.stringify({ok: true, value: {file: file, path: "/tmp/shots/" + file,
                folder: "/tmp/shots", url: "file:///tmp/shots/" + file}});
            job.stdout.streamFinished();
            job.running = false;
            job.exited(0, 0);
            tryCompare(capture, "phase", "idle");
            compare(capture.statusText, "스크린샷을 저장했습니다 · " + file);
            verify(!capture.statusText.includes("아래"), "the toast never points at a closed panel");
        }
        function test_a_picture_saved_after_the_deadline_is_kept() {
            verify(capture.start("region", 0, false));
            tryCompare(capture, "phase", "capturing");
            const job = worker();
            // The deadline stops the helper; it still reports the file it saved.
            const deadline = findChild(capture, "captureDeadline");
            deadline.stop();
            deadline.triggered();
            compare(capture.timedOut, true);
            compare(capture.phase, "cancelling");
            const file = "marshmallow-20261203-101600-late.png";
            job.stdout.text = JSON.stringify({ok: true, value: {file: file, path: "/tmp/shots/" + file,
                folder: "/tmp/shots", url: "file:///tmp/shots/" + file}});
            job.stdout.streamFinished();
            job.running = false;
            job.exited(0, 0);
            tryCompare(capture, "phase", "idle");
            compare(capture.lastCapture.file, file, "offered under 최근 캡처");
            compare(capture.errorMessage, "");
        }
        function test_deadline_without_a_picture_still_reports_the_timeout() {
            verify(capture.start("region", 0, false));
            tryCompare(capture, "phase", "capturing");
            const job = worker();
            const deadline = findChild(capture, "captureDeadline");
            deadline.stop();
            deadline.triggered();
            job.stdout.text = "";
            job.stdout.streamFinished();
            job.running = false;
            job.exited(143, 0);
            tryCompare(capture, "phase", "idle");
            verify(capture.errorMessage.indexOf("시간이 초과") >= 0, capture.errorMessage);
        }
        function test_current_output_replacement_retires_pending_capture() {
            capture.standaloneMode = true;
            for (const delay of [0,3]) {
                capture.outputScreens = [oldScreen, otherScreen];
                verify(capture.startForOutput("current",delay,false,"DP-1"));
                capture.outputScreens = [newScreen, otherScreen];
                compare(capture.phase,"idle");
                verify(!worker().running);
                capture.outputScreens = [oldScreen, otherScreen];
                verify(!capture.canRetry("current",delay,false,"DP-1"));
            }
        }
        function test_output_replaced_during_phase_change_prevents_dispatch() {
            capture.standaloneMode = true;
            const replace = () => {
                if (capture.phase === "capturing") capture.outputScreens = [newScreen, otherScreen];
            };
            capture.phaseChanged.connect(replace);
            try {
                verify(capture.startForOutput("current",0,false,"DP-1"));
                tryCompare(capture,"phase","idle");
                verify(!worker().running);
                verify(!capture.canRetry("current",0,false,"DP-1"));
            } finally { capture.phaseChanged.disconnect(replace); }
        }
        function test_session_revocation_during_dispatch_is_not_replayed_after_unlock() {
            const revoke = () => {
                if (capture.phase === "capturing") {
                    capture.sessionAllowed = false;
                    capture.sessionAllowed = true;
                }
            };
            capture.phaseChanged.connect(revoke);
            try {
                verify(capture.start("full",0,false));
                tryCompare(capture,"phase","idle");
                verify(!worker().running);
                verify(!findChild(capture,"captureDeadline").running);
                verify(!findChild(capture,"captureLaunchCheck").running);
                compare(completed.count,1);
                compare(completed.signalArguments[0][0].error,"session-changed");
            } finally { capture.phaseChanged.disconnect(revoke); }
        }
        function test_pending_backend_loss_does_not_revive_on_return() {
            for (const delay of [0,3]) {
                verify(capture.start("full",delay,false));
                capture.available=false;
                capture.available=true;
                compare(capture.phase,"idle");
                verify(!worker().running);
                verify(!findChild(capture,"capturePreparationDeadline").running);
            }
        }
        function test_unrelated_output_change_does_not_retarget_capture() {
            capture.standaloneMode = true;
            verify(capture.startForOutput("current",3,false,"DP-1"));
            capture.outputScreens = [oldScreen];
            compare(capture.phase,"waiting");
            verify(capture.cancel());
        }
        function test_both_outputs_register_and_hide_before_capture() {
            compare(capture.surfaces.length, 2);
            verify(capture.start("full", 0, false));
            compare(first.hides, 1);
            compare(second.hides, 1);
            compare(first.page, "");
            tryCompare(capture, "phase", "capturing");
            compare(worker().command.slice(-3), ["capture", "full", "false"]);
        }
        function test_busy_other_output_refuses_without_hiding_any_page() {
            second.page = "windows";
            second.busy = true;
            verify(!capture.start("full", 0, false));
            compare(capture.phase, "idle");
            compare(first.hides, 0);
            compare(second.hides, 0);
            compare(first.page, "capture", "the requesting page stays open to show the reason");
            compare(second.page, "windows");
            verify(capture.errorMessage.length > 0);
            compare(worker().running, false);
        }
        function test_custom_delay_still_hides_both_outputs_and_can_cancel() {
            verify(capture.start("full", 60, false));
            compare(capture.phase, "waiting");
            compare(capture.remainingSeconds, 60);
            compare(first.hides, 1);
            compare(second.hides, 1);
            verify(!worker().running);
            verify(capture.cancel());
            compare(capture.phase, "idle");
            compare(completed.count, 1);
            verify(completed.signalArguments[0][0].cancelled);
            verify(!worker().running);
        }
        function test_arrangement_started_during_countdown_cancels_the_capture() {
            verify(capture.start("region", 3, false));
            compare(capture.phase, "waiting");
            second.page = "windows";
            second.busy = true;
            const countdown = findChild(capture, "captureCountdown");
            countdown.stop();
            countdown.triggered();
            compare(capture.phase, "idle");
            compare(completed.count, 1);
            compare(completed.signalArguments[0][0].error, "busy");
            compare(second.page, "windows", "the busy output keeps its page");
            compare(second.hides, 1, "only the initial request reached the outputs");
            compare(worker().running, false);
        }
        function test_arrangement_started_while_settling_fails_at_once() {
            first.actionQueued = true;
            verify(capture.start("full", 0, false));
            compare(capture.phase, "settling");
            second.busy = true;
            compare(capture.phase, "idle");
            compare(completed.signalArguments[0][0].error, "busy");
            compare(worker().running, false);
        }
        function test_queued_device_action_runs_before_the_capture() {
            first.actionQueued = true;
            verify(capture.start("full", 0, false));
            compare(capture.phase, "settling");
            wait(150);
            compare(capture.phase, "settling", "capture waits for the queued action on its output");
            compare(worker().running, false);
            first.actionQueued = false;
            tryCompare(capture, "phase", "capturing");
            verify(worker().running);
        }
    }
}
