// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
import "shell/MediaPrivacyLogic.js" as Logic

Item {
    id: root
    width: 480
    height: 360
    TestTheme { id: theme }
    Shell.PrivacyIndicator {
        id: indicator
        x: 200
        width: implicitWidth
        height: implicitHeight
        theme: theme
    }
    TestCase {
        name: "PrivacyIndicator"
        when: windowShown
        readonly property var meeting: Logic.entries([{app: "Zoom", pid: 1}], [{app: "Zoom", pid: 1}], [])

        function chip() { return findChild(indicator, "privacyIndicatorChip"); }
        function init() {
            failOnWarning(/.*/);
            theme.animationsEnabled = false;
            theme.reducedMotion = false;
            indicator.unknownNote = "";
            indicator.entries = [];
            indicator.expanded = false;
            root.forceActiveFocus(Qt.OtherFocusReason);
        }

        function test_hidden_until_something_is_in_use() {
            compare(indicator.visible, false);
            indicator.entries = meeting;
            compare(indicator.visible, true);
            const button = chip();
            verify(button.width >= 48);
            compare(button.height, 48);
            compare(findChild(indicator, "privacyGlyph-microphone").visible, true);
            compare(findChild(indicator, "privacyGlyph-camera").visible, true);
            compare(findChild(indicator, "privacyGlyph-screen").visible, false);
            compare(button.Accessible.name, "마이크·카메라 사용 중, 앱 목록 열기");
        }

        function test_keyboard_opens_walks_and_closes_the_list() {
            indicator.entries = meeting;
            const button = chip();
            button.forceActiveFocus(Qt.TabFocusReason);
            verify(button.activeFocus);
            verify(button.visualFocus);
            keyClick(Qt.Key_Return);
            compare(indicator.expanded, true);
            compare(findChild(indicator, "privacyIndicatorList").visible, true);
            compare(button.Accessible.name, "마이크·카메라 사용 중, 앱 목록 닫기");
            const mic = findChild(indicator, "privacyRow-microphone");
            const camera = findChild(indicator, "privacyRow-camera");
            verify(mic !== null && camera !== null);
            compare(mic.Accessible.name, "마이크 · Zoom");
            compare(camera.Accessible.name, "카메라 · Zoom");
            verify(mic.height >= 48);
            keyClick(Qt.Key_Down);
            verify(mic.activeFocus);
            keyClick(Qt.Key_Down);
            verify(camera.activeFocus);
            keyClick(Qt.Key_Up);
            verify(mic.activeFocus);
            keyClick(Qt.Key_Escape);
            compare(indicator.expanded, false);
            verify(button.activeFocus);
            keyClick(Qt.Key_Space);
            compare(indicator.expanded, true);
            keyClick(Qt.Key_Tab);
            // The list rows are made anew each time it opens.
            verify(findChild(indicator, "privacyRow-microphone").activeFocus, "Tab reaches the first app");
            keyClick(Qt.Key_Escape);
            compare(indicator.expanded, false);
        }

        function test_tap_toggles_and_an_ended_use_closes_the_list() {
            indicator.entries = meeting;
            mouseClick(chip());
            compare(indicator.expanded, true);
            mouseClick(chip());
            compare(indicator.expanded, false);
            mouseClick(chip());
            compare(indicator.expanded, true);
            indicator.entries = [];
            compare(indicator.expanded, false);
            compare(indicator.visible, false);
        }

        function test_unobservable_sources_are_said_so() {
            indicator.entries = Logic.entries([{app: null, pid: null}], [], []);
            indicator.unknownNote = Logic.unknownNote(false, null);
            indicator.expanded = true;
            const note = findChild(indicator, "privacyUnknownNote");
            compare(note.visible, true);
            compare(note.Accessible.name, "카메라와 화면 공유는 이 세션에서 확인할 수 없습니다");
            compare(findChild(indicator, "privacyRow-microphone").Accessible.name, "마이크 · 확인할 수 없는 앱");
        }

        function test_arrival_pulse_respects_reduced_motion() {
            theme.animationsEnabled = true;
            theme.reducedMotion = true;
            indicator.entries = meeting;
            compare(indicator.pulsing, false);
            compare(findChild(indicator, "privacyIndicatorPill").scale, 1);
            indicator.entries = [];
            theme.reducedMotion = false;
            indicator.entries = meeting;
            compare(indicator.pulsing, true);
            theme.reducedMotion = true;
            compare(indicator.pulsing, false);
            compare(findChild(indicator, "privacyIndicatorPill").scale, 1);
        }
    }
}
