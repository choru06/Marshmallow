// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: fixture
    width: 900
    height: 760

    QtObject {
        id: colors
        property color card: "#fff0f0"
        property color paper: "#fff8f8"
        property color tint: "#f5d1d8"
        property color pressed: "#eec4cc"
        property color hover: "#fbe9ec"
        property color berry: "#934358"
        property color secondary: "#7b5d66"
        property color ink: "#493239"
        property color stroke: "#d4b4bd"
        property bool isDark: false
        property bool motionEnabled: false
        property bool fades: false
        property bool reducedMotion: false
        property string motionBase: "house"
        property string motionDessert: "marshmallow"
        property var motionOverrides: ({})
        property real motionStrength: 1
        property real travel: 0
        property int radius: 16
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        property var recentApps: []
        property var pinnedApps: []
        property var editingOptions: null
        property bool styleApps: false
        property string flavour: "Strawberry"
        property var flavours: ["Strawberry"]
        property var lightPalettes: ({Strawberry: {name: "딸기우유"}})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
        // With editingOptions set, a write stays pending like Config's queue.
        function setOption(key, value) {
            if (!editingOptions) { colors[key] = value; return; }
            const next = Object.assign({}, editingOptions);
            next[key] = value;
            editingOptions = next;
        }
    }
    QtObject {
        id: model
        property var theme: colors
        property string page: "apps"
        property string initialQuery: ""
        property bool captureReady: false
        property var notify: null
        property bool calendarOpen: false
        property var shellTimer: QtObject {
            function start(minutes) {}
            function startFocus(minutes) {}
        }
        property bool refuse: false
        property var togglePinned: null
        function openPage(page) { if (refuse) return false; model.page = page; return true; }
    }
    Shell.Launcher {
        id: launcher
        anchors.fill: parent
        anchors.margins: 20
        stateModel: model
    }

    TestCase {
        name: "Launcher"
        when: windowShown
        property var search: null
        property var grid: null

        function initTestCase() {
            search = findChild(launcher, "appSearch");
            grid = findChild(launcher, "appGrid");
            verify(search !== null);
            verify(grid !== null);
        }
        function init() {
            launcher.category = "";
            search.text = "";
            model.page = "apps";
            Quickshell.testLastLaunch = "";
            Quickshell.clipboardText = "";
            colors.recentApps = [];
            fixture.width = 900;
            fixture.height = 760;
        }
        function test_normalized_search_and_category_recovery() {
            search.text = "ＦＩＲＥＦＯＸ";
            tryCompare(grid, "count", 1);
            compare(launcher.entries[0].id, "firefox");
            launcher.category = "Utility";
            tryCompare(grid, "count", 1, 5000, "typing searches every app, not only the chosen chip");
            compare(findChild(launcher, "category-0").accent, true, "the chips show that search spans all apps");
            search.text = "";
            tryVerify(() => launcher.entries.every(entry => Array.from(entry.categories || []).includes("Utility")));
            launcher.category = "";
            search.text = "ＦＩＲＥＦＯＸ";
            tryCompare(grid, "count", 1);
            tryCompare(grid, "currentIndex", 0);
        }
        function test_keyboard_launch_tracks_recent_app() {
            search.text = "Kate";
            tryCompare(grid, "count", 1);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => grid.currentItem && grid.currentItem.children[0].activeFocus);
            keyClick(Qt.Key_Return);
            compare(Quickshell.testLastLaunch, "org.kde.kate");
            compare(model.page, "");
            compare(colors.recentApps[0], "org.kde.kate");
        }
        function test_calculation_copies_without_an_external_program() {
            search.text = "12*(3+4.5)";
            compare(launcher.answer, "90");
            const result = findChild(launcher, "calculatorResult");
            tryCompare(result, "visible", true);
            mouseClick(result);
            compare(Quickshell.clipboardText, "90");
            search.text = "1/0";
            compare(launcher.answer, "");
            tryCompare(result, "visible", false);
        }
        function test_portrait_and_landscape_keep_the_grid_inside_the_sheet() {
            for (const size of [[900, 760], [480, 800]]) {
                fixture.width = size[0]; fixture.height = size[1];
                waitForPolish(launcher);
                verify(grid.width <= launcher.width + 8);
                verify(grid.height > 100);
                compare(search.width + search.x <= launcher.width, true);
            }
        }
        function test_single_letters_do_not_flood_quick_actions() {
            for (const letter of ["c", "d", "m", "w"]) {
                search.text = letter;
                compare(launcher.actions.length, 0, "one letter offers no shell actions: " + letter);
            }
            search.text = "da";
            verify(launcher.actions.some(action => action.label === "어둡게 표시"));
            search.text = "타이머 10";
            compare(launcher.actions[0].label, "10분 타이머 시작");
            search.text = "눈";
            verify(launcher.actions.some(action => action.label === "날씨와 배경"), "a whole one-syllable word still matches");
        }
        function test_down_arrow_reaches_action_only_results() {
            search.text = "메모";
            tryCompare(grid, "count", 0);
            verify(launcher.actions.length > 0);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Return);
            compare(model.page, "memo");
        }
        function test_down_arrow_opens_motion_when_no_app_matches() {
            search.text = "움직임";
            tryCompare(grid, "count", 0);
            compare(launcher.actions.length, 1);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Return);
            compare(model.page, "motion");
        }
        function test_enter_runs_what_is_shown_first() {
            const original = DesktopEntries.applications;
            DesktopEntries.applications = {values: Array.from(original.values).concat([
                {id: "systemsettings", name: "시스템 설정", genericName: "설정", keywords: [], categories: ["Settings"]}])};
            search.text = "설정";
            tryCompare(grid, "count", 1);
            compare(launcher.actions[0].label, "제어 센터 열기", "the action row is drawn above the grid");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "controls", "Enter opens what is shown first");
            compare(Quickshell.testLastLaunch, "");
            DesktopEntries.applications = original;
        }
        function test_calculator_answer_is_first_for_enter_and_down() {
            search.text = "12*2";
            const result = findChild(launcher, "calculatorResult");
            tryCompare(result, "visible", true);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(Quickshell.clipboardText, "24");
            keyClick(Qt.Key_Down);
            verify(result.activeFocus, "Down reaches the answer before anything else");
            keyClick(Qt.Key_Up);
            verify(search.activeFocus);
        }
        function test_down_and_up_walk_actions_before_the_grid() {
            const original = DesktopEntries.applications;
            DesktopEntries.applications = {values: Array.from(original.values).concat([
                {id: "timer.app", name: "타이머 앱", genericName: "", keywords: [], categories: ["Utility"]}])};
            search.text = "타이머";
            tryCompare(grid, "count", 1);
            verify(launcher.actions.length > 0);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            const rows = launcher.resultRows();
            verify(rows[0].activeFocus, "the first action, not the first app");
            for (let index = 1; index < rows.length; index++) keyClick(Qt.Key_Down);
            keyClick(Qt.Key_Down);
            tryVerify(() => grid.currentItem && grid.currentItem.children[0].activeFocus);
            keyClick(Qt.Key_Up);
            verify(rows[rows.length - 1].activeFocus, "Up from the first app returns to the last action");
            DesktopEntries.applications = original;
        }
        function test_one_syllable_keywords_need_the_whole_word() {
            for (const typed of ["비디오", "비발디", "눈금", "색칠", "창원"]) {
                search.text = typed;
                compare(launcher.actions.length, 0, typed + " offers no unrelated action");
            }
            search.text = "창원";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "apps");
            search.text = "비";
            verify(launcher.actions.some(action => action.label === "날씨와 배경"));
            search.text = "날씨 정보";
            verify(launcher.actions.some(action => action.label === "날씨와 배경"), "longer keywords still match as a prefix");
        }
        function test_two_quick_launches_keep_both_recents() {
            colors.recentApps = ["org.kde.dolphin"];
            colors.editingOptions = {recentApps: ["org.kde.dolphin"], pinnedApps: []};
            // The first launch's write is still pending: the next one starts from it.
            launcher.launch(launcher.searchIndex.find(record => record.entry.id === "firefox").entry);
            launcher.launch(launcher.searchIndex.find(record => record.entry.id === "org.kde.kate").entry);
            compare(colors.editingOptions.recentApps.join(","), "org.kde.kate,firefox,org.kde.dolphin");
            compare(colors.recentApps.join(","), "org.kde.dolphin", "nothing saved yet");
            colors.editingOptions = null;
        }
        function test_two_quick_pins_keep_both_and_the_limit_counts_pending_pins() {
            colors.pinnedApps = [];
            colors.editingOptions = {recentApps: [], pinnedApps: []};
            const entry = id => launcher.searchIndex.find(record => record.entry.id === id).entry;
            launcher.togglePin(entry("firefox"));
            launcher.togglePin(entry("org.kde.kate"));
            compare(colors.editingOptions.pinnedApps.join(","), "firefox,org.kde.kate");
            compare(colors.pinnedApps.length, 0, "nothing saved yet");
            // Seven saved, an eighth on its way: the menu already says the dock is full.
            colors.pinnedApps = ["a", "b", "c", "d", "e", "f", "g"];
            colors.editingOptions = {recentApps: [], pinnedApps: ["a", "b", "c", "d", "e", "f", "g", "h"]};
            launcher.menuEntry = entry("firefox");
            const pin = findChild(launcher, "pinAppAction");
            compare(pin.enabled, false);
            compare(pin.text, "독이 가득 찼습니다 (8/8)");
            launcher.menuEntry = null;
            colors.editingOptions = null;
            colors.pinnedApps = [];
        }
        function test_pins_go_through_the_scene_and_ignore_case() {
            const entry = launcher.searchIndex.find(record => record.entry.id === "firefox").entry;
            colors.pinnedApps = ["FireFox"];
            verify(launcher.isPinned(entry), "the dock compares ids without case");
            let delegated = null;
            model.togglePinned = e => { delegated = e; };
            launcher.togglePin(entry);
            compare(delegated, entry, "the scene's pinning is used when it has one");
            compare(colors.pinnedApps.join(","), "FireFox");
            model.togglePinned = null;
            launcher.togglePin(entry);
            compare(colors.pinnedApps.length, 0, "fallback unpins the same app");
        }
        function test_calendar_action_only_when_the_page_opened() {
            search.text = "달력";
            model.refuse = true;
            model.calendarOpen = false;
            launcher.actions[0].run();
            compare(model.calendarOpen, false);
            model.refuse = false;
            launcher.actions[0].run();
            compare(model.calendarOpen, true);
            model.calendarOpen = false;
            search.text = "";
        }
    }
}
