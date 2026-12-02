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
        function fontAxes(weight) { return {}; }
        function duration(ms) { return 0; }
    }
    QtObject {
        id: model
        readonly property var theme: palette
        property string requestedPage: ""
        property int requests: 0
        function openPage(destination) {
            requestedPage = destination;
            requests += 1;
        }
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
            model.requestedPage = "";
            model.requests = 0;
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

    }
}
