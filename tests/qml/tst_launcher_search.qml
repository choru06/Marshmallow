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
        property bool styleApps: false
        property string flavour: "Strawberry"
        property var flavours: ["Strawberry"]
        property var lightPalettes: ({Strawberry: {name: "딸기우유"}})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
        function setOption(key, value) { colors[key] = value; }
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
        function openPage(page) { model.page = page; }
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
    }
}
