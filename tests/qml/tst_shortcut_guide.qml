// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 480
    height: 640

    // Only the palette and session flags are supplied; the guide is read-only.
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
        property string profileBackend: ""
        property bool taskManagerShortcut: false
        property bool magnifierAvailable: false
    }
    Shell.ShortcutGuide {
        id: guide
        width: 440
        height: 420
        stateModel: model
    }

    // A guide in the standalone session, whose daemon can say which key
    // switches between Korean and English.
    Component {
        id: inputGuideComponent
        Shell.ShortcutGuide {
            width: 440
            height: 420
            stateModel: model
            daemon: "/fixture/marshmallow-daemon"
        }
    }

    TestCase {
        name: "ShortcutGuide"
        when: windowShown

        function init() {
            findChild(guide, "shortcutSearch").text = "";
            guide.width = 440;
            guide.height = 420;
            model.standaloneMode = true;
            model.profileShortcuts = true;
            model.profileBackend = "";
            model.profileKeymap = ({});
            model.taskManagerShortcut = false;
            model.magnifierAvailable = false;
            findChild(guide, "shortcutGuideScroll").flickable.contentY = 0;
            wait(20);
        }
        function row(group, id) {
            return findChild(guide, "shortcut_" + group + "_" + id);
        }

        // --- 한영 전환 -------------------------------------------------------
        readonly property string inputNote: "입력기(Fcitx5)가 받는 키예요. ‘자판 배열 바꾸기’와는 다른 동작이에요."
        // The daemon's `hangul-input status` report.
        function hangulReport(state, toggleKeys) {
            const listed = state === "ready";
            return {schema: 1, state: state, framework: listed ? "running" : "not-running", installed: true,
                    configured: listed ? true : null, available: listed ? true : null, canAdd: false,
                    group: listed ? "기본" : null, ids: listed ? ["keyboard-us", "hangul"] : null,
                    toggleKeys: toggleKeys === undefined ? null : toggleKeys};
        }
        function inputWorker(owner) {
            const reader = findChild(owner, "shortcutInputReader");
            verify(reader, "shortcutInputReader");
            const worker = findChild(reader, "bridgeWorker");
            verify(worker, "bridgeWorker");
            return worker;
        }
        // The daemon is asked, only to read, and answers `value`.
        function answerInput(owner, value) {
            const worker = inputWorker(owner);
            tryVerify(() => worker.running, 2000, "the daemon is asked about Korean input");
            compare(worker.command, ["/fixture/marshmallow-daemon", "--helper", "hangul-input", "status"]);
            worker.stdout.text = JSON.stringify(value);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(value.ok ? 0 : 1, 0);
            tryVerify(() => !findChild(owner, "shortcutInputReader").running, 2000, "the answer was taken");
        }
        function inputGuide() {
            const made = createTemporaryObject(inputGuideComponent, root);
            verify(made);
            return made;
        }
        function inputRow(owner) { return findChild(owner, "shortcut_input_hangul-toggle"); }

        function test_hangul_switch_has_a_row_of_its_own_with_the_input_methods_keys() {
            const made = inputGuide();
            tryVerify(() => inputWorker(made).running, 2000);
            compare(findChild(made, "shortcutGroup_input"), null, "nothing is listed before the answer");
            answerInput(made, {ok: true, value: hangulReport("ready", ["Control+space", "Hangul"])});
            tryVerify(() => inputRow(made) !== null, 2000, "한영 전환 is listed");
            const found = inputRow(made);
            compare(findChild(made, "shortcutGroupTitle_input").text, "글자 입력");
            compare(found.Accessible.name, "한영 전환, Ctrl + Space 또는 한영 키. " + inputNote);
            const note = findChild(found, "shortcutNote");
            verify(note.visible, "the row says whose key it is");
            compare(note.text, inputNote);
            const caps = findChild(found, "shortcutKeys");
            verify(caps.width > 0 && caps.height > 0, "key caps are drawn");
            verify(found.height >= 48);
            // Listed right after the keys that work everywhere.
            const y = item => item.mapToItem(made, 0, 0).y;
            const everywhere = findChild(made, "shortcutGroup_global"), next = findChild(made, "shortcutGroup_sheet");
            verify(y(everywhere) < y(found) && y(found) < y(next), "글자 입력 follows 어디서나");
            // The guide's own instance, with no daemon, asks nothing and lists nothing.
            verify(!inputWorker(guide).running);
            compare(findChild(guide, "shortcutGroup_input"), null);
        }

        function test_hangul_switch_names_no_key_the_input_method_did_not_list() {
            const made = inputGuide();
            answerInput(made, {ok: true, value: hangulReport("ready", null)});
            tryVerify(() => inputRow(made) !== null, 2000);
            const found = inputRow(made);
            compare(found.Accessible.name, "한영 전환, 입력기(Fcitx5)가 받는 키예요. 어떤 키인지는 Fcitx5 설정에서 볼 수 있어요.");
            compare(findChild(found, "shortcutKeys").width, 0, "no key is guessed");
            verify(findChild(found, "shortcutNote").visible);
            // Still found by its name.
            findChild(made, "shortcutSearch").text = "한영";
            tryVerify(() => inputRow(made) !== null && findChild(made, "shortcutGroup_sheet") === null, 2000);
        }

        function test_hangul_switch_is_listed_only_while_korean_can_be_typed() {
            const made = inputGuide();
            answerInput(made, {ok: true, value: hangulReport("framework-missing", null)});
            wait(50);
            compare(findChild(made, "shortcutGroup_input"), null, "a stopped input method has no key to show");
            // Each time the guide is shown again it asks again.
            made.visible = false;
            wait(20);
            verify(!inputWorker(made).running, "nothing is asked while hidden");
            made.visible = true;
            answerInput(made, {ok: true, value: hangulReport("ready", ["Hangul"])});
            tryVerify(() => inputRow(made) !== null, 2000);
            compare(inputRow(made).Accessible.name, "한영 전환, 한영 키. " + inputNote);
            // A daemon that could not answer takes the row away again.
            made.visible = false;
            wait(20);
            made.visible = true;
            answerInput(made, {ok: false, error: "hangul-bus"});
            tryVerify(() => inputRow(made) === null, 2000, "no answer, no row");
            // Outside the Marshmallow session nothing is asked at all.
            made.visible = false;
            wait(20);
            model.standaloneMode = false;
            made.visible = true;
            wait(50);
            verify(!inputWorker(made).running, "Plasma sessions do not ask the daemon");
            compare(findChild(made, "shortcutGroup_input"), null);
        }

        function test_rows_name_the_action_then_the_keys() {
            const apps = row("global", "apps");
            verify(apps !== null);
            compare(apps.Accessible.name, "앱 보관함 열기, Super 또는 Super + A 키");
            compare(row("tools", "tab").Accessible.name, "도구 탭 이동, 왼쪽 화살표 또는 오른쪽 화살표 키");
            for (const id of ["global", "sheet", "switcher", "apps", "windows", "dock", "island", "tools", "calendar"])
                verify(findChild(guide, "shortcutGroup_" + id) !== null, id + " group is listed");
            verify(apps.height >= 48, "rows keep the 48 px rhythm");
            const caps = findChild(apps, "shortcutKeys");
            verify(caps.width > 0 && caps.height > 0, "key caps are drawn");
        }

        function test_tab_walks_rows_with_a_visible_focus_ring_and_scrolls() {
            const first = row("global", "apps");
            first.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(first, "activeFocus", true);
            verify(findChild(first, "shortcutFocusRing").visible);
            keyClick(Qt.Key_Tab);
            const second = row("global", "windows");
            tryCompare(second, "activeFocus", true);
            verify(!findChild(first, "shortcutFocusRing").visible);
            verify(findChild(second, "shortcutFocusRing").visible);

            const flick = findChild(guide, "shortcutGuideScroll").flickable;
            const last = row("calendar", "year");
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => flick.contentY > 0, 2000, "focusing a row below the fold scrolls to it");
            tryVerify(() => {
                const y = last.mapToItem(guide, 0, 0).y;
                return y >= 0 && y + last.height <= guide.height + 1;
            }, 2000, "the focused row is inside the view");
        }

        function test_profile_and_plasma_list_only_what_they_bind() {
            verify(row("global", "files") !== null);
            model.profileShortcuts = false;
            wait(20);
            compare(row("global", "files"), null, "older profiles do not bind Super+E");
            verify(row("global", "controls") !== null);

            model.standaloneMode = false;
            wait(20);
            compare(row("global", "controls"), null);
            compare(findChild(guide, "shortcutGroup_switcher"), null, "the shell's switcher is standalone only");
            const next = row("global", "switch-next");
            compare(next.Accessible.name, "다음 창으로 전환, Alt + Tab 키");
            verify(row("global", "lock") !== null);
            verify(row("sheet", "back") !== null, "the shell's own keys stay");
        }

        function test_backend_and_optional_shortcuts_are_live() {
            model.profileBackend = "niri";
            model.profileKeymap = ({apps: "Super+Ctrl+K"});
            model.taskManagerShortcut = true;
            tryVerify(() => row("global", "apps").Accessible.name === "앱 보관함 열기, Super + Ctrl + K 키");
            const field = findChild(guide, "shortcutSearch");
            field.text = "Ctrl+Shift+Esc";
            tryVerify(() => row("global", "task-manager") !== null);
            model.taskManagerShortcut = false;
            tryVerify(() => row("global", "task-manager") === null);
            field.text = "Super+Alt+0";
            model.magnifierAvailable = true;
            wait(20);
            compare(row("global", "magnifier-reset"), null);
            model.profileBackend = "hyprland";
            tryVerify(() => row("global", "magnifier-reset") !== null);
        }

        function test_search_keyboard_navigation_and_recovery() {
            const field = findChild(guide, "shortcutSearch");
            const clear = findChild(guide, "shortcutClearSearch");
            const result = findChild(guide, "shortcutSearchResult");
            verify(!!field && !!clear && !!result);
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "ＣＴＲＬ＋Ｆ";
            tryCompare(result, "text", "단축키 1개");
            verify(row("apps","find") !== null);
            compare(row("global","apps"),null);
            keyClick(Qt.Key_Down);
            tryCompare(row("apps","find"),"activeFocus",true);
            keyClick(Qt.Key_Escape);
            tryCompare(field,"text","");
            tryCompare(field,"activeFocus",true);
            verify(row("global","apps") !== null);
            field.text = "없는 단축키";
            tryVerify(() => result.text.includes("없어요"));
            verify(clear.enabled);
            mouseClick(clear);
            tryCompare(field,"text","");
            tryCompare(field,"activeFocus",true);
            field.text = "Super+E";
            tryVerify(() => row("global","files") !== null);
            model.profileShortcuts = false;
            tryVerify(() => result.text.includes("없어요"));
            tryCompare(field,"text","Super+E");
        }

        function test_long_chords_wrap_inside_narrow_rows() {
            guide.width = 180;
            palette.typeScale = {caption: 20, control: 23, body: 24};
            tryVerify(() => row("global","switch-back").stacked);
            const target = row("global","switch-back");
            const keys = findChild(target,"shortcutKeys");
            wait(30);
            function check(item) {
                if (item.objectName === "shortcutKeyCap") {
                    const pos = item.mapToItem(target,0,0);
                    verify(pos.x >= 15 && pos.x + item.width <= target.width - 15);
                    verify(pos.y + item.height <= target.height + 1);
                }
                for (const child of item.children) check(child);
            }
            check(keys);
            palette.typeScale = {caption:13,control:15,body:16};
        }

        function test_arrows_cross_groups_and_return_to_search() {
            const field = findChild(guide, "shortcutSearch");
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(row("global", "apps"), "activeFocus", true);
            keyClick(Qt.Key_Down);
            tryCompare(row("global", "windows"), "activeFocus", true);
            keyClick(Qt.Key_Up);
            tryCompare(row("global", "apps"), "activeFocus", true);
            keyClick(Qt.Key_Up);
            tryCompare(field, "activeFocus", true);

            row("global", "clipboard").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(row("sheet", "back"), "activeFocus", true);
            keyClick(Qt.Key_Up);
            tryCompare(row("global", "clipboard"), "activeFocus", true);
            keyClick(Qt.Key_End);
            const last = row("calendar", "year");
            tryCompare(last, "activeFocus", true);
            const flick = findChild(guide, "shortcutGuideScroll").flickable;
            tryVerify(() => flick.contentY > 0);
            keyClick(Qt.Key_Down);
            compare(last.activeFocus, true, "the last result does not wrap");
            keyClick(Qt.Key_Home);
            tryCompare(row("global", "apps"), "activeFocus", true);
        }

        function test_navigation_uses_filtered_rows_and_leaves_tab_intact() {
            const field = findChild(guide, "shortcutSearch");
            const result = findChild(guide, "shortcutSearchResult");
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "달력";
            tryCompare(result, "text", "단축키 5개");
            keyClick(Qt.Key_Down);
            tryCompare(row("calendar", "day"), "activeFocus", true);
            keyClick(Qt.Key_End);
            tryCompare(row("calendar", "year"), "activeFocus", true);
            keyClick(Qt.Key_Home);
            tryCompare(row("calendar", "day"), "activeFocus", true);
            keyClick(Qt.Key_Tab);
            tryCompare(row("calendar", "week"), "activeFocus", true);
            keyClick(Qt.Key_Home);
            keyClick(Qt.Key_Up);
            tryCompare(field, "activeFocus", true);
            compare(field.text, "달력");
            keyClick(Qt.Key_Home);
            compare(field.activeFocus, true, "Home edits the search field instead of moving focus");
            field.text = "없는 단축키";
            tryVerify(() => result.text.includes("없어요"));
            keyClick(Qt.Key_Down);
            compare(field.activeFocus, true, "no result does not move focus");

            field.text = "";
            model.standaloneMode = false;
            tryVerify(() => row("global", "switch-next") !== null && row("global", "apps") === null);
            keyClick(Qt.Key_Down);
            tryCompare(row("global", "switch-next"), "activeFocus", true);
            row("global", "lock").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryCompare(row("sheet", "back"), "activeFocus", true);
        }

        function test_key_names_are_not_elided_with_large_text() {
            const original = palette.typeScale;
            try {
                guide.width = 180;
                palette.typeScale = {caption: 34, control: 34, body: 36};
                const target = row("global","switch-back");
                tryVerify(() => target.stacked);
                wait(30);
                let count = 0;
                function check(item) {
                    if (item.objectName === "shortcutKeyText") {
                        count++;
                        verify(item.text.length > 0);
                        verify(!item.truncated);
                        verify(item.contentWidth <= item.width + 1);
                        const p = item.mapToItem(target,0,0);
                        verify(p.x >= 0 && p.x + item.width <= target.width + 1);
                        verify(p.y >= 0 && p.y + item.height <= target.height + 1);
                    }
                    for (const child of item.children) check(child);
                }
                check(target);
                verify(count >= 2);
            } finally {
                palette.typeScale = original;
                guide.width = 440;
            }
        }
        function test_narrow_width_stacks_keys_under_the_action() {
            guide.width = 300;
            wait(20);
            const wide = row("global", "switch-back");
            const keys = findChild(wide, "shortcutKeys");
            tryVerify(() => wide.stacked, 2000, "long chords wrap below the label");
            verify(keys.y >= 16, "keys sit under the action");
            verify(keys.x + keys.width <= wide.width - 16 + 0.5, "keys stay inside the row");
            verify(wide.height >= keys.y + keys.height, "the row grows to hold the keys");

            guide.width = 440;
            wait(20);
            const short = row("global", "controls");
            verify(!short.stacked, "short chords stay beside the action");
        }
    }
}
