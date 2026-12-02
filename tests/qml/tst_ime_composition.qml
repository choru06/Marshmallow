// SPDX-License-Identifier: MIT
// A Korean syllable still being composed (pre-edit) must not be lost when the
// memo sheet closes or a task is added with a tap. The Qt Virtual Keyboard
// input context delivers real QInputMethodEvent pre-edit text to the fields;
// shell_components.py selects it for suites that import it.
import QtQuick
import QtTest
import QtQuick.VirtualKeyboard
import "../../companion-shell" as Shell

Item {
    id: root
    width: 420
    height: 760
    Shell.Config { id: config }
    QtObject {
        id: scene
        property var theme: config
        property string page: "memo"
    }
    Loader {
        id: memoLoader
        width: 300
        height: 300
        active: false
        sourceComponent: Shell.Memo { stateModel: scene }
    }
    Shell.TasksWidget {
        id: tasks
        y: 320
        width: 300
        theme: config
    }
    TestCase {
        name: "ImeComposition"
        when: windowShown
        readonly property var entry: findChild(tasks, "taskEntry")
        readonly property var store: findChild(config, "settingsStore")
        // The settings store stub completes writes only when told to.
        function finishWrites() {
            for (let attempt = 0; attempt < 10 && config.optionsSaving; attempt++) {
                if (config.pendingOptions) store.finishSave();
                else config.flushOptions();
                wait(0);
            }
            compare(config.optionsSaving, false);
        }
        function saved() { finishWrites(); return config.memo; }
        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({animationsEnabled: false, tasks: []}));
            scene.page = "memo";
            tasks.pendingAdd = "";
            entry.clear();
            wait(20);
        }
        function cleanup() {
            InputContext.preeditText = "";
            memoLoader.active = false;
            entry.clear();
        }
        function openMemo(committed) {
            memoLoader.active = true;
            const note = findChild(memoLoader.item, "memoText");
            note.forceActiveFocus();
            note.text = committed;
            note.cursorPosition = committed.length;
            tryVerify(() => saved() === committed, 3000);
            return note;
        }
        function compose(field, syllable) {
            InputContext.preeditText = syllable;
            compare(field.inputMethodComposing, true, "the input method is composing");
            compare(field.preeditText, syllable);
        }
        function test_closing_the_sheet_keeps_the_syllable_being_composed() {
            const note = openMemo("장보기 ");
            compose(note, "빵");
            compare(note.text, "장보기 ", "pre-edit is not yet part of the text");
            // The sheet starts closing (ScreenShell clears the page).
            scene.page = "";
            tryVerify(() => saved() === "장보기 빵", 3000, "saved " + config.memo);
            // Then the page is destroyed; the syllable is not saved twice.
            memoLoader.active = false;
            wait(50);
            compare(saved(), "장보기 빵");
        }
        function test_destroyed_without_a_page_change_still_keeps_it() {
            const note = openMemo("메모 ");
            compose(note, "가");
            memoLoader.active = false;
            tryVerify(() => saved() === "메모 가", 3000, "saved " + config.memo);
        }
        function test_syllable_composed_in_the_middle_goes_to_the_cursor() {
            const note = openMemo("앞 뒤");
            note.cursorPosition = 2;
            compose(note, "중");
            scene.page = "";
            tryVerify(() => saved() === "앞 중뒤", 3000, "saved " + config.memo);
        }
        function test_a_syllable_the_input_method_already_committed_is_saved_once() {
            const note = openMemo("메모 ");
            compose(note, "가");
            InputContext.commit();
            compare(note.inputMethodComposing, false);
            compare(note.text, "메모 가");
            scene.page = "";
            memoLoader.active = false;
            tryVerify(() => saved() === "메모 가", 3000, "saved " + config.memo);
            wait(50);
            compare(saved(), "메모 가");
        }
        function test_typing_still_waits_for_the_syllable_before_saving() {
            const note = openMemo("메모");
            compose(note, "가");
            wait(850);  // Memo's debounce is 700 ms.
            compare(saved(), "메모", "a regular save does not take an unfinished syllable");
            InputContext.commit();
            tryVerify(() => saved() === "메모가", 3000, "saved " + config.memo);
        }
        function test_adding_a_task_with_a_tap_keeps_the_last_syllable() {
            entry.forceActiveFocus();
            entry.text = "우유 사";
            entry.cursorPosition = entry.text.length;
            compose(entry, "기");
            const add = findChild(tasks, "taskAdd");
            mouseClick(add);
            tryVerify(() => tasks.state.items.some(item => item.text === "우유 사기"), 2000, "the task includes the composed syllable");
            finishWrites();
            tryCompare(entry, "text", "");
            compare(entry.inputMethodComposing, false, "the field is empty, with no leftover syllable");
        }
        function test_a_single_composing_syllable_can_be_added() {
            entry.forceActiveFocus();
            compose(entry, "빵");
            const add = findChild(tasks, "taskAdd");
            compare(add.enabled, true, "the add button counts the syllable on screen");
            mouseClick(add);
            tryVerify(() => tasks.state.items.some(item => item.text === "빵"), 2000);
        }
    }
}
