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
        function test_replaced_candidates_and_pages_reject_old_press() {
            publish(4, "한", true, true, 0, [0, 0, 10, 20]);
            const pressedRevision = ime.state.revision;
            publish(5, "글", true, true, 0, [0, 0, 10, 20]);
            for (const action of ["select", "prev", "next"])
                verify(!ime.send(action, action === "select" ? 0 : -1, pressedRevision));
            compare(worker.writes.length, 0);
            verify(ime.send("select", 0, 5));
            compare(JSON.parse(worker.writes[0]), {action: "select", index: 0, revision: 5});
        }
        function test_position_and_cursor_update_does_not_invalidate_current_press() {
            publish(8, "한", true, true, 0, [0, 0, 10, 20]);
            publish(8, "한", true, true, -1, [30, 40, 10, 20]);
            verify(ime.send("next", -1, 8));
            compare(JSON.parse(worker.writes[0]).revision, 8);
        }
        function test_missing_revision_unavailable_action_and_disabled_panel() {
            publish(10, "한", false, true, 0, [0, 0, 10, 20]);
            verify(!ime.send("select", 0));
            verify(!ime.send("select", 1, 10));
            verify(!ime.send("prev", -1, 10));
            compare(worker.writes.length, 0);
            ime.setEnabled(false);
            verify(!ime.send("next", -1, 10));
            compare(worker.writes.length, 0);
        }
    }
}
