// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 480
    height: 640

    // Only the palette/interaction contract is supplied. No process, settings
    // file, notification service or actual desktop is used by this tutorial.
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
        property bool tipsSeen: false
        property int seenWrites: 0
        function fontAxes(weight) { return {}; }
        function setOption(key, value) {
            if (key === "tipsSeen") seenWrites += 1;
            palette[key] = value;
        }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: model
        readonly property var theme: palette
        property bool standaloneMode: true
        property bool profileShortcuts: true
        property var profileKeymap: ({})
        property string requestedPage: ""
        property int requests: 0
        property int closes: 0
        function openPage(destination) {
            requestedPage = destination;
            requests += 1;
        }
        function closeSheet() { closes += 1; return true; }
    }
    Shell.Tips {
        id: guide
        width: 440
        height: 600
        stateModel: model
    }

    TestCase {
        name: "BeginnerGuide"
        when: windowShown

        function init() {
            guide.width = 440;
            guide.height = 600;
            model.standaloneMode = true;
            model.profileShortcuts = true;
            model.profileKeymap = ({});
            model.requestedPage = "";
            model.requests = 0;
            model.closes = 0;
            palette.tipsSeen = false;
            palette.seenWrites = 0;
            findChild(guide, "guideTipSearch").clear();
            const scroll = findChild(guide, "beginnerGuideScroll");
            scroll.contentY = 0;
            guide.forceActiveFocus();
            wait(20);
        }

        function test_buttons_open_the_four_real_pages() {
            for (const destination of ["apps", "appearance", "controls", "windows"]) {
                const button = findChild(guide, "guideOpen_" + destination);
                verify(button !== null);
                verify(button.enabled);
                verify(button.width >= 48 && button.height >= 48, "visible touch target");
                button.forceActiveFocus(Qt.TabFocusReason);
                wait(10);
                const before = model.requests;
                mouseClick(button);
                compare(model.requestedPage, destination);
                compare(model.requests, before + 1, "one click opens one page");
            }
        }

        function test_keyboard_reaches_and_activates_each_destination() {
            const destinations = ["apps", "appearance", "controls", "windows"];
            const first = findChild(guide, "guideOpen_apps");
            first.forceActiveFocus(Qt.TabFocusReason);
            for (let index = 0; index < destinations.length; index++) {
                const button = findChild(guide, "guideOpen_" + destinations[index]);
                tryCompare(button, "activeFocus", true);
                keyClick(Qt.Key_Return);
                compare(model.requestedPage, destinations[index]);
                compare(model.requests, index + 1);
                if (index < destinations.length - 1) keyClick(Qt.Key_Tab);
            }
        }

        function test_only_acting_on_the_guide_marks_it_seen() {
            wait(50);
            compare(palette.tipsSeen, false, "showing the guide is not reading it");
            const destination = findChild(guide, "guideOpen_controls");
            mouseClick(destination);
            compare(model.requestedPage, "controls");
            compare(palette.tipsSeen, true, "choosing a destination finishes the guide");
            mouseClick(destination);
            compare(palette.seenWrites, 1, "it is written once");
        }

        function test_done_button_marks_seen_and_closes_by_touch_and_keyboard() {
            const done = findChild(guide, "guideDone");
            verify(done !== null);
            verify(done.width >= 48 && done.height >= 48, "visible touch target");
            compare(done.text, "다 봤어요");
            done.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(palette.tipsSeen, true);
            compare(model.closes, 1, "the guide closes");
            compare(model.requests, 0, "without opening another page");
        }

        function test_narrow_screen_follows_keyboard_focus_without_horizontal_overflow() {
            guide.width = 300;
            guide.height = 220;
            wait(30);
            const actions = findChild(guide, "beginnerGuideActions");
            const scroll = findChild(guide, "beginnerGuideScroll");
            compare(actions.columns, 1);
            verify(scroll.contentHeight > scroll.height);
            compare(scroll.contentWidth, scroll.width);
            const last = findChild(guide, "guideOpen_windows");
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(function() {
                const point = last.mapToItem(scroll, 0, 0);
                return point.y >= 0 && point.y + last.height <= scroll.height;
            }, 1000, "focused action is inside the viewport");
            verify(scroll.contentY > 0);
            verify(last.width <= guide.width);
            keyClick(Qt.Key_Space);
            compare(model.requestedPage, "windows");
        }

        function test_shortcut_section_lists_the_everyday_keys() {
            const group = findChild(guide, "beginnerGuideShortcuts");
            verify(group !== null);
            const expected = [["Super+A", "앱 보관함"], ["Super+W", "열린 창"], ["Super+D", "앱 바"], ["Alt+Tab", "창 전환"], ["Super+Tab", "창 전환"],
                              ["Super+C", "제어 센터"], ["Super+N", "알림"], ["Super+I", "진행 중인 일"],
                              ["Super+Shift+S", "화면 캡처"], ["Super+L", "화면 잠금"],
                              ["Super+E", "파일 관리자"], ["Super+V", "클립보드 기록"]];
            for (const [key, label] of expected) {
                const entry = guide.shortcuts.find(item => item.label === label && item.keys.indexOf(key) >= 0);
                verify(entry !== undefined, key + " → " + label);
            }
            for (let index = 0; index < guide.shortcuts.length; index++) {
                const row = findChild(guide, "guideShortcut_" + index);
                verify(row !== null);
                verify(row.height >= 44, "a readable line");
                verify(row.Accessible.name.indexOf(guide.shortcuts[index].label) === 0);
            }
            // Narrow screens keep every key cap inside its line.
            guide.width = 300;
            wait(30);
            for (let index = 0; index < guide.shortcuts.length; index++) {
                const row = findChild(guide, "guideShortcut_" + index);
                const keys = findChild(row, "guideShortcutKeys");
                const right = keys.mapToItem(row, keys.width, 0).x;
                verify(right <= row.width - 16 + 0.5, "keys fit at 300 px");
            }
        }

        function test_generated_profile_custom_keymap_updates_the_guide() {
            model.profileKeymap = ({apps:"Super+Ctrl+K", controls:"Super+Ctrl+J"});
            tryVerify(() => guide.shownShortcuts.some(item => item.label === "앱 보관함" && item.keys.includes("Super+Ctrl+K")));
            verify(guide.shownShortcuts.some(item => item.label === "제어 센터" && item.keys.includes("Super+Ctrl+J")));
            verify(!guide.shownShortcuts.some(item => item.keys.includes("Super+A")));
            model.profileShortcuts = false;
            tryVerify(() => guide.shownShortcuts.some(item => item.label === "앱 보관함" && item.keys.includes("Super")));
            verify(!guide.shownShortcuts.some(item => item.keys.includes("Super+Ctrl+K")));
        }

        function test_new_shortcuts_require_the_updated_generated_profile() {
            const hasNew = () => guide.shownShortcuts.some(item =>
                item.keys.includes("Super+E") || item.keys.includes("Super+V"));
            verify(hasNew());
            model.profileShortcuts = false;
            tryVerify(() => !hasNew());
            model.profileShortcuts = true;
            tryVerify(hasNew);
            model.standaloneMode = false;
            tryVerify(() => !hasNew());
        }

        function test_guide_uses_the_everyday_names() {
            const names = guide.tips.map(tip => tip[1]);
            verify(names.indexOf("진행 중인 일") >= 0);
            verify(names.indexOf("앱 바") >= 0);
            verify(names.indexOf("아일랜드") < 0);
        }

        function visibleTipTitles() {
            const titles = [];
            for (let index = 0; index < guide.shownTips.length; index++) {
                const row = findChild(guide, "guideTip_" + index);
                verify(row !== null);
                if (row.visible) titles.push(row.modelData[1]);
            }
            return titles;
        }

        function test_tip_search_shows_tips_containing_every_word() {
            const field = findChild(guide, "guideTipSearch");
            verify(field !== null);
            compare(field.Accessible.name, "도움말 검색");
            verify(field.height >= 48, "visible touch target");
            compare(guide.shownTips.length, guide.tips.length, "blank search shows every tip");
            field.forceActiveFocus(Qt.TabFocusReason);
            keyClick("a"); keyClick(Qt.Key_Backspace);
            field.text = "알림 팝업";
            tryCompare(guide.shownTips, "length", 1);
            compare(visibleTipTitles(), ["알림"]);
            field.text = "팝업 알림";
            compare(guide.shownTips.length, 1, "word order does not matter");
            field.text = "DELETE";
            verify(guide.shownTips.some(tip => tip[1] === "키보드로 알림 지우기"), "case is ignored");
            field.text = "알림".normalize("NFD");
            verify(guide.shownTips.some(tip => tip[1] === "알림"), "decomposed Hangul still matches");
            const result = findChild(guide, "guideTipResult");
            field.text = "알림 팝업";
            verify(result.visible);
            compare(result.text, "도움말 1개를 찾았습니다.");
            compare(result.Accessible.role, Accessible.AlertMessage);
            compare(field.Accessible.description, result.text, "the field announces the count");
            verify(findChild(guide, "guideTipSearchClear").visible);
            verify(!findChild(guide, "guideTipEmptyClear").visible);
        }

        function test_no_result_offers_clear_and_escape_clears_search() {
            const field = findChild(guide, "guideTipSearch");
            field.forceActiveFocus(Qt.TabFocusReason);
            field.text = "알림 손잡이";
            compare(guide.shownTips.length, 0);
            verify(!findChild(guide, "guideTips").visible, "an empty card is hidden");
            const result = findChild(guide, "guideTipResult");
            compare(result.text, "찾는 도움말이 없습니다. 다른 낱말로 찾아 보세요.");
            const clear = findChild(guide, "guideTipEmptyClear");
            verify(clear.visible);
            verify(clear.width >= 48 && clear.height >= 48, "visible touch target");
            mouseClick(clear);
            compare(field.text, "");
            verify(field.activeFocus, "focus returns to the search field");
            compare(guide.shownTips.length, guide.tips.length);
            verify(!clear.visible && !result.visible);

            field.text = "없는도움말";
            keyClick(Qt.Key_Escape);
            compare(field.text, "", "Esc clears the search");
            compare(model.closes, 0, "and does not close the guide");
            verify(findChild(guide, "guideTips").visible);
        }

        function test_long_korean_tips_wrap_on_a_narrow_screen() {
            guide.width = 300;
            wait(30);
            const field = findChild(guide, "guideTipSearch");
            field.text = "최근 파일";
            tryCompare(guide.shownTips, "length", 1);
            const row = findChild(guide, "guideTip_0");
            const body = findChild(row, "guideTipBody");
            tryVerify(() => body.width > 0 && body.lineCount > 1, 1000,
                      "a long sentence wraps");
            const right = body.mapToItem(row, body.width, 0).x;
            verify(right <= row.width - 16 + 0.5, "body stays inside its card");
            verify(body.contentWidth <= body.width + 0.5);
            const scroll = findChild(guide, "beginnerGuideScroll");
            compare(scroll.contentWidth, scroll.width);
        }

        function test_recent_file_tip_is_only_offered_where_it_works() {
            const hasRecent = () => guide.tips.some(tip => tip[1] === "최근 파일");
            verify(hasRecent());
            model.standaloneMode = false;
            tryVerify(() => !hasRecent());
            model.standaloneMode = true;
            tryVerify(hasRecent);
        }
    }
}
