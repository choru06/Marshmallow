// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: fixture
    width: 900
    height: 760
    // Stands in for the sheet around the launcher: an unhandled Esc closes it.
    Keys.onEscapePressed: model.page = ""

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
        property string appearanceMode: "light"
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
            property int started: 0
            function start(minutes) { started = minutes; }
            function startFocus(minutes) {}
        }
        property string customization: ""
        function openCustomization(section) { if (refuse) return false; customization = section; page = "appearance"; return true; }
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
            model.customization = "";
            model.captureReady = false;
            Quickshell.testLastLaunch = "";
            Quickshell.clipboardText = "";
            model.shellTimer.started = 0;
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
            compare(launcher.actions.length, 0, "a short prefix never offers a mode change");
            search.text = "dark";
            verify(launcher.actions.some(action => action.label === "어둡게 표시"), "the whole word still does");
            search.text = "타이머 10";
            compare(launcher.actions[0].label, "10분 타이머 시작");
            search.text = "눈";
            verify(launcher.actions.some(action => action.label === "날씨와 배경"), "a whole one-syllable word still matches");
        }
        function test_settings_search_is_navigation_only_and_supports_korean_initials() {
            search.text = "설정: ㄱㄹ";
            tryCompare(grid, "count", 0);
            compare(launcher.actions[0].label, "글꼴");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "appearance");
            compare(model.customization, "appearance");
            compare(Quickshell.testLastLaunch, "");
            model.page = "apps";
            search.text = "settings: backup";
            keyClick(Qt.Key_Return);
            compare(model.customization, "profiles");
            search.text = "설정: 캡처";
            compare(launcher.actions.length, 0);
            model.captureReady = true;
            verify(launcher.actions.length > 0);
            search.text = "설정: 10분";
            compare(launcher.actions.length, 0);
            compare(model.shellTimer.started, 0);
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
            function withApps(extra, body) {
            const original = DesktopEntries.applications;
            DesktopEntries.applications = {values: Array.from(original.values).concat(extra)};
            try { body(); } finally { DesktopEntries.applications = original; }
        }
        readonly property var desktopApps: [
            {id: "libreoffice-startcenter", name: "LibreOffice", genericName: "오피스", keywords: [], categories: ["Office"]},
            {id: "darktable", name: "darktable", genericName: "사진 현상", keywords: [], categories: ["Graphics"]},
            {id: "code", name: "Code", genericName: "코드 편집기", keywords: [], categories: ["Development"]},
            {id: "thunderbird", name: "Thunderbird", genericName: "메일", keywords: [], categories: ["Network"]},
            {id: "calibre", name: "calibre", genericName: "전자책", keywords: [], categories: ["Office"]},
            {id: "systemsettings", name: "시스템 설정", genericName: "설정", keywords: [], categories: ["Settings"]},
            {id: "org.kde.kcalc", name: "계산기", genericName: "", keywords: ["calculator"], categories: ["Utility"]}
        ]
        function test_short_app_prefixes_launch_apps_not_shell_actions_data() {
            return [
                {tag: "li", typed: "li", app: "libreoffice-startcenter"},
                {tag: "da", typed: "da", app: "darktable"},
                {tag: "co", typed: "co", app: "code"},
                {tag: "th", typed: "th", app: "thunderbird"},
                {tag: "ca", typed: "ca", app: "calibre"},
                {tag: "dar", typed: "dar", app: "darktable"},
                {tag: "cal", typed: "cal", app: "calibre"},
                {tag: "초성", typed: "ㄱㅅㄱ", app: "org.kde.kcalc"},
                {tag: "korean-ime", typed: "ㅊㅐㅇㄷ", app: "code"},
                {tag: "korean-ime-composed", typed: "소ㅕ", app: "thunderbird"}
            ];
        }
        function test_short_app_prefixes_launch_apps_not_shell_actions(data) {
            withApps(desktopApps, () => {
                colors.appearanceMode = "light";
                search.text = data.typed;
                tryVerify(() => grid.count > 0);
                compare(launcher.entries[0].id, data.app);
                compare(launcher.enterTarget, "app");
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                compare(Quickshell.testLastLaunch, data.app);
                compare(colors.appearanceMode, "light", "Enter never changes the theme");
                compare(model.shellTimer.started, 0, "Enter never starts a timer");
            });
        }
        function test_exact_commands_outrank_weaker_app_matches() {
            withApps(desktopApps, () => {
                // "시스템 설정" only contains the word; "설정" is the control center's own name.
                search.text = "설정";
                tryCompare(grid, "count", 1);
                compare(launcher.enterTarget, "action");
                // "dark" begins darktable's name, so the app keeps Enter there.
                search.text = "dark";
                compare(launcher.enterTarget, "app");
                compare(launcher.entries[0].id, "darktable");
                // A whole mode keyword with no app named like it changes the mode.
                colors.appearanceMode = "light";
                search.text = "어둡게";
                compare(launcher.enterTarget, "action");
                compare(launcher.actions[0].label, "어둡게 표시");
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                compare(colors.appearanceMode, "dark");
                colors.appearanceMode = "light";
            });
        }
        function test_navigation_prefixes_need_three_characters() {
            for (const typed of ["we", "ca", "me", "co"]) {
                search.text = typed;
                compare(launcher.actions.length, 0, typed);
            }
            search.text = "wea";
            verify(launcher.actions.some(action => action.label === "날씨와 배경"));
            compare(launcher.enterTarget, "action", "with no app, the guess still runs on Enter");
            search.text = "cal";
            verify(launcher.actions.some(action => action.label === "달력 보기"));
        }
        function test_timer_needs_explicit_syntax() {
            for (const typed of ["5", "10", "120"]) {
                search.text = typed;
                compare(launcher.actions.length, 0, "a bare number is not a timer: " + typed);
            }
            for (const typed of ["5분", "10m", "10 min", "타이머 10", "timer 10", "타이머10"]) {
                search.text = typed;
                verify(launcher.actions.length > 0, typed);
                compare(launcher.actions[0].exact, true, typed);
                verify(launcher.actions[0].label.endsWith("분 타이머 시작"), typed);
            }
            search.text = "10m";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.shellTimer.started, 10);
            compare(model.page, "");
        }
        function test_enter_target_is_marked_only_from_the_search_field() {
            withApps(desktopApps, () => {
                search.text = "li";
                tryVerify(() => grid.count > 0);
                search.forceActiveFocus(Qt.TabFocusReason);
                const tile = findChild(launcher, "appTile-0");
                tryVerify(() => launcher.showEnterTarget);
                // A tinted tile with a thin accent ring; no badge over the icon.
                compare(findChild(tile, "enterKeyCap"), null);
                compare(findChild(tile, "enterRing").visible, true);
                compare(findChild(tile, "enterRing").border.width, 2);
                compare(findChild(tile, "enterGlyph"), null, "app tiles carry no arrow");
                compare(tile.background.selected, true);
                search.text = "설정";
                tryVerify(() => findChild(launcher, "quickAction-0") !== null);
                const action = findChild(launcher, "quickAction-0");
                compare(findChild(action, "enterRing").visible, true);
                compare(findChild(action, "enterGlyph").visible, true, "rows end in a quiet arrow");
                compare(findChild(action, "enterGlyph").tone, launcher.theme.secondary);
                compare(findChild(findChild(launcher, "appTile-0"), "enterRing").visible, false);
                keyClick(Qt.Key_Down);
                verify(action.activeFocus);
                compare(findChild(action, "enterRing").visible, false, "focus elsewhere: Enter runs the focused row");
                compare(findChild(action, "enterGlyph").visible, false);
                keyClick(Qt.Key_Up);
            });
        }
        function test_escape_clears_then_closes() {
            search.text = "firefox";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(search.text, "");
            verify(search.activeFocus, "typing can continue at once");
            compare(model.page, "apps", "the first Esc only clears");
            keyClick(Qt.Key_Escape);
            compare(model.page, "", "Esc on an empty field closes the sheet");
        }
    }
}
