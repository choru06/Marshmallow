// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 680
    height: 600
    EverydayTheme { id: sampleTheme }
    Shell.RecordingState { id: recording; allowed: true }
    Shell.RecordingResults { id: first; theme: sampleTheme; recording: recording; width: 320 }
    Shell.RecordingResults { id: second; theme: sampleTheme; recording: recording; x: 340; width: 320 }
    TestCase {
        name: "RecordingResults"
        when: windowShown
        function row(i) {
            return {path:"/tmp/Recordings/marshmallow-20261207-123456-"+String(i).padStart(32,"0")+".webm",
                savedAt:Date.now()+i*1000};
        }
        function init() {
            failOnWarning(/.*/);
            first.width=320;
            sampleTheme.typeScale={caption:13,control:15,body:16};
            first.selectedPath="";
            second.selectedPath="";
            recording.recentRecordings=[row(2),row(1)];
            recording.resultInfo=null;
        }
        function cleanup() {
            const worker=findChild(findChild(recording,"recordingResultWorker"),"bridgeWorker");
            if (worker.running) {
                worker.stdout.text=JSON.stringify({ok:false});
                worker.stdout.streamFinished();
                worker.running=false;
                worker.exited(1,0);
                tryCompare(recording,"resultBusy",false);
            }
        }
        function test_held_action_never_follows_a_new_latest_or_replaced_row() {
            const button=findChild(first,"recordingResult_play");
            verify(!!button,"Object exists");
            for (const samePath of [false,true]) {
                tryVerify(()=>button.visible && button.enabled && button.width>=48 && button.height>=48);
                mousePress(button,button.width/2,button.height/2);
                tryCompare(button,"pressed",true);
                const current=first.rows[0];
                recording.recentRecordings=[samePath ? {path:current.path,savedAt:Date.now()} : row(3)];
                mouseRelease(button,button.width/2,button.height/2);
                tryCompare(recording,"resultBusy",false);
                compare(recording.resultTarget,null);
            }
        }
        function test_narrow_large_text_actions_stack_with_touch_targets() {
            first.width=240;
            sampleTheme.typeScale={caption:16,control:20,body:21};
            const play=findChild(first,"recordingResult_play");
            const inspect=findChild(first,"recordingResult_inspect");
            verify(!!play,"Object exists");
            verify(!!inspect,"Object exists");
            tryVerify(()=>play.width>=48 && play.height>=48 && inspect.width>=48 && inspect.height>=48
                && play.mapToItem(first,0,0).y < inspect.mapToItem(first,0,0).y
                && play.mapToItem(first,0,0).x + play.width <= first.width);
        }
        function test_selection_remains_per_output_and_eviction_never_retargets() {
            const old=first.rows[1];
            first.choose(old.path);
            compare(first.selected.path,old.path);
            compare(second.selected.path,first.rows[0].path);
            recording.recentRecordings=[row(3)].concat(recording.recentRecordings);
            compare(first.selected.path,old.path);
            compare(second.selected.path,first.rows[0].path);
            recording.recentRecordings=[row(4),row(3)];
            compare(first.selected,null);
            verify(!first.usable);
            first.action("play",old);
            verify(!recording.resultBusy);
        }
        function test_keyboard_play_uses_selected_record_and_shared_worker() {
            const old=first.rows[1];
            first.choose(old.path);
            const button=findChild(first,"recordingResult_play");
            tryVerify(()=>button.visible && button.enabled && button.width>=48 && button.height>=48);
            button.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(recording.resultBusy);
            const worker=findChild(findChild(recording,"recordingResultWorker"),"bridgeWorker");
            compare(worker.command.slice(-2),["play",old.path]);
            verify(!second.usable);
        }
    }
}
