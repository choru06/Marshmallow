// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 200
    height: 200
    Component { id: stateComponent; Shell.ImeState {} }

    TestCase {
        name: "ImeLookupRevision"
        when: windowShown
        property var ime: null
        property var worker: null
        function init() {
            ime = createTemporaryObject(stateComponent, root);
            verify(ime !== null);
            worker = findChild(ime, "imeWorker");
            verify(worker !== null);
            ime.setEnabled(true);
            ime.accept({ready: true});
        }
        function publish(revision, text, previous, following, cursor, rect) {
            ime.accept({state: {
                revision: revision, labelRevision: 0, label: "", aux: "", preedit: "",
                auxVisible: false, preeditVisible: false, lookup: true,
                rows: [{index: 0, label: "1", text: text}],
                previous: previous, following: following, cursor: cursor,
                rect: rect
            }});
        }
        function test_disable_during_launch_publication_never_starts_worker() {
            ime.setEnabled(false);
            worker.running = false;
            worker.exited(0,0);
            const revoke = () => { if (ime.requested) ime.setEnabled(false); };
            ime.requestedChanged.connect(revoke);
            try {
                verify(!ime.setEnabled(true));
                verify(!worker.running);
                verify(!ime.requested && !ime.ready);
            } finally { ime.requestedChanged.disconnect(revoke); }
            verify(ime.setEnabled(true));
            verify(worker.running);
        }
        function test_late_started_child_is_stopped_and_escalated() {
            ime.setEnabled(false);
            const before=worker.sentSignals.length;
            worker.started();
            compare(worker.sentSignals.length,before+1);
            compare(worker.sentSignals[before],15);
            const deadline=findChild(ime,"imeStopDeadline");
            verify(deadline.running);
            deadline.triggered();
            compare(worker.sentSignals[before+1],9);
            verify(!ime.setEnabled(true));
            worker.running=false;
            worker.exited(0,0);
            verify(!deadline.running);
            verify(ime.setEnabled(true));
        }
        function test_disabled_state_publication_cannot_restore_status() {
            const retire=()=>{ if (ime.state) ime.setEnabled(false); };
            ime.stateChanged.connect(retire);
            try {
                ime.accept({state:{revision:1,labelRevision:1,label:"한",aux:"",preedit:"",
                    auxVisible:false,preeditVisible:false,lookup:true,rows:[{index:0,label:"1",text:"한"}],
                    previous:false,following:false,cursor:0,rect:[0,0,0,0]}});
                verify(!ime.showStatus);
                compare(ime.lastLabelRevision,0);
                compare(ime.state,null);
            } finally { ime.stateChanged.disconnect(retire); }
        }
        function test_replaced_candidates_and_pages_reject_old_press() {
            publish(4, "한", true, true, 0, [0, 0, 10, 20]);
            const pressedRevision = ime.state.revision;
            publish(5, "글", true, true, 0, [0, 0, 10, 20]);
            for (const action of ["select", "prev", "next"])
                verify(!ime.send(action, action === "select" ? 0 : -1, pressedRevision, ime.lookupSession));
            compare(worker.writes.length, 0);
            verify(ime.send("select", 0, 5, ime.lookupSession));
            compare(JSON.parse(worker.writes[0]), {action: "select", index: 0, revision: 5});
        }
        function test_position_and_cursor_update_does_not_invalidate_current_press() {
            publish(8, "한", true, true, 0, [0, 0, 10, 20]);
            publish(8, "한", true, true, -1, [30, 40, 10, 20]);
            verify(ime.send("next", -1, 8, ime.lookupSession));
            compare(JSON.parse(worker.writes[0]).revision, 8);
        }
        function test_same_revision_keeps_rows_but_rejects_mutated_table() {
            publish(8, "한", true, true, 0, [0,0,10,20]);
            const saved = ime.state.rows;
            publish(8, "한", true, true, -1, [30,40,10,20]);
            verify(ime.state.rows === saved);
            compare(ime.state.cursor,-1);
            publish(8, "글", true, true, 0, [0,0,10,20]);
            compare(ime.state.rows[0].text,"한");
            compare(ime.state.cursor,-1);
            verify(!ime.send("next",-1,8));
            verify(ime.send("next",-1,8,ime.lookupSession));
            verify(!ime.lookupActionable);
            publish(8,"한",true,true,0,[0,0,10,20]);
            verify(!ime.send("select",0,8,ime.lookupSession));
            publish(9,"글",true,true,0,[0,0,10,20]);
            verify(ime.lookupActionable);
            verify(ime.send("select",0,9,ime.lookupSession));
            compare(worker.writes.length,2);
        }
        function test_invalid_duplicate_indices_and_negative_rectangle_do_not_replace_state() {
            publish(4,"한",true,true,0,[0,0,10,20]);
            const current=ime.state;
            const duplicate=Object.assign({},current,{revision:5,rows:[current.rows[0],current.rows[0]]});
            ime.accept({state:duplicate});
            compare(ime.state,current);
            ime.accept({state:Object.assign({},current,{revision:5,rect:[0,0,10,-1]})});
            compare(ime.state,current);
            // The bridge may publish a table before it is shown.
            ime.accept({state:Object.assign({},current,{revision:5,lookup:false})});
            verify(!ime.hasLookup);
            ime.accept({state:Object.assign({},current,{revision:5,lookup:true})});
            verify(ime.hasLookup && ime.lookupActionable);
        }
        function test_reconnected_revision_is_not_the_old_session() {
            publish(4,"한",true,true,0,[0,0,10,20]);
            const previous = ime.lookupSession;
            ime.setEnabled(false);
            worker.running = false;
            worker.exited(0,0);
            ime.setEnabled(true);
            ime.accept({ready:true});
            publish(4,"글",true,true,0,[0,0,10,20]);
            verify(previous !== ime.lookupSession);
            verify(!ime.send("select",0,4,previous));
            verify(ime.send("select",0,4,ime.lookupSession));
        }
        function test_missing_revision_unavailable_action_and_disabled_panel() {
            publish(10, "한", false, true, 0, [0, 0, 10, 20]);
            verify(!ime.send("select", 0));
            verify(!ime.send("select", 1, 10, ime.lookupSession));
            verify(!ime.send("prev", -1, 10, ime.lookupSession));
            compare(worker.writes.length, 0);
            ime.setEnabled(false);
            verify(!ime.send("next", -1, 10, ime.lookupSession));
            compare(worker.writes.length, 0);
        }
    }
}
