// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

// Changing a key from the shortcut guide. The compositor's `msg` client and
// the helper (standalone/shortcut_settings.py) are the Process stand-in here,
// so no compositor is asked and no file is read or written; the tests print
// what each would print. The helper itself is tests/test_shortcut_settings.py,
// how its lines are read and worded tests/test_shortcut_edit_logic.js.
Item {
    id: root
    width: 480
    height: 640

    QtObject {
        id: palette
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: "#cba4af"
        property bool isDark: false
        property bool motionEnabled: false
        property bool animationsEnabled: false
        property bool reducedMotion: true
        property bool fades: false
        property real motionStrength: 0
        property real travel: 0
        property int radius: 16
        property int surfaceRoundness: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        property string material: "milk"
        property string decoration: "none"
        property string pressResponse: "classic"
        property var surfaceMaterials: ({})
        property var effectLayers: []
        property int effectStrength: 0
        property int glossStrength: 0
        property int textureStrength: 0
        property int decorationStrength: 0
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: model
        readonly property var theme: palette
        property bool standaloneMode: true
        property bool profileShortcuts: true
        property var profileKeymap: ({})
        property string profileBackend: "marshmallow"
        property bool taskManagerShortcut: false
        property bool magnifierAvailable: false
    }
    Component {
        id: guideComponent
        Shell.ShortcutGuide {
            width: 440
            height: 560
            stateModel: model
            editScript: "/fixture/shortcut_settings.py"
        }
    }

    // The same guide where the daemon can say which key switches to Korean.
    Component {
        id: inputGuideComponent
        Shell.ShortcutGuide {
            width: 440
            height: 560
            stateModel: model
            editScript: "/fixture/shortcut_settings.py"
            daemon: "/fixture/marshmallow-daemon"
        }
    }

    TestCase {
        id: test
        name: "ShortcutEdit"
        when: windowShown

        readonly property string revision: "ab".repeat(32)
        readonly property string next: "cd".repeat(32)
        readonly property var program: ["python3", "-B", "/fixture/shortcut_settings.py"]

        function init() {
            // Anything the editor's own files or a broken binding complain about fails the test.
            failOnWarning(/ShortcutEdit|TypeError|ReferenceError|Binding loop/);
            model.standaloneMode = true;
            model.profileShortcuts = true;
            model.profileBackend = "marshmallow";
        }
        // A client's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        function shell(keys, call) { return {keys: keys, action: "spawn", shell: call, "default": false}; }
        function builtIn(keys, action) { return {keys: keys, action: action, "default": true}; }
        function own(keys, action) { return {keys: keys, action: action, "default": false}; }
        // What a generated login profile binds, with the changes a test asks for.
        function rows(changes) {
            const list = [
                builtIn("Super+Q", "close"), builtIn("Super+Up", "toggle-maximize"), builtIn("Super+Left", "snap-left"),
                shell("Super+A", "toggleApps"), shell("Super+W", "toggleWindows"),
                shell("Alt+Tab", "switcher next"), shell("Super+Tab", "switcher next"),
                shell("Alt+Shift+Tab", "switcher previous"), shell("Super+Shift+Tab", "switcher previous"),
                shell("Super+C", "toggleControls"), shell("Super+N", "toggleNotifications"),
                shell("Super+I", "toggleIsland"), shell("Super+D", "toggleDock"),
                shell("Super+Shift+S", "capture region"), shell("Print", "capture full"),
                shell("Super+L", "lockScreen"), shell("Super+E", "openFileManager"), shell("Super+V", "openClipboard")
            ];
            const dropped = changes && changes.without || [];
            return list.filter(row => !dropped.includes(row.keys)).concat(changes && changes.add || []);
        }
        function liveReply(list) { return JSON.stringify({ok: true, binds: list, super_tap: null}) + "\n"; }
        // A client printed `text` and ended.
        function answer(client, text, code) {
            client.stdout.text = text;
            client.stdout.streamFinished();
            client.running = false;
            client.exited(code === undefined ? 0 : code, 0);
        }
        function liveOf(guide) { return part(guide, "shortcutLiveClient"); }
        function readerOf(guide) { return part(part(guide, "shortcutEditReader"), "bridgeWorker"); }
        function writerOf(guide) { return part(part(guide, "shortcutEditWriter"), "bridgeWorker"); }
        // The compositor said which keys work now.
        function answerLive(guide, list) {
            const client = liveOf(guide);
            tryVerify(() => client.running, 2000, "the live keys are asked for");
            answer(client, liveReply(list === undefined ? rows() : list));
        }
        // The helper's `get` reply; only the key of the app drawer has its command in the file.
        function fileState(change) {
            return Object.assign({ok: true, editable: true, reason: "", revision: revision, managed: [],
                                  spawn_keys: ["Super+a"], count: 0, limit: 1024, accepted: true,
                                  path: "/test-config/marshmallow/compositor.toml"}, change || {});
        }
        function answerRead(guide, value) {
            const reader = readerOf(guide);
            tryVerify(() => reader.running, 2000, "the helper is asked what the file holds");
            compare(reader.command, program.concat(["get"]));
            answer(reader, JSON.stringify(value === undefined ? fileState() : value));
            tryVerify(() => !reader.running, 2000, "the read ended");
        }
        function makeGuide() {
            const guide = createTemporaryObject(guideComponent, root);
            verify(guide);
            wait(20);
            return guide;
        }
        // A guide whose keys were read and whose file can be edited.
        function editableGuide(list, state) {
            const guide = makeGuide();
            answerLive(guide, list);
            answerRead(guide, state);
            tryVerify(() => guide.editing, 2000, "keys can be changed");
            return guide;
        }
        function row(guide, group, id) { return findChild(guide, "shortcut_" + group + "_" + id); }
        function editButton(guide, group, id) { return findChild(guide, "shortcutEdit_" + group + "_" + id); }
        function press(item) {
            verify(item.visible && item.enabled, item.objectName + " can be pressed");
            item.forceActiveFocus(Qt.TabFocusReason);
            verify(item.activeFocus, item.objectName + " has focus");
            wait(20);
            keyClick(Qt.Key_Space);
        }
        // Opens the form of one row with the keyboard and returns it.
        function openEditor(guide, group, id) {
            tryVerify(() => editButton(guide, group, id) !== null, 2000, "the row has a 키 바꾸기 button");
            press(editButton(guide, group, id));
            tryVerify(() => guide.editorOpen && findChild(guide, "shortcutEditSheet") !== null, 2000, "the form opened");
            const sheet = part(guide, "shortcutEditSheet");
            tryVerify(() => part(sheet, "shortcutEditKey").activeFocus, 2000, "the keyboard is on the key field's button");
            return sheet;
        }
        // Presses one key in the key field.
        function typeKey(sheet, key) {
            press(part(sheet, "shortcutEditKey"));
            tryVerify(() => sheet.listening && part(sheet, "shortcutEditCatcher").activeFocus, 2000, "the field waits for a key");
            keyClick(key);
            tryVerify(() => !sheet.listening, 2000, "the field closed when the key was let go");
        }
        // The change that is running, as the words after the script.
        function asked(guide) {
            const writer = writerOf(guide);
            tryVerify(() => guide.editBusy && writer.running, 2000, "a change is running");
            compare(writer.command.slice(0, 3), program);
            return writer.command.slice(3);
        }
        function finish(guide, value, code) {
            answer(writerOf(guide), JSON.stringify(value), code);
            tryVerify(() => !guide.editBusy, 2000, "the change ended");
        }
        function applied(change) {
            return Object.assign({ok: true, event: "applied", changed: true, revision: next, managed: [],
                                  spawn_keys: ["Super+a"], displaced: null, reload: "confirmed"}, change || {});
        }

        function test_rows_can_be_edited_only_once_the_helper_says_so() {
            const guide = makeGuide();
            answerLive(guide);
            // Listed and laid out: a row that was only just made has no width yet.
            tryVerify(() => row(guide, "window", "close") !== null && row(guide, "window", "close").inner > 100, 2000,
                      "the compositor's keys are listed");
            // The keys are known, the file is not yet: the guide is as it was.
            verify(!guide.editing);
            compare(editButton(guide, "window", "close"), null);
            verify(!part(guide, "shortcutEditAbout").visible);
            const plainWidth = row(guide, "window", "close").inner;

            answerRead(guide);
            tryVerify(() => guide.editing && editButton(guide, "window", "close") !== null, 2000);
            verify(!writerOf(guide).running, "reading changes nothing");
            verify(part(guide, "shortcutEditAbout").visible);
            // A key of the compositor's own can be moved.
            const button = editButton(guide, "window", "close");
            verify(button.visible && button.enabled);
            verify(button.width >= 48 && button.height >= 48, "large enough to touch");
            compare(button.Accessible.name, "창 닫기 키 바꾸기");
            tryVerify(() => row(guide, "window", "close").inner > 100 && row(guide, "window", "close").inner < plainWidth, 2000,
                      "the button has room of its own");
            // A key that calls the shell only when its command is written in the file.
            verify(editButton(guide, "global", "apps") !== null);
            compare(editButton(guide, "global", "controls"), null);
            // Keys that work inside one panel are not the compositor's.
            verify(row(guide, "sheet", "back") !== null);
            compare(editButton(guide, "sheet", "back"), null);
            // Nothing was changed here yet, so there is nothing to put back.
            verify(!part(guide, "shortcutResetAllArea").visible);
        }

        function test_a_file_that_cannot_be_edited_says_why_and_offers_nothing() {
            const guide = makeGuide();
            answerLive(guide);
            answerRead(guide, fileState({editable: false, reason: "block-not-last", revision: revision}));
            wait(50);
            verify(!guide.editing);
            compare(editButton(guide, "window", "close"), null);
            const blocked = part(guide, "shortcutEditBlocked");
            verify(blocked.visible);
            verify(blocked.text.startsWith("설정 파일에서 단축키 편집 구역 아래에 다른 단축키가 있어서"), blocked.text);
            verify(!part(guide, "shortcutEditAbout").visible);
            verify(!writerOf(guide).running);
        }

        function test_other_sessions_never_ask_the_helper() {
            model.profileBackend = "kwin";
            const guide = makeGuide();
            wait(50);
            verify(!liveOf(guide).running);
            verify(!readerOf(guide).running && !writerOf(guide).running);
            verify(!guide.editing);
            compare(guide.editBlocked, "");
            verify(!part(guide, "shortcutEditAbout").visible);
            verify(!part(guide, "shortcutResetAllArea").visible);
        }

        function test_a_key_is_moved_with_the_switches_and_one_key_press() {
            const guide = editableGuide();
            const sheet = openEditor(guide, "window", "close");
            compare(sheet.label, "창 닫기");
            compare(part(sheet, "shortcutEditTitle").text, "‘창 닫기’ 키 바꾸기");
            compare(part(sheet, "shortcutEditCurrent").text, "지금 키는 Super + Q예요.");
            // The list is out of the way while the form is open.
            verify(!part(guide, "shortcutGuideScroll").visible);
            // It starts from the keys the action is held with now.
            verify(part(sheet, "shortcutEditModifier_Super").on);
            verify(!part(sheet, "shortcutEditModifier_Ctrl").on);
            const apply = part(sheet, "shortcutEditApply");
            verify(!apply.enabled, "no key was pressed yet");
            compare(part(sheet, "shortcutEditPreview").text, "새 키: Super + (아직 누르지 않은 키)");
            for (const name of ["shortcutEditKey", "shortcutEditCancel", "shortcutEditModifier_Super", "shortcutEditApply"])
                verify(part(sheet, name).height >= 48 && part(sheet, name).width >= 48, name + " is large enough to touch");

            // A key to hold is not taken as the key; a key the compositor cannot name is said.
            press(part(sheet, "shortcutEditKey"));
            tryVerify(() => sheet.listening, 2000);
            keyClick(Qt.Key_Shift);
            verify(sheet.listening && sheet.key === "");
            keyClick(Qt.Key_K);
            tryVerify(() => !sheet.listening && sheet.key === "K", 2000);
            tryVerify(() => part(sheet, "shortcutEditKey").activeFocus, 2000, "the keyboard is back on the button");
            compare(sheet.target, "Super+K");
            compare(part(sheet, "shortcutEditPreview").text, "새 키: Super + K");
            verify(!part(sheet, "shortcutEditConflict").visible);
            verify(apply.enabled);

            // Another key to hold is one switch away.
            press(part(sheet, "shortcutEditModifier_Ctrl"));
            compare(sheet.target, "Super+Ctrl+K");
            verify(apply.enabled);

            press(apply);
            compare(asked(guide), ["move", "--from", "Super+Q", "--to", "Super+Ctrl+K", "--expected", revision]);
            verify(sheet.busy && !apply.enabled);
            verify(!readerOf(guide).running);
            finish(guide, applied({managed: [{keys: "Super+Ctrl+K", action: "close"}, {keys: "Super+Q", action: "none"}]}));

            // The form goes away and the list says what happened.
            tryVerify(() => !guide.editorOpen, 2000);
            compare(guide.editMessage, "‘창 닫기’ 키를 Super + Ctrl + K(으)로 바꿨어요.");
            const status = part(guide, "shortcutEditStatus");
            tryVerify(() => status.visible && status.text === guide.editMessage, 2000);
            // The keys are asked for again; the helper's own reply already said what the file holds.
            answerLive(guide, rows({without: ["Super+Q"], add: [own("Super+Ctrl+K", "close")]}));
            tryVerify(() => row(guide, "window", "close") !== null
                && row(guide, "window", "close").Accessible.name === "창 닫기, Super + Ctrl + K 키", 2000);
            wait(50);
            verify(!readerOf(guide).running, "the file is not read again after a change that reported it");
            compare(guide.editState.revision, next);
            // The row can be changed again, and what was changed can be put back.
            tryVerify(() => editButton(guide, "window", "close") !== null && editButton(guide, "window", "close").enabled, 2000);
            verify(part(guide, "shortcutResetAllArea").visible);
        }

        function test_a_key_another_action_uses_is_taken_only_after_a_yes() {
            const guide = editableGuide();
            const sheet = openEditor(guide, "window", "close");
            const apply = part(sheet, "shortcutEditApply");
            typeKey(sheet, Qt.Key_W);
            compare(sheet.target, "Super+W");
            compare(sheet.takenLabel, "열린 창 보기");
            const warning = part(sheet, "shortcutEditConflict");
            verify(warning.visible);
            compare(warning.text, "이미 ‘열린 창 보기’에 쓰이고 있어요. 바꾸면 그 동작은 키가 없어져요.");
            verify(!apply.enabled, "not without a yes");
            const yes = part(sheet, "shortcutEditTakeOver");
            verify(yes.visible && yes.height >= 48);
            press(yes);
            verify(sheet.takeOver && apply.enabled);
            // A yes for one combination is not a yes for another.
            press(part(sheet, "shortcutEditModifier_Shift"));
            compare(sheet.target, "Super+Shift+W");
            verify(!sheet.takeOver);
            verify(!warning.visible && apply.enabled, "nothing uses that one");
            press(part(sheet, "shortcutEditModifier_Shift"));
            compare(sheet.target, "Super+W");
            verify(warning.visible && !sheet.takeOver && !apply.enabled);
            press(yes);
            verify(apply.enabled);

            press(apply);
            compare(asked(guide), ["move", "--from", "Super+Q", "--to", "Super+W", "--take-over", "--expected", revision]);
            // The file changed meanwhile: nothing was written, and the form stays to try again.
            finish(guide, {ok: false, event: "failed", error: "conflict"}, 1);
            verify(guide.editorOpen);
            const message = part(sheet, "shortcutEditMessage");
            tryVerify(() => message.visible, 2000);
            verify(message.text.startsWith("그 사이 설정 파일이 바뀌어서"), message.text);
            // Both are read again: the keys, then the file.
            answerLive(guide);
            answerRead(guide, fileState({revision: next}));
            tryVerify(() => guide.editing && guide.editState.revision === next, 2000);
            verify(guide.editorOpen, "the form is still there");
            tryVerify(() => {
                for (let node = root.Window.activeFocusItem; node; node = node.parent)
                    if (node === sheet) return true;
                return false;
            }, 2000, "the keyboard is still inside the form");

            // This time the key is taken, and the list names the action that lost it.
            tryVerify(() => apply.enabled, 2000);
            press(apply);
            compare(asked(guide), ["move", "--from", "Super+Q", "--to", "Super+W", "--take-over", "--expected", next]);
            finish(guide, applied({revision: revision, displaced: {keys: "Super+W", action: "spawn"},
                                   managed: [{keys: "Super+W", action: "close"}, {keys: "Super+Q", action: "none"}]}));
            tryVerify(() => !guide.editorOpen, 2000);
            compare(guide.editMessage, "‘창 닫기’ 키를 Super + W(으)로 바꿨어요. ‘열린 창 보기’에는 이제 키가 없어요.");
        }

        function test_keys_that_type_need_a_key_to_hold() {
            const guide = editableGuide();
            const sheet = openEditor(guide, "window", "close");
            const apply = part(sheet, "shortcutEditApply");
            // Without Super, Ctrl or Alt a letter would be taken away from typing.
            press(part(sheet, "shortcutEditModifier_Super"));
            verify(!part(sheet, "shortcutEditModifier_Super").on);
            typeKey(sheet, Qt.Key_K);
            compare(sheet.target, "K");
            const problem = part(sheet, "shortcutEditProblem");
            verify(problem.visible && !apply.enabled);
            verify(problem.text.startsWith("글자, 숫자, Tab, Enter, 방향키 같은 키는"), problem.text);
            press(part(sheet, "shortcutEditModifier_Shift"));
            compare(sheet.target, "Shift+K");
            verify(problem.visible && !apply.enabled, "Shift alone still types");
            // A function key is nobody's letter.
            typeKey(sheet, Qt.Key_F9);
            compare(sheet.target, "Shift+F9");
            verify(!problem.visible && apply.enabled);
            // The key it already has is not a change.
            press(part(sheet, "shortcutEditModifier_Shift"));
            press(part(sheet, "shortcutEditModifier_Super"));
            typeKey(sheet, Qt.Key_Q);
            compare(sheet.target, "Super+Q");
            verify(!apply.enabled);
            compare(problem.text, "지금 쓰는 키와 같아요.");
            verify(!writerOf(guide).running);
        }

        function test_escape_leaves_the_key_field_first_and_the_form_second() {
            const guide = editableGuide();
            const sheet = openEditor(guide, "window", "close");
            press(part(sheet, "shortcutEditKey"));
            tryVerify(() => sheet.listening, 2000);
            keyClick(Qt.Key_Escape);
            tryVerify(() => !sheet.listening, 2000);
            compare(sheet.key, "", "Esc is never the new key");
            verify(guide.editorOpen, "the form is still open");
            tryVerify(() => part(sheet, "shortcutEditKey").activeFocus, 2000);

            keyClick(Qt.Key_Escape);
            tryVerify(() => !guide.editorOpen, 2000);
            verify(!writerOf(guide).running, "nothing was changed");
            compare(guide.editMessage, "");
            // The list is back and the keyboard is on the row's button again.
            tryVerify(() => part(guide, "shortcutGuideScroll").visible, 2000);
            tryVerify(() => editButton(guide, "window", "close") !== null && editButton(guide, "window", "close").activeFocus,
                      2000, "focus returned to the row's button");

            // 취소 does the same.
            const again = openEditor(guide, "window", "close");
            press(part(again, "shortcutEditCancel"));
            tryVerify(() => !guide.editorOpen, 2000);
            verify(!writerOf(guide).running);
        }

        function test_a_changed_row_and_all_changes_can_be_put_back() {
            const changed = [{keys: "Super+Ctrl+K", action: "close"}, {keys: "Super+Q", action: "none"}];
            const guide = editableGuide(rows({without: ["Super+Q"], add: [own("Super+Ctrl+K", "close")]}),
                                        fileState({managed: changed, count: 2}));
            const area = part(guide, "shortcutResetAllArea");
            verify(area.visible);

            // One row: its form offers 기본값으로.
            const sheet = openEditor(guide, "window", "close");
            const back = part(sheet, "shortcutEditReset");
            verify(back.visible && back.height >= 48);
            press(back);
            compare(asked(guide), ["reset", "--keys", "Super+Ctrl+K", "--expected", revision]);
            finish(guide, applied());
            tryVerify(() => !guide.editorOpen, 2000);
            compare(guide.editMessage, "‘창 닫기’ 키를 기본값으로 되돌렸어요.");
            answerLive(guide);
            tryVerify(() => row(guide, "window", "close") !== null
                && row(guide, "window", "close").Accessible.name === "창 닫기, Super + Q 키", 2000);
            tryVerify(() => !area.visible, 2000, "nothing is left to put back");
        }

        function test_putting_everything_back_asks_first() {
            const changed = [{keys: "Super+Ctrl+K", action: "close"}, {keys: "Super+Q", action: "none"}];
            const guide = editableGuide(rows({without: ["Super+Q"], add: [own("Super+Ctrl+K", "close")]}),
                                        fileState({managed: changed, count: 2}));
            const all = part(guide, "shortcutResetAll");
            verify(all.height >= 48);
            press(all);
            tryVerify(() => guide.confirmResetAll, 2000);
            verify(part(guide, "shortcutResetAllQuestion").visible);
            verify(!writerOf(guide).running, "asking changes nothing");
            // The keyboard lands on the safe answer.
            const keep = part(guide, "shortcutResetAllCancel");
            tryVerify(() => keep.activeFocus, 2000);
            keyClick(Qt.Key_Space);
            tryVerify(() => !guide.confirmResetAll, 2000);
            verify(!writerOf(guide).running);
            tryVerify(() => all.visible && all.activeFocus, 2000, "focus returned to the button");

            // Esc is also a no.
            press(all);
            tryVerify(() => guide.confirmResetAll && keep.activeFocus, 2000);
            keyClick(Qt.Key_Escape);
            tryVerify(() => !guide.confirmResetAll, 2000);
            verify(!writerOf(guide).running);

            press(all);
            tryVerify(() => guide.confirmResetAll && keep.activeFocus, 2000);
            press(part(guide, "shortcutResetAllConfirm"));
            compare(asked(guide), ["reset-all", "--expected", revision]);
            finish(guide, applied());
            compare(guide.editMessage, "모든 단축키를 기본값으로 되돌렸어요.");
            answerLive(guide);
            tryVerify(() => !part(guide, "shortcutResetAllArea").visible, 2000);
        }

        function test_the_input_methods_key_is_listed_but_cannot_be_changed_here() {
            const guide = createTemporaryObject(inputGuideComponent, root);
            verify(guide);
            wait(20);
            answerLive(guide);
            answerRead(guide);
            tryVerify(() => guide.editing, 2000, "keys can be changed");
            const worker = part(part(guide, "shortcutInputReader"), "bridgeWorker");
            tryVerify(() => worker.running, 2000, "the daemon is asked about Korean input");
            compare(worker.command, ["/fixture/marshmallow-daemon", "--helper", "hangul-input", "status"]);
            answer(worker, JSON.stringify({ok: true, value: {
                schema: 1, state: "ready", framework: "running", installed: true, configured: true, available: true,
                canAdd: false, group: "기본", ids: ["keyboard-us", "hangul"], toggleKeys: ["Control+space", "Hangul"]}}));
            tryVerify(() => row(guide, "input", "hangul-toggle") !== null, 2000, "한영 전환 is listed");
            tryVerify(() => editButton(guide, "window", "close") !== null, 2000, "a compositor key can be changed");
            compare(editButton(guide, "input", "hangul-toggle"), null, "the input method's key cannot");
            // 글자 입력 follows 창 관리, where 자판 배열 바꾸기 would be.
            const y = item => item.mapToItem(guide, 0, 0).y;
            const windows = part(guide, "shortcutGroup_window"), input = part(guide, "shortcutGroup_input");
            const next = part(guide, "shortcutGroup_sheet");
            verify(y(windows) < y(input) && y(input) < y(next), "the group order");
        }
        function test_hiding_the_guide_closes_the_form() {
            const guide = editableGuide();
            openEditor(guide, "window", "close");
            guide.visible = false;
            tryVerify(() => !guide.editorOpen, 2000);
            verify(!writerOf(guide).running);
            guide.visible = true;
            wait(50);
            verify(!guide.editorOpen, "it does not come back by itself");
        }
    }
}
