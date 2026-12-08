// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell/ListSync.js" as ListSync

TestCase {
    name: "KeyedListSync"
    ListModel { id: rows }
    SignalSpy { id: moves; target: rows; signalName: "rowsMoved" }
    SignalSpy { id: inserts; target: rows; signalName: "rowsInserted" }
    SignalSpy { id: removals; target: rows; signalName: "rowsRemoved" }

    function init() {
        failOnWarning(/.*/);
        rows.clear();
        moves.clear();
        inserts.clear();
        removals.clear();
    }

    function keys() {
        const result = [];
        for (let i = 0; i < rows.count; ++i) result.push(rows.get(i).entryKey);
        return result;
    }

    function test_rotation_in_both_directions() {
        const original = Array.from({length: 40}, (_, i) => String(i));
        ListSync.syncKeyed(rows, "entryKey", original);
        inserts.clear();
        const rotated = original.slice(1).concat(original[0]);
        ListSync.syncKeyed(rows, "entryKey", rotated);
        compare(keys(), rotated);
        compare(moves.count, 1);
        ListSync.syncKeyed(rows, "entryKey", original);
        compare(keys(), original);
        compare(moves.count, 2);
        ListSync.syncKeyed(rows, "entryKey", original);
        compare(moves.count, 2);
        compare(inserts.count, 0);
        compare(removals.count, 0);
    }

    function test_contiguous_removal_notifications() {
        const original = Array.from({length: 40}, (_, i) => String(i));
        ListSync.syncKeyed(rows, "entryKey", original);
        ListSync.syncKeyed(rows, "entryKey", ["10", "11", "30"]);
        compare(keys(), ["10", "11", "30"]);
        compare(removals.count, 3);
        removals.clear();
        ListSync.syncKeyed(rows, "entryKey", []);
        compare(rows.count, 0);
        compare(removals.count, 1);
    }

    function test_contiguous_insertion_notifications() {
        const original = Array.from({length: 40}, (_, i) => String(i));
        ListSync.syncKeyed(rows, "entryKey", original);
        compare(keys(), original);
        compare(inserts.count, 1);
        ListSync.syncKeyed(rows, "entryKey", ["10", "11", "30"]);
        compare(keys(), ["10", "11", "30"]);
        inserts.clear();
        removals.clear();
        moves.clear();
        ListSync.syncKeyed(rows, "entryKey", original);
        compare(keys(), original);
        compare(inserts.count, 3);
        compare(removals.count, 0);
        compare(moves.count, 0);
        ListSync.syncKeyed(rows, "entryKey", original);
        compare(inserts.count, 3);
    }

    function test_mixed_changes_and_roles() {
        ListSync.syncKeyed(rows, "entryKey", ["a", "b", "c", "d"],
            {a: {label: "A"}, b: {label: "B"}, c: {label: "C"}, d: {label: "D"}});
        inserts.clear();
        ListSync.syncKeyed(rows, "entryKey", ["d", "한글", "b", "a", "b"],
            {a: {label: "A"}, b: {label: "Updated"}, d: {label: "D"}, "한글": {label: "New"}});
        compare(keys(), ["d", "한글", "b", "a"]);
        compare(rows.get(2).label, "Updated");
        compare(rows.get(1).label, "New");
        compare(moves.count, 2);
        compare(inserts.count, 1);
        compare(removals.count, 1);
    }
}
