// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 520; height: 240
    EverydayTheme { id: theme }
    Shell.AdjustRow {
        id: row
        x: 20; y: 20; width: 460; height: implicitHeight
        theme: theme
        title: "Test"
        keyName: "first"
        minimum: 0.5; maximum: 2; increment: 0.05
        value: 1
        onSettled: amount => value = amount
    }
    SignalSpy { id: writes; target: row; signalName: "settled" }
    TestCase {
        name: "AdjustContactTransactions"
        when: windowShown
        function init() {
            row.keyName = "first"; row.width = 460
            row.minimum = 0.5; row.maximum = 2; row.increment = 0.05
            row.value = 1
            root.forceActiveFocus()
            wait(20)
            writes.clear()
        }
        function slider() { return findChild(row, row.keyName + "Slider"); }
        function begin() {
            const s = slider()
            verify(s !== null)
            mousePress(s, s.width * 0.7, s.height / 2)
            mouseMove(s, s.width * 0.8, s.height / 2, 10)
            verify(s.pressed)
            return s
        }
        function finish(s) {
            mouseRelease(s, s.width * 0.8, s.height / 2)
            tryCompare(s, "releasePending", false)
            tryCompare(s, "pointerInvalidated", false)
        }
        function test_retarget_during_contact_never_writes_new_setting() {
            const s = begin()
            row.keyName = "second"
            verify(s.pointerInvalidated)
            finish(s)
            compare(writes.count, 0)
            fuzzyCompare(s.value, row.value, 0.0001)
            mouseClick(s, s.width * 0.8, s.height / 2)
            tryCompare(writes, "count", 1)
        }
        function test_range_change_then_restore_does_not_rearm() {
            const s = begin()
            row.maximum = 3
            row.maximum = 2
            verify(s.pointerInvalidated)
            finish(s)
            compare(writes.count, 0)
            fuzzyCompare(s.value, 1, 0.0001)
        }
        function test_keyboard_and_pointer_ownership() {
            const s = begin()
            const preview = s.value
            // Native Slider.keyReleaseEvent clears pressed for any key.
            for (const key of [Qt.Key_Right,Qt.Key_Left,Qt.Key_PageUp,Qt.Key_A]) {
                for (const modifiers of [Qt.NoModifier,Qt.ShiftModifier,Qt.ControlModifier]) {
                    keyClick(key,modifiers);
                    verify(s.pressed && s.pointerArmed,"a key release cannot terminate the pointer");
                    fuzzyCompare(s.value,preview,0.0001);
                    compare(writes.count,0);
                }
            }
            fuzzyCompare(s.value, preview, 0.0001)
            compare(writes.count, 0)
            s.cancelPointer()
            finish(s)
            compare(writes.count, 0)
            s.forceActiveFocus(Qt.TabFocusReason)
            keyClick(Qt.Key_Right)
            tryCompare(writes, "count", 1)
            fuzzyCompare(row.value, 1.05, 0.0001)
            keyClick(Qt.Key_Right,Qt.ControlModifier);
            compare(writes.count,1);
            fuzzyCompare(row.value,1.05,0.0001);
        }
        function test_key_publication_cannot_write_a_retargeted_setting() {
            const s = slider()
            s.forceActiveFocus(Qt.TabFocusReason)
            let changed = false
            const replace = () => {
                if (changed) return
                changed = true
                row.keyName = "second"
                row.keyName = "first"
            }
            s.valueChanged.connect(replace)
            try { keyClick(Qt.Key_Right) }
            finally { s.valueChanged.disconnect(replace) }
            verify(changed)
            compare(writes.count, 0)
            fuzzyCompare(s.value, 1, 0.0001)
            keyClick(Qt.Key_Right)
            compare(writes.count, 1)
        }
        function test_terminal_publication_cannot_write_a_retargeted_setting() {
            const s = begin()
            let changed = false
            const replace = () => {
                if (changed || s.releasePending) return
                changed = true
                row.keyName = "second"
                row.keyName = "first"
            }
            s.releasePendingChanged.connect(replace)
            try { finish(s) }
            finally { s.releasePendingChanged.disconnect(replace) }
            verify(changed)
            compare(writes.count, 0)
            fuzzyCompare(s.value, 1, 0.0001)
            mouseClick(s, s.width * 0.8, s.height / 2)
            tryCompare(writes, "count", 1)
        }
        function test_endpoints_do_not_round_away_maximum() {
            row.maximum = 1.03
            const s = slider()
            s.forceActiveFocus(Qt.TabFocusReason)
            keyClick(Qt.Key_End)
            tryCompare(writes, "count", 1)
            fuzzyCompare(row.value, 1.03, 0.0001)
            keyClick(Qt.Key_Home)
            tryCompare(writes, "count", 2)
            fuzzyCompare(row.value, 0.5, 0.0001)
        }
    }
}
