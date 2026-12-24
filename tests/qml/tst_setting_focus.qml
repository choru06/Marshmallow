// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "../../companion-shell" as Shell

// A settings search result, from the real launcher through the real sheet to
// the real control it names. Focusing must never operate that control.
Item {
    id: root
    width: 1000
    height: 640
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    Shell.MediaState { id: sharedMedia }
    Shell.SessionExtras { id: sharedExtras }
    Shell.RecordingState { id: sharedRecording; allowed: true }
    QtObject { id: clock; property date date: new Date(2026, 11, 5, 18, 30) }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var shellMedia: sharedMedia
        property var clock: clock
        property var device: null
        property var deviceState: null
        property var liveVolume: null
        property var modules: []
        property var sessionActions: []
        property bool standaloneMode: false
        readonly property string profileBackend: standaloneMode ? Quickshell.env("MARSHMALLOW_COMPOSITOR") : ""
        property var idleInhibit: null
        property var sessionExtras: null
        property var recordingTool: null
        property var audioState: null
        property bool screenIdleReady: false
        property var standaloneDisplays: []
        property var standaloneScreens: []
        property var targetScreen: ({name: "DP-1"})
        property rect outputRect: Qt.rect(0, 0, 1000, 640)
        property var notify: null
        property var notificationState: null
        property bool quiet: false
        property bool calendarOpen: false
        property bool captureReady: false
        property bool pairingVerified: false
        property bool pairingRequested: false
        property bool notificationBusy: false
        property bool blurAvailable: false
        property color panelColor: config.paper
        property string initialQuery: ""
        property string actionMessage: ""
        property string deviceMessage: ""
        property string appearanceSection: "appearance"
        property string pendingSettingTarget: ""
        property string page: "apps"
        property string displayedPage: "apps"
        property var actions: []
        property var trackLaunch: null
        property var launchPinned: null
        property var togglePinned: null
        property var runningIds: []
        property var taskMonitor: null
        property bool standaloneMonitor: false
        onPageChanged: {
            pendingSettingTarget = "";
            if (page !== "") displayedPage = page;
        }
        // The same contract as ScreenShell.
        function openPage(name) { page = name; return true; }
        function openCustomization(section, target) { appearanceSection = section; openPage("appearance"); focusSetting(target); return true; }
        function focusSetting(target) { pendingSettingTarget = page === "" ? "" : String(target || ""); }
        function runAction(action, value) { actions = actions.concat([action]); }
        function openModule(name) {}
        property string notice: ""
        function showNotice(message) { notice = message; }
    }
    Shell.Surface { id: surface; anchors.fill: parent; stateModel: scene }

    TestCase {
        name: "SettingFocus"
        when: windowShown
        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false}));
            scene.page = "";
            scene.device = null;
            scene.standaloneMode = false;
            Quickshell.testCompositor = "";
            scene.sessionExtras = null;
            scene.recordingTool = null;
            scene.appearanceSection = "appearance";
            scene.openPage("apps");
            scene.actions = [];
            scene.notice = "";
            wait(50);
        }
        function choose(query) {
            const search = findChild(surface, "appSearch");
            verify(search !== null);
            search.forceActiveFocus(Qt.TabFocusReason);
            search.text = query;
            wait(50);
            keyClick(Qt.Key_Return);
        }
        function focused(name) {
            let item = surface.Window.window.activeFocusItem;
            while (item && item.objectName !== name) item = item.parent;
            return !!item;
        }
        function test_compact_header_keeps_quick_actions_in_view() {
            scene.standaloneMode = true;
            scene.sessionActions = ["lock", "suspend", "logout"];
            scene.device = {wifi: {enabled: true, name: "우리 집 Wi-Fi"}, bluetooth: {enabled: true},
                            brightness: 65, sound: {value: 34, muted: false}, mic: {available: true, value: 47},
                            dnd: {enabled: false}};
            config.tipsSeen = true;
            try {
                root.width = 390;
                root.height = 800;
                scene.openPage("controls");
                const scroll = findChild(surface, "controlsScroller");
                const title = findChild(surface, "sheetTitle");
                const date = findChild(surface, "controlsDateHighlight");
                tryVerify(() => scroll.height > 0 && scroll.contentHeight <= scroll.height);
                verify(date.mapToItem(title, 0, 0).x >= title.implicitWidth);
                mouseClick(date);
                tryCompare(scene, "calendarOpen", true);
                waitForRendering(surface);
                root.width = 280;
                tryVerify(() => date.mapToItem(title, 0, 0).y >= title.height);
                waitForRendering(surface);
                mouseClick(date);
                tryCompare(scene, "calendarOpen", false);
            } finally {
                scene.calendarOpen = false;
                scene.sessionActions = [];
                root.width = 1000;
                root.height = 640;
            }
        }
        function test_standalone_settings_entry_data() {
            return [{tag: "korean", query: "설정"}, {tag: "english", query: " Settings "},
                    {tag: "browse", query: ""}];
        }
        function test_standalone_settings_entry(data) {
            scene.standaloneMode = true;
            if (data.query) choose(data.query);
            else {
                const button = findChild(surface, "openLauncherSettings");
                verify(button && button.visible && button.width >= 48 && button.height >= 48);
                mouseClick(button);
            }
            tryCompare(scene, "page", "settings");
            tryCompare(surface, "pageReady", true);
            compare(findChild(surface, "sheetTitle").text, "설정");
            const loader = findChild(surface, "sheetPage");
            verify(loader.item.settingsMode);
            compare(scene.actions.length, 0);
            keyClick(Qt.Key_Escape);
            tryCompare(scene, "page", "controls");
            tryCompare(surface, "pageReady", true);
            verify(loader.item.compactMode && !loader.item.settingsMode);
            const settings = findChild(loader.item, "openSettings");
            verify(settings && settings.visible && settings.height >= 48);
            settings.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(scene, "page", "settings");
            keyClick(Qt.Key_Back);
            tryCompare(scene, "page", "controls");
            tryVerify(() => focused("openSettings"));
            keyClick(Qt.Key_Escape);
            tryCompare(scene, "page", "");
        }
        function test_settings_appearance_returns_to_its_own_origin() {
            scene.standaloneMode = true;
            choose("설정");
            compare(scene.page, "settings");
            const appearance = findChild(surface, "settingsAppearance");
            verify(appearance && appearance.visible);
            appearance.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(scene, "page", "appearance");
            keyClick(Qt.Key_Escape);
            tryCompare(scene, "page", "settings");
            tryVerify(() => focused("settingsAppearance"));
        }
        function test_standalone_settings_links_data() {
            return [{tag: "mouse", query: "설정: 마우스", target: "pointerSettingsToggle"},
                    {tag: "touchpad", query: "설정: 터치패드", target: "pointerSettingsToggle"},
                    {tag: "backup", query: "설정: 파일 백업", target: "fileBackupToggle"},
                    {tag: "disk", query: "설정: 공간 부족", target: "diskSpaceToggle"},
                    {tag: "disk-en", query: "settings: low disk space", target: "diskSpaceToggle"},
                    {tag: "health", query: "설정: 디스크 상태", target: "diskHealthToggle"},
                    {tag: "health-en", query: "settings: SMART", target: "diskHealthToggle"},
                    {tag: "updates", query: "settings: system updates", target: "systemUpdatesToggle"},
                    {tag: "accounts", query: "설정: 암호 변경", target: "accountsToggle"},
                    {tag: "keyring", query: "settings: keyring", target: "keyringToggle"}];
        }
        function test_standalone_settings_links(data) {
            Quickshell.testCompositor = "marshmallow";
            scene.standaloneMode = true;
            choose(data.query);
            compare(scene.page, "settings");
            tryVerify(() => focused(data.target));
            const page = findChild(surface, "sheetPage").item;
            if (data.target === "fileBackupToggle") {
                verify(!page.fileBackupExpanded);
                verify(!findChild(page, "fileBackupRequest")?.running, "a search must not query the timer");
            }
            if (data.target === "diskSpaceToggle") {
                verify(!page.diskSpaceExpanded);
                verify(!findChild(page, "diskSpaceRequest"), "search must not load the disk helper");
            }
            verify(!page.diskHealthExpanded && !findChild(page, "diskHealthRequest"),
                   "searching or focusing settings must not load the health helper");
            verify(!page.pointerSettingsExpanded && !page.systemUpdatesExpanded);
            verify(!page.accountsExpanded && !findChild(page, "accountsRequest")
                   && !page.keyringExpanded && !findChild(page, "keyringRequest"),
                   "searching settings must not read accounts or the keyring");
            compare(scene.pendingSettingTarget, "");
            compare(scene.actions.length, 0);
        }
        function test_display_search_opens_the_device_section() {
            scene.standaloneMode = true;
            choose("설정: 디스플레이");
            compare(scene.page, "settings");
            tryVerify(() => focused("displaySettingsHeading"));
            compare(scene.actions.length, 0);
        }
        function test_standalone_waits_for_wifi_in_settings() {
            scene.standaloneMode = true;
            choose("settings: wifi");
            compare(scene.page, "settings");
            compare(scene.pendingSettingTarget, "wifiToggle");
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}};
            tryVerify(() => focused("wifiToggle"));
            compare(scene.pendingSettingTarget, "");
            compare(scene.actions.length, 0);
        }
        function test_font_choice_is_focused_in_view() {
            const before = config.fontChoice;
            choose("설정: 글꼴");
            compare(scene.page, "appearance");
            tryVerify(() => focused("fontChoice"));
            compare(scene.pendingSettingTarget, "");
            const item = surface.Window.window.activeFocusItem;
            tryVerify(() => {
                const y = item.mapToItem(root, 0, 0).y;
                return y >= 0 && y + item.height <= root.height;
            });
            compare(config.fontChoice, before);
        }
        function test_accessibility_settings_are_focused_without_writes_data() {
            return [{tag:"reach", query:"한 손 조작", control:"reachHandSelector", section:"behavior", key:"reachHand"},
                    {tag:"contrast", query:"고대비", control:"highContrastToggle", section:"behavior", key:"highContrast"},
                    {tag:"transparency", query:"설정: 투명도 줄이기", control:"reduceTransparencyToggle", section:"behavior", key:"reduceTransparency"},
                    {tag:"text", query:"설정: 글자 크기", control:"textScaleSelector", section:"appearance", key:"textScale"},
                    {tag:"motion-disabled", query:"움직임 줄이기", control:"animationsToggle", section:"behavior", key:"reducedMotion"}];
        }
        function test_accessibility_settings_are_focused_without_writes(data) {
            const before = config[data.key];
            choose(data.query);
            compare(scene.page, "appearance");
            compare(scene.appearanceSection, data.section);
            tryVerify(() => focused(data.control));
            compare(scene.pendingSettingTarget, "");
            compare(config[data.key], before);
            compare(config.animationsEnabled, false);
            compare(config.pendingOptions, null);
            compare(scene.actions.length, 0);
        }
        function test_accessibility_hub_opens_existing_behavior_section() {
            choose("접근성");
            compare(scene.page, "appearance");
            compare(scene.appearanceSection, "behavior");
            tryVerify(() => findChild(surface,"highContrastToggle").visible);
            compare(config.pendingOptions, null);
        }
        function test_backup_search_focuses_the_closed_sections_button() {
            choose("설정: 백업");
            tryVerify(() => focused("backupToggle"));
            compare(findChild(surface, "backupSection").visible, false, "nothing is opened");
        }
        function test_controls_wait_for_the_device_and_are_not_operated_data() {
            return [{tag: "wifi", query: "설정: 와이파이", control: "wifiToggle"},
                    {tag: "bluetooth", query: "설정: 블루투스", control: "bluetoothToggle"},
                    {tag: "volume", query: "설정: 음량", control: "volumeSlider"}];
        }
        function test_controls_wait_for_the_device_and_are_not_operated(data) {
            choose(data.query);
            compare(scene.page, "controls");
            wait(250);
            compare(scene.pendingSettingTarget, data.control, "still waiting for the device");
            scene.device = {wifi: {enabled: true, name: "", state: "disconnected"}, bluetooth: {enabled: true},
                            sound: {value: 40, muted: false}};
            tryVerify(() => focused(data.control));
            compare(scene.pendingSettingTarget, "");
            compare(scene.actions.length, 0);
        }
        function test_everyday_settings_focus_existing_controls_without_starting_operations_data() {
            return [
                {tag:"recording",query:"화면 녹화",control:"screenRecordingToggle"},
                {tag:"clipboard",query:"클립보드 기록",control:"clipboardRecordingToggle"},
                {tag:"timer",query:"타이머 설정",control:"timerStartToggle"},
                {tag:"input-test",query:"키보드 테스트",control:"inputCheckToggle"},
                {tag:"keep-awake",query:"화면 켜 두기",control:"keepAwake-15"},
                {tag:"output",query:"소리 출력",control:"audioOutputPicker"},
                {tag:"app-volume",query:"앱별 음량",control:"audioDevicesToggle"}
            ];
        }
        function test_everyday_settings_focus_existing_controls_without_starting_operations(data) {
            scene.standaloneMode = true;
            scene.sessionExtras = sharedExtras;
            scene.recordingTool = sharedRecording;
            scene.device = {sound:{value:40,muted:false}};
            choose("설정: " + data.query);
            compare(scene.page,"settings");
            tryVerify(() => focused(data.control));
            compare(scene.pendingSettingTarget,"");
            verify(!sharedExtras.recording);
            verify(!sharedExtras.awakeRequested);
            verify(!sharedRecording.busy);
            verify(!countdown.running && !countdown.paused);
            compare(scene.actions.length,0);
        }
        function test_a_missing_control_is_given_up_and_closing_drops_the_request() {
            scene.openPage("controls");
            scene.focusSetting("brightnessSlider");
            tryCompare(scene, "pendingSettingTarget", "", 5000);
            verify(scene.notice.includes("해당 설정"));
            scene.notice = "";
            scene.focusSetting("brightnessSlider");
            scene.page = "";
            compare(scene.pendingSettingTarget, "");
            wait(150);
            compare(scene.notice, "");
        }
    }
}
