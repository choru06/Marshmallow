// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell/standalone" as Standalone

Item {
    id: root
    width: 320
    height: 480
    QtObject {
        id: fixture
        property var snapshot: null
        property bool actionBusy: false
        property var requests: []
        property var owner: null
        signal actionFinished(var owner,string verb,bool ok,string message)
        function moveToWorkspace(id,ref,requestOwner,expected) {
            if (actionBusy) return false;
            requests=requests.concat([{id:id,ref:ref,expected:expected}]);
            owner=requestOwner;
            actionBusy=true;
            return true;
        }
        function ack(ok) {
            actionBusy=false;
            actionFinished(owner,"move-workspace-ref",ok,ok ? "" : "실패");
        }
    }
    Standalone.WorkspacePresetState { id: preset; backend: fixture }
    function snapshot(first,second) {
        return {backend:"niri",sessionEpoch:1,capabilities:["workspace-list","window-move-workspace-ref"],
            workspaces:[{id:"niri:1",output:"DP-1"},{id:"niri:2",output:"DP-2"}],
            windows:[{id:"niri:11",appId:"blender",workspaceRef:first},{id:"niri:12",appId:"krita",workspaceRef:second}]};
    }
    TestCase {
        name: "WorkspacePreset"
        when: windowShown
        function init() {
            fixture.snapshot=null;
            fixture.actionBusy=false;
            fixture.requests=[];
            fixture.owner=null;
            verify(preset.selectSlot(0));
            preset.observationDeadline.interval=5000;
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            verify(preset.save());
            fixture.snapshot=root.snapshot("niri:2","niri:1");
        }
        function cleanup() { preset.stop(); fixture.snapshot=null; }
        function test_slots_restore_independently_and_block_switching_during_restore() {
            compare(preset.savedCount,2);
            compare(preset.summary.changed,2);
            verify(preset.selectSlot(1));
            compare(preset.savedCount,0);
            verify(!preset.canRestore);
            verify(preset.save());
            compare(preset.summary.changed,0);
            verify(preset.selectSlot(0));
            compare(preset.summary.changed,2);
            verify(preset.restore());
            verify(!preset.selectSlot(1));
            verify(!preset.forget());
            compare(preset.selectedSlot,0);
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            tryVerify(()=>fixture.requests.length===2);
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            tryCompare(preset,"busy",false);
            verify(preset.selectSlot(1));
            compare(preset.summary.changed,2);
            verify(preset.restore());
            compare(fixture.requests[2].ref,"niri:2");
            preset.stop();
            fixture.ack(true);
            verify(preset.forget());
            compare(preset.savedCount,0);
            verify(preset.selectSlot(0));
            compare(preset.savedCount,2);
        }
        function test_names_follow_live_checkpoint_and_reject_stale_edits() {
            const old=preset.preset;
            verify(preset.rename(0,old,"  3D 작업  "));
            compare(preset.presetName,"3D 작업");
            compare(preset.slotChoices[0].label,"배치 1 · 3D 작업 · 창 2개");
            verify(!preset.rename(0,old,"stale"));
            verify(preset.save());
            compare(preset.presetName,"3D 작업");
            const named=preset.preset;
            verify(preset.selectSlot(1));
            verify(!preset.rename(0,named,"wrong slot"));
            verify(preset.save());
            compare(preset.presetName,"");
            verify(preset.selectSlot(0));
            compare(preset.presetName,"3D 작업");
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            verify(preset.restore());
            verify(!preset.rename(0,named,"busy"));
            preset.stop();
            fixture.ack(true);
            verify(preset.rename(0,preset.preset,""));
            compare(preset.presetName,"");
            verify(preset.rename(0,preset.preset,"개발"));
            fixture.snapshot=null;
            compare(preset.presetName,"");
            verify(!preset.canRename);
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            verify(preset.save());
            compare(preset.presetName,"");
        }
        function test_unselected_slot_is_invalidated_without_discarding_valid_slot() {
            verify(preset.selectSlot(1));
            let one=root.snapshot("niri:2","niri:1");
            one.windows=one.windows.slice(0,1);
            // Slot 0 becomes invalid as soon as the second window disappears.
            fixture.snapshot=one;
            verify(preset.save());
            compare(preset.savedCount,1);
            fixture.snapshot=root.snapshot("niri:2","niri:1");
            verify(preset.selectSlot(0));
            compare(preset.savedCount,0);
            verify(!preset.canRestore);
            verify(preset.selectSlot(1));
            compare(preset.savedCount,1);
            fixture.snapshot=null;
            compare(preset.savedCount,0);
            verify(!preset.canRestore);
        }
        function test_waits_for_observed_workspace_and_checks_final_state() {
            verify(preset.restore());
            compare(fixture.requests.length,1);
            fixture.ack(true);
            wait(20);
            compare(fixture.requests.length,1);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            tryVerify(()=>fixture.requests.length===2);
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            verify(preset.busy);
            fixture.ack(true);
            tryCompare(preset,"busy",false);
            verify(preset.message.includes("확인"));
            compare(preset.confirmed,2);
        }
        function test_previous_move_ack_cannot_finish_new_move_or_restore() {
            verify(preset.restore());
            const firstOwner=fixture.owner;
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            tryVerify(()=>fixture.requests.length===2);
            const secondOwner=fixture.owner;
            verify(firstOwner!==secondOwner);
            fixture.actionFinished(firstOwner,"move-workspace-ref",false,"stale");
            verify(preset.busy && !preset.acknowledged);
            preset.stop();
            fixture.ack(true);
            verify(preset.restore());
            fixture.actionFinished(secondOwner,"move-workspace-ref",false,"stale");
            verify(preset.busy && !preset.acknowledged);
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            tryCompare(preset,"busy",false);
            verify(preset.message.includes("확인"));
        }
        function test_initial_restore_publication_cannot_reenter_or_dispatch_after_stop() {
            let nested=null;
            const cancel=()=>{
                if (preset.remaining.length===2 && !preset.busy) {
                    nested=preset.restore();
                    preset.stop();
                }
            };
            preset.remainingChanged.connect(cancel);
            try {
                verify(preset.restore());
                compare(nested,false);
                verify(!preset.busy);
                compare(preset.remaining.length,0);
                compare(fixture.requests.length,0);
            } finally { preset.remainingChanged.disconnect(cancel); }
            verify(preset.restore());
            compare(fixture.requests.length,1);
        }
        function test_stop_during_pending_entry_publication_never_dispatches() {
            const stopOnPending=()=>{ if (preset.pendingEntry) preset.stop(); };
            preset.pendingEntryChanged.connect(stopOnPending);
            try {
                verify(preset.restore());
                verify(!preset.busy);
                compare(preset.pendingEntry,null);
                compare(preset.pendingOwner,null);
                compare(fixture.requests.length,0);
            } finally { preset.pendingEntryChanged.disconnect(stopOnPending); }
            verify(preset.restore());
            compare(fixture.requests.length,1);
        }
        function test_transient_source_change_during_dequeue_never_dispatches() {
            let initial=root.snapshot("niri:2","niri:1");
            initial.workspaces.push({id:"niri:3",output:"DP-3"});
            fixture.snapshot=initial;
            const change=()=>{
                if (preset.busy && preset.remaining.length===1) {
                    let other=root.snapshot("niri:3","niri:1");
                    other.workspaces=initial.workspaces;
                    fixture.snapshot=other;
                    fixture.snapshot=initial;
                }
            };
            preset.remainingChanged.connect(change);
            try {
                verify(preset.restore());
                verify(!preset.busy);
                compare(fixture.requests.length,0);
                compare(preset.pendingOwner,null);
            } finally { preset.remainingChanged.disconnect(change); }
            verify(preset.restore());
            compare(fixture.requests.length,1);
        }
        function test_cancel_and_late_ack_do_not_send_next_window() {
            verify(preset.restore());
            preset.stop();
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            wait(20);
            compare(fixture.requests.length,1);
            verify(!preset.busy);
        }
        function test_disconnect_discards_checkpoint_and_never_replays() {
            verify(preset.restore());
            fixture.snapshot=null;
            verify(!preset.busy);
            compare(preset.savedCount,0);
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            wait(20);
            compare(fixture.requests.length,1);
            verify(!preset.canRestore);
        }

        function test_external_move_of_queued_window_does_not_get_overwritten() {
            let before=root.snapshot("niri:2","niri:1");
            before.workspaces.push({id:"niri:3",output:"DP-2"});
            fixture.snapshot=before;
            verify(preset.restore());
            compare(fixture.requests.length,1);
            fixture.ack(true);
            let changed=root.snapshot("niri:1","niri:3");
            changed.workspaces.push({id:"niri:3",output:"DP-2"});
            fixture.snapshot=changed;
            tryCompare(preset,"busy",false);
            compare(fixture.requests.length,1);
            compare(preset.confirmed,1);
            verify(preset.message.includes("중단"));
            compare(preset.savedCount,2);
        }
        function test_external_move_to_saved_destination_needs_no_second_dispatch() {
            verify(preset.restore());
            compare(fixture.requests.length,1);
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:2");
            tryCompare(preset,"busy",false);
            compare(fixture.requests.length,1);
            compare(preset.confirmed,2);
            verify(preset.message.includes("확인"));
        }

        function test_observed_conflict_cannot_be_revived_before_dispatch() {
            verify(preset.restore());
            let changed=root.snapshot("niri:2","niri:3");
            changed.workspaces.push({id:"niri:3",output:"DP-3"});
            fixture.snapshot=changed;
            verify(!preset.busy);
            compare(preset.savedCount,2);
            // Even returning to the reviewed source cannot revive the request.
            fixture.snapshot=root.snapshot("niri:2","niri:1");
            fixture.ack(true);
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            wait(20);
            compare(fixture.requests.length,1);
        }
        function test_changed_source_output_stops_restore_without_forgetting_checkpoint() {
            let initial=root.snapshot("niri:2","niri:3");
            initial.workspaces.push({id:"niri:3",output:"DP-3"});
            fixture.snapshot=initial;
            verify(preset.restore());
            let changed=root.snapshot("niri:2","niri:3");
            changed.workspaces.push({id:"niri:3",output:"DP-4"});
            fixture.snapshot=changed;
            verify(!preset.busy);
            compare(preset.savedCount,2);
            fixture.ack(true);
            wait(20);
            compare(fixture.requests.length,1);
        }
        function test_queued_arrival_then_user_return_retires_restore() {
            verify(preset.restore());
            compare(fixture.requests[0].expected.fromOutput,"DP-2");
            compare(fixture.requests[0].expected.output,"DP-1");
            // The second window reached its target while the first is pending.
            fixture.snapshot=root.snapshot("niri:2","niri:2");
            verify(preset.busy);
            fixture.snapshot=root.snapshot("niri:2","niri:1");
            verify(!preset.busy);
            fixture.ack(true);
            wait(20);
            compare(fixture.requests.length,1);
        }
        function test_pending_arrival_then_user_return_before_ack_stops() {
            verify(preset.restore());
            fixture.snapshot=root.snapshot("niri:1","niri:1");
            verify(preset.busy);
            fixture.snapshot=root.snapshot("niri:2","niri:1");
            verify(!preset.busy);
            fixture.ack(true);
            wait(20);
            compare(fixture.requests.length,1);
        }
        function test_arrival_publication_cancel_does_not_advance() {
            verify(preset.restore());
            fixture.ack(true);
            let nested=null, stopped=false;
            const cancel=()=>{
                if (!preset.pendingEntry && !stopped) {
                    stopped=true;
                    preset.stop();
                    fixture.snapshot=root.snapshot("niri:2","niri:1");
                    nested=preset.restore();
                }
            };
            preset.pendingEntryChanged.connect(cancel);
            try {
                fixture.snapshot=root.snapshot("niri:1","niri:1");
                verify(stopped);
                compare(nested,false);
                verify(!preset.busy);
                verify(preset.message.includes("중단"));
                wait(20);
                compare(fixture.requests.length,1);
            } finally { preset.pendingEntryChanged.disconnect(cancel); }
            verify(preset.restore());
            compare(fixture.requests.length,2);
        }
        function test_acknowledgement_observer_cancels_or_observes_before_deadline() {
            verify(preset.restore());
            const cancel=()=>{ if (preset.acknowledged) preset.stop(); };
            preset.acknowledgedChanged.connect(cancel);
            try {
                fixture.ack(true);
                verify(!preset.busy);
                verify(!preset.observationDeadline.running);
                verify(preset.message.includes("중단"));
            } finally { preset.acknowledgedChanged.disconnect(cancel); }
            verify(preset.restore());
            const arrive=()=>{
                if (preset.acknowledged) fixture.snapshot=root.snapshot("niri:1","niri:1");
            };
            preset.acknowledgedChanged.connect(arrive);
            try {
                fixture.ack(true);
                compare(preset.pendingOwner,null);
                compare(preset.confirmed,1);
                verify(!preset.observationDeadline.running);
                tryVerify(()=>fixture.requests.length===3);
            } finally { preset.acknowledgedChanged.disconnect(arrive); }
        }
        function test_ack_without_observation_times_out() {
            preset.observationDeadline.interval=30;
            verify(preset.restore());
            fixture.ack(true);
            tryCompare(preset,"busy",false);
            verify(preset.message.includes("확인하지 못"));
            compare(fixture.requests.length,1);
        }
    }
}
