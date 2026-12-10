// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 600
    height: 700

    EverydayTheme { id: sampleTheme }
    Component {
        id: editorComponent
        Shell.SnapZoneEditor { anchors.fill: parent; theme: sampleTheme; active: true }
    }

    TestCase {
        name: "SnapZonePresets"
        when: windowShown
        property var editor
        property var worker
        readonly property string activeRevision: "a".repeat(64)
        readonly property string creativeRevision: "b".repeat(64)
        readonly property string developmentRevision: "c".repeat(64)
        readonly property var activeRows: [{name: "left", bounds: [0, 0, 5000, 10000]}]
        readonly property var developmentRows: [{name: "editor", bounds: [0, 0, 6000, 10000]}]

        function slotStatus(creative) {
            return [
                {id: "creative", revision: creative, count: creative === "missing" ? 0 : 1},
                {id: "development", revision: developmentRevision, count: 1},
                {id: "everyday", revision: "missing", count: 0}
            ];
        }

        function reply(data) {
            verify(worker.running);
            worker.stdout.text = JSON.stringify(data);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryCompare(editor, "editable", true);
            // The synchronous process stand-in skips the queued response turn.
            // Drain pending Qt animation stops before dispatching another key.
            wait(0);
        }

        function activate(name) {
            const control = findChild(editor, name);
            verify(control !== null && control.enabled);
            control.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
        }

        function init() {
            editor = createTemporaryObject(editorComponent, root);
            verify(editor !== null);
            worker = findChild(editor, "bridgeWorker");
            verify(worker !== null);
            compare(worker.command.slice(-1), ["read"]);
            reply({ok: true, rows: activeRows, revision: activeRevision, slots: slotStatus("missing")});
        }

        function test_loading_another_slot_preserves_the_revision_used_for_overwrite() {
            const choice = findChild(editor, "zoneProfileSlot");
            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            compare(choice.currentIndex, 1);
            activate("zoneSlotLoad");
            compare(worker.command.slice(-2), ["slot-read", "development"]);
            // A different editor created the creative slot since this page last listed it.
            reply({ok: true, rows: developmentRows, revision: developmentRevision, slots: slotStatus(creativeRevision)});
            compare(choice.currentIndex, 1);
            compare(editor.rows, developmentRows);
            compare(editor.revision, activeRevision);

            choice.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Up);
            compare(choice.currentIndex, 0);
            activate("zoneSlotSave");
            compare(worker.command.slice(-2), ["slot-save", "creative"]);
            compare(JSON.parse(worker.environment.MARSHMALLOW_ZONE_DRAFT).revision, "missing");
            reply({ok: false, error: "conflict"});
            verify(editor.message.includes("상태 새로고침"));
            compare(editor.rows, developmentRows);

            editor.refreshSlots();
            compare(worker.command.slice(-1), ["slots"]);
            reply({ok: true, slots: slotStatus(creativeRevision)});
            compare(choice.currentIndex, 0);
            activate("zoneSlotSave");
            compare(JSON.parse(worker.environment.MARSHMALLOW_ZONE_DRAFT).revision, creativeRevision);
            reply({ok: true, rows: developmentRows, revision: developmentRevision});
            compare(editor.slot.revision, developmentRevision);
            compare(editor.revision, activeRevision);
            verify(editor.dirty);
        }

        function test_unapplied_fields_are_dirty_and_reload_refreshes_slot_revisions() {
            editor.select(0);
            const coordinate = findChild(editor,"zoneCoordinate2");
            const reload = findChild(editor,"zoneReload");
            compare(editor.dirty,false);
            coordinate.text = "50.00";
            compare(editor.dirty,false);
            coordinate.text = "70.25";
            compare(editor.dirty,true);
            verify(reload.text.includes("초안 버리고"));
            compare(editor.rows,activeRows);
            coordinate.text = "";
            compare(editor.dirty,true);
            activate("zoneReload");
            reply({ok:true,rows:activeRows,revision:activeRevision,slots:slotStatus(creativeRevision)});
            compare(editor.dirty,false);
            compare(editor.slot.revision,creativeRevision);
        }
        function test_slot_response_cannot_retarget_after_selection_changes() {
            editor.profileSlot=1;
            activate("zoneSlotLoad");
            compare(worker.command.slice(-2),["slot-read","development"]);
            editor.profileSlot=0;
            reply({ok:true,rows:developmentRows,revision:creativeRevision});
            compare(editor.rows,activeRows);
            compare(editor.slots[0].revision,"missing");
            compare(editor.slots[1].revision,creativeRevision);
            editor.profileSlot=1;
            activate("zoneSlotSave");
            editor.profileSlot=0;
            reply({ok:true,rows:activeRows,revision:activeRevision});
            compare(editor.slots[0].revision,"missing");
            compare(editor.slots[1].revision,activeRevision);
            compare(editor.rows,activeRows);
        }
        function test_invalid_revision_does_not_replace_the_draft() {
            editor.profileSlot=1;
            activate("zoneSlotLoad");
            reply({ok:true,rows:developmentRows,revision:"bad"});
            compare(editor.rows,activeRows);
            compare(editor.slots[1].revision,developmentRevision);
        }
        function test_saving_slot_copies_pending_edits_and_active_save_is_explicit() {
            editor.select(0);
            findChild(editor, "zoneCoordinate2").text = "70.25";
            activate("zoneSlotSave");
            const saved = JSON.parse(worker.environment.MARSHMALLOW_ZONE_DRAFT);
            compare(saved.rows, [{name: "left", bounds: [0, 0, 7025, 10000]}]);
            reply({ok: true, rows: saved.rows, revision: creativeRevision});
            compare(editor.slot.revision, creativeRevision);
            compare(JSON.parse(editor.savedRows), activeRows);
            compare(editor.revision, activeRevision);
            verify(editor.dirty);

            activate("zoneSave");
            compare(worker.command.slice(-1), ["save"]);
            const activated = JSON.parse(worker.environment.MARSHMALLOW_ZONE_DRAFT);
            compare(activated, {rows: saved.rows, revision: activeRevision});
            reply({ok: true, rows: saved.rows, revision: creativeRevision});
            compare(editor.revision, creativeRevision);
            compare(editor.slot.revision, creativeRevision);
            verify(!editor.dirty);
        }
    }
}
