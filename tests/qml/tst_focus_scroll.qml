// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Controls
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 300
    property string panel: "widgets"
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var clock: clock
        property color panelColor: config.paper
        property string mood: "calm"
        property bool quiet: false
        property int noteCount: 0
        property string greeting: "좋은 저녁이에요"
        property bool calendarOpen: false
        function openPage(page) {}
    }
    QtObject {
        id: media
        property bool present: true
        property bool playing: true
        property string title: "오후의 음악"
        property string artist: "마시멜로"
        property bool canPrevious: true
        property bool canToggle: true
        property bool canNext: true
        function toggle() { playing = !playing; }
        function previous() {}
        function next() {}
    }
    Shell.FocusScrollView {
        id: widgetsScroll
        width: 300
        height: 240
        visible: root.panel === "widgets"
        Shell.WidgetBoard {
            id: board
            width: widgetsScroll.availableWidth
            shell: scene
            media: media
        }
    }
    Shell.FocusScrollView {
        id: appearanceScroll
        width: 300
        height: 240
        visible: root.panel === "appearance"
        Shell.AppearanceSettings {
            id: appearance
            width: appearanceScroll.availableWidth
            theme: config
            selectedSection: "profiles"
            onSelectedSectionChanged: appearanceScroll.scrollToTop()
        }
    }
    Shell.FocusScrollView {
        id: tallScroll
        width: 300
        height: 240
        visible: root.panel === "tall"
        Column {
            width: tallScroll.availableWidth
            Item { width: 1; height: 150 }
            TextArea { id: tallEditor; width: parent.width; height: 480; text: "큰 입력 영역" }
            Item { width: 1; height: 100 }
        }
    }

    Shell.FocusScrollView {
        id: transformedScroll
        width: 300
        height: 240
        visible: root.panel === "transformed"
        Item {
            width: transformedScroll.availableWidth
            implicitHeight: 620
            height: implicitHeight
            Button {
                id: transformedButton
                x: 10; y: 190
                width: 100; height: 40
                transformOrigin: Item.TopLeft
                scale: 2
                text: "확대된 버튼"
            }
        }
    }

    TestCase {
        name: "KeyboardFocusScrolling"
        when: windowShown
        function init() {
            root.panel = "widgets";
            countdown.cancel();
            media.playing = true;
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false, widgetEnabled: ["clock", "timer", "memo", "media"]}));
            widgetsScroll.height = 240;
            appearanceScroll.height = 240;
            appearance.selectedSection = "profiles";
            widgetsScroll.scrollToTop();
            appearanceScroll.scrollToTop();
            tallScroll.scrollToTop();
            transformedButton.scale = 2;
            transformedButton.rotation = 0;
            transformedScroll.scrollToTop();
            wait(30);
        }
        function visibleIn(item, viewport) {
            const point = item.mapToItem(viewport, 0, 0);
            return point.y >= -1 && point.y + item.height <= viewport.height + 1;
        }
        function tabTo(item) {
            for (let step = 0; step < 60 && !item.activeFocus; step++) {
                keyClick(Qt.Key_Tab);
                wait(0);
            }
            verify(item.activeFocus, "Tab reaches the intended control");
        }
        function test_tab_to_last_media_button_scrolls_widget_board() {
            findChild(board, "widgetSettings").forceActiveFocus(Qt.TabFocusReason);
            const toggle = findChild(board, "widgetMediaToggle");
            tabTo(toggle);
            tryVerify(() => visibleIn(toggle, widgetsScroll), 1000, "media action is visible in 300x240 viewport");
            verify(widgetsScroll.flickable.contentY > 0);
            keyClick(Qt.Key_Space);
            compare(media.playing, false);
        }
        function test_tab_to_profile_name_and_json_scrolls_settings() {
            root.panel = "appearance";
            wait(20);
            findChild(appearance, "preset_soft").forceActiveFocus(Qt.TabFocusReason);
            const name = findChild(appearance, "profileName");
            tabTo(name);
            tryVerify(() => visibleIn(name, appearanceScroll), 1000, "profile name is visible in 300x240 viewport");
            // Backup is a secondary level; open it before tabbing into the JSON editor.
            findChild(appearance, "presetSettings").backupOpen = true;
            const json = findChild(appearance, "customizationJson");
            tabTo(json);
            tryVerify(() => visibleIn(json, appearanceScroll), 1000, "JSON input is visible in 300x240 viewport");
            const writes = findChild(config, "settingsStore").writeCount;
            json.text = "{}";
            json.cursorPosition = json.length;
            keyClick(Qt.Key_Return, Qt.ControlModifier);
            compare(json.activeFocus, true, "scrolling never consumes the editor's key handling");
            compare(findChild(config, "settingsStore").writeCount, writes, "editor keys do not trigger an unrelated action");
        }
        function test_height_change_reveals_the_focused_widget_again() {
            const toggle = findChild(board, "widgetMediaToggle");
            toggle.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(toggle, widgetsScroll));
            widgetsScroll.height = 100;
            tryVerify(() => visibleIn(toggle, widgetsScroll), 1000, "rotation or resizing cannot strand the focused action");
            const flick = widgetsScroll.flickable;
            verify(flick.contentY >= flick.originY);
            verify(flick.contentY <= flick.originY + Math.max(0, flick.contentHeight - flick.height));
        }
        function test_tall_focus_target_aligns_top_and_reset_returns_to_start() {
            root.panel = "tall";
            wait(20);
            tallEditor.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => Math.abs(tallEditor.mapToItem(tallScroll, 0, 0).y - tallScroll.focusPadding) < 1);
            tallScroll.scrollToTop();
            compare(tallScroll.flickable.contentY, tallScroll.flickable.originY);
        }
        function test_transformed_focus_reveals_painted_bounds() {
            root.panel = "transformed";
            wait(20);
            transformedButton.forceActiveFocus(Qt.TabFocusReason);
            function fullyVisible() {
                const button = transformedButton;
                const corners = [button.mapToItem(transformedScroll, 0, 0),
                                 button.mapToItem(transformedScroll, button.width, 0),
                                 button.mapToItem(transformedScroll, 0, button.height),
                                 button.mapToItem(transformedScroll, button.width, button.height)];
                const ys = corners.map(point => point.y);
                return Math.min(...ys) >= -1 && Math.max(...ys) <= transformedScroll.height + 1;
            }
            verify(transformedScroll.flickable.contentHeight > transformedScroll.flickable.height);
            tryVerify(fullyVisible);
            verify(transformedScroll.flickable.contentY > transformedScroll.flickable.originY);
            transformedButton.scale = 3;
            tryVerify(fullyVisible);
            transformedButton.scale = 1;
            transformedButton.rotation = 60;
            tryVerify(fullyVisible);
        }
        function test_hidden_section_focus_does_not_override_scroll_to_top() {
            root.panel = "appearance";
            wait(20);
            const name = findChild(appearance, "profileName");
            name.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => visibleIn(name, appearanceScroll));
            verify(appearanceScroll.flickable.contentY > 0);
            appearance.selectedSection = "widgets";
            wait(30);
            compare(appearanceScroll.flickable.contentY, appearanceScroll.flickable.originY);
        }
    }
}
