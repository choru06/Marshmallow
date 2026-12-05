// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 420
    height: 780
    Shell.Config { id: config }
    Shell.TimerState { id: countdown; theme: config }
    Shell.MediaState { id: sharedMedia }
    Standalone.IdleInhibitState { id: idleLease; executable:"fixture-daemon" }
    QtObject { id: clock; property date date: new Date(2026, 11, 2, 18, 30) }
    QtObject {
        id: scene
        property var theme: config
        property var shellTimer: countdown
        property var shellMedia: sharedMedia
        property var clock: clock
        property var device: null
        property var liveVolume: null
        property var modules: []
        property var sessionActions: []
        property bool standaloneMode: false
        property var idleInhibit: null
        property bool screenIdleReady: false
        property var standaloneDisplays: []
        property var standaloneScreens: []
        property var targetScreen: ({name:"DP-1"})
        property var notify: null
        property bool quiet: false
        property bool calendarOpen: false
        property bool captureReady: false
        property bool pairingVerified: false
        property bool pairingRequested: false
        property bool notificationBusy: false
        property string page: "controls"
        property string actionMessage: ""
        property var actions: []
        function openPage(name) { page = name; }
        function openNotifications() {}
        function showDockFromControls(keyboard) { runAction("dock", keyboard); }
        function captureScreen() {}
        function openModule(name) { runAction("settings", name); }
        function runAction(action, value) { actions = actions.concat([{action: action, value: value}]); }
    }
    QtObject {
        id: pipewire
        property int percent: 30
        property bool muted: false
        property bool micAvailable: sourceReady
        property bool micMuted: false
        property bool sourceReady: false
        property bool sinkReady: false
        property var outputs: []
        property var defaultSink: null
        function toggleMic() { micMuted = !micMuted; }
        function selectSink(id) { defaultSink = id; }
    }
    Shell.Controls {
        id: controls
        width: 300
        height: 740
        stateModel: scene
    }
    TestCase {
        name: "ControlCenterActions"
        when: windowShown
        function init() {
            countdown.cancel();
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({focusMinutes: 40, breakMinutes: 7, animationsEnabled: false}));
            countdown.standaloneMode = false;
            controls.height = 740;
            controls.width = 300;
            controls.visible = true;
            scene.calendarOpen = false;
            scene.captureReady = false;
            scene.pairingVerified = false;
            scene.pairingRequested = false;
            scene.modules = [];
            scene.sessionActions = [];
            scene.standaloneMode = false;
            scene.idleInhibit = null;
            scene.screenIdleReady=false;
            idleLease.screenAvailable=false;
            const idleWorker=findChild(idleLease,"idleInhibitWorker");
            idleWorker.running=false;
            idleLease.finish(idleLease.ticket);
            scene.standaloneDisplays = [];
            scene.standaloneScreens = [];
            controls.logoutConfirmation = false;
            controls.suspendConfirmation = false;
            controls.diagnosticsExpanded = false;
            controls.diagnosticRows = [];
            controls.diagnosticMessage = "";
            scene.notify = null;
            scene.page = "controls";
            scene.actionMessage = "";
            scene.device = null;
            scene.liveVolume = null;
            pipewire.percent = 30;
            pipewire.muted = false;
            pipewire.micMuted = false;
            pipewire.sourceReady = false;
            pipewire.sinkReady = false;
            pipewire.outputs = [];
            pipewire.defaultSink = null;
            scene.actions = [];
            wait(20);
        }
        function cleanup() { countdown.cancel(); }
        function button(name) {
            const item = findChild(controls, name);
            verify(item !== null, name + " exists");
            verify(item.width >= 48 && item.height >= 48, name + " touch target");
            return item;
        }
        function activate(name) {
            const item = button(name);
            item.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            keyClick(Qt.Key_Space);
            return item;
        }
        function test_standalone_focus_owns_quiet_even_without_plasma_preference() {
            scene.standaloneMode=true;
            countdown.standaloneMode=true;
            config.applyOptions(config.normalized({shellNotifications:false,doNotDisturb:false,animationsEnabled:false}));
            verify(!config.shellNotifications);
            verify(countdown.startFocus(5));
            verify(countdown.quietOwned);
            countdown.cancel();
            verify(!countdown.quietOwned);
            verify(!countdown.active);
        }
        function test_configured_focus_pause_resume_cancel() {
            activate("focusStart");
            compare(countdown.running, true);
            compare(countdown.focus, true);
            compare(countdown.total, 2400);
            compare(findChild(controls, "timerHeading").text, "집중 · 40:00", "same clock format as the island");
            compare(controls.clock(299), "04:59");
            compare(controls.clock(3723), "1:02:03");
            activate("timerPause");
            compare(countdown.paused, true);
            activate("timerPause");
            compare(countdown.running, true);
            activate("timerCancel");
            compare(countdown.active, false);
            compare(countdown.finished, false);
        }
        function test_completion_confirmation_and_configured_break() {
            countdown.startFocus(5);
            countdown.tick(countdown.endsAt);
            wait(20);
            verify(button("timerCancel").visible);
            activate("timerCancel");
            compare(countdown.finished, false);
            activate("breakStart");
            compare(countdown.running, true);
            compare(countdown.focus, false);
            compare(countdown.total, 420);
        }
        function test_flow_keeps_buttons_inside_narrow_sheet() {
            for (const state of ["idle", "running", "finished"]) {
                if (state === "running") countdown.startFocus(5);
                else if (state === "finished") countdown.tick(countdown.endsAt);
                wait(20);
                for (const name of ["focusStart", "breakStart", "timerPause", "timerCancel"]) {
                    const item = button(name);
                    if (!item.visible) continue;
                    const point = item.mapToItem(controls, 0, 0);
                    verify(point.x >= 0 && point.x + item.width <= controls.width + 1,
                           name + " fits the 300px sheet");
                }
            }
        }
        function test_keyboard_focus_scrolls_short_sheet_to_the_action() {
            controls.height = 100;
            countdown.startFocus(5);
            wait(20);
            const cancel = button("timerCancel");
            cancel.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const point = cancel.mapToItem(controls, cancel.width / 2, cancel.height / 2);
            verify(point.y >= 0 && point.y <= controls.height, "focused timer action is scrolled into view");
            keyClick(Qt.Key_Space);
            compare(countdown.active, false);
        }
        function test_calendar_navigation_and_today_use_the_shared_component() {
            scene.calendarOpen = true;
            tryVerify(() => findChild(controls, "controlCalendar") !== null);
            const calendar = findChild(controls, "controlCalendar");
            compare(calendar.month, 11);
            activate("calendarNext");
            compare(calendar.month, 0);
            compare(calendar.year, 2027);
            activate("calendarToday");
            compare(calendar.month, 11);
            compare(calendar.selectedDate.getDate(), 2);
        }
        function test_tasks_can_open_when_desktop_widgets_are_disabled() {
            config.desktopWidget = false;
            activate("openTasks");
            compare(scene.page, "tasks");
        }
        function test_media_card_receives_the_screens_selected_player_state() {
            const loader = findChild(controls, "controlMediaLoader");
            tryVerify(() => loader !== null && loader.item !== null);
            compare(loader.item.media, sharedMedia);
        }
        function test_first_use_entry_opens_help_and_the_regular_entry_remains_available() {
            const welcome = findChild(controls, "beginnerWelcome");
            verify(welcome.visible);
            activate("beginnerOpenTips");
            compare(scene.page, "tips");
            config.tipsSeen = true;
            tryCompare(welcome, "visible", false);
            scene.page = "controls";
            activate("openTips");
            compare(scene.page, "tips", "help remains available after onboarding");
        }
        function test_system_settings_shortcuts_have_visible_names_and_fit_narrow_layouts() {
            scene.modules = ["kcm_kscreen", "kcm_networkmanagement", "kcm_pulseaudio", "kcm_bluetooth"];
            for (const width of [300, 240]) {
                controls.width = width;
                wait(30);
                for (const module of scene.modules) {
                    const item = button(module);
                    verify(item.visible);
                    verify(item.text.length > 0, "setting has a visible name, not only an icon");
                    verify(item.label.indexOf(item.text) >= 0, "spoken name matches the visible label");
                    const position = item.mapToItem(controls, 0, 0);
                    verify(position.x >= 0 && position.x + item.width <= controls.width + 1,
                           module + " fits the sheet");
                }
            }
            scene.modules = ["kcm_kscreen"];
            wait(20);
            verify(button("kcm_kscreen").visible);
            verify(!findChild(controls, "kcm_networkmanagement").visible,
                   "unavailable system modules are not offered");
        }
        function test_radio_power_and_drawers_have_separate_targets() {
            scene.device = {wifi: {enabled: false, blocked: true}, bluetooth: {enabled: true}};
            scene.modules = ["kcm_networkmanagement", "kcm_bluetooth"];
            wait(20);
            const wifi = button("wifiToggle");
            const bluetooth = button("bluetoothToggle");
            const wifiSettings = button("wifiSettings");
            const bluetoothSettings = button("bluetoothSettings");
            compare(wifi.status, "무선 차단됨");
            compare(wifiSettings.label, "저장된 Wi-Fi");
            compare(bluetoothSettings.label, "페어링된 블루투스 기기");
            for (const width of [240, 300, 360, 392]) {
                controls.width = width;
                wait(20);
                for (const [power, settings] of [[wifi, wifiSettings], [bluetooth, bluetoothSettings]]) {
                    verify(settings.x >= power.x + power.width, "the actions do not overlap");
                    verify(settings.width >= 48 && settings.height >= 48);
                    verify(settings.mapToItem(controls, settings.width, 0).x <= width);
                }
            }
            mouseClick(wifi);
            compare(scene.actions[0], {action: "wifi", value: "on"});
            wifi.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Tab);
            verify(wifiSettings.activeFocus, "the drawer chevron follows the toggle in the Tab order");
            keyClick(Qt.Key_Return);
            compare(scene.actions[1], {action: "wifi-list", value: ""});
            compare(findChild(controls, "radioDrawerMessage").text, "Wi-Fi가 차단되어 있습니다");
            const settings = button("radioDrawerSettings");
            compare(settings.text, "인터넷 설정 열기");
            activate("radioDrawerSettings");
            compare(scene.actions[2], {action: "settings", value: "kcm_networkmanagement"});
            mouseClick(bluetooth);
            compare(scene.actions[3], {action: "bluetooth", value: "off"});
            mouseClick(bluetoothSettings);
            compare(scene.actions[4], {action: "bt-list", value: ""});
            compare(settings.text, "블루투스 설정 열기");
            activate("radioDrawerSettings");
            compare(scene.actions[5], {action: "settings", value: "kcm_bluetooth"});
            scene.modules = [];
            verify(wifiSettings.visible && bluetoothSettings.visible);
            verify(!settings.visible);
        }
        function test_cached_radio_rows_switch_devices_and_close_with_controls() {
            const address = "00:11:22:AA:BB:CC";
            scene.device = {
                wifi: {enabled: true, name: "우리 집"},
                wifiList: [{name: "우리 집", active: true}, {name: "작업실", active: false}],
                bluetooth: {enabled: true},
                btDevices: [{address: address, name: "헤드폰", connected: true}]
            };
            activate("wifiSettings");
            compare(scene.actions[0], {action: "wifi-list", value: ""});
            const drawer = findChild(controls, "radioDrawer");
            verify(drawer.visible);
            const current = button("wifiProfile_우리 집");
            compare(current.status, "연결됨");
            mouseClick(current);
            compare(scene.actions.length, 1);
            const work = button("wifiProfile_작업실");
            work.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const tap = touchEvent(work);
            tap.press(0, work, work.width / 2, work.height / 2).commit();
            tap.release(0, work, work.width / 2, work.height / 2).commit();
            compare(scene.actions[1], {action: "wifi-connect", value: "작업실"});
            verify(drawer.visible);

            activate("bluetoothSettings");
            compare(scene.actions[2], {action: "bt-list", value: ""});
            verify(findChild(controls, "wifiProfile_우리 집") === null);
            const headphones = activate("btDevice_" + address);
            compare(headphones.status, "연결됨");
            compare(scene.actions[3], {action: "bt-disconnect", value: address});
            scene.device = Object.assign({}, scene.device, {
                btDevices: [{address: address, name: "헤드폰", connected: false}]
            });
            compare(activate("btDevice_" + address).status, "연결");
            compare(scene.actions[4], {action: "bt-connect", value: address});
            activate("bluetoothSettings");
            verify(!drawer.visible);
            activate("wifiSettings");
            controls.visible = false;
            controls.visible = true;
            verify(!drawer.visible);
        }
        function test_radio_drawer_bounds_long_lists_and_follows_focus() {
            const profiles = Array.from({length: 25}, (_, i) => ({name: "Network " + i, active: i === 0}));
            scene.device = {wifi: {enabled: true}, wifiList: profiles};
            scene.modules = ["kcm_networkmanagement"];
            activate("wifiSettings");
            const drawer = findChild(controls, "radioDrawer");
            const list = findChild(controls, "radioDrawerList");
            const settings = button("radioDrawerSettings");
            verify(drawer.height <= 360, "the drawer remains bounded");
            compare(list.height, 240);
            verify(settings.visible);
            const listBottom = list.mapToItem(drawer, 0, list.height).y;
            const settingsTop = settings.mapToItem(drawer, 0, 0).y;
            verify(Math.abs(settingsTop - listBottom) <= 1, "settings follows the list");
            const last = button("wifiProfile_Network 24");
            last.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => list.contentY > 0, 1000, "keyboard focus scrolls the list");
            verify(last.mapToItem(list, 0, last.height).y <= list.height + 1);
            settings.forceActiveFocus(Qt.TabFocusReason);
            verify(settings.activeFocus);
        }
        function test_disclosures_rotate_and_finish_when_reduced_motion_changes() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12}));
            scene.device = {wifi: {enabled: true, name: "우리 집"}, wifiList: [{name: "우리 집", active: true}]};
            const disclosure = button("wifiSettings");
            const glyph = disclosure.contentItem.children[0];
            const drawer = findChild(controls, "radioDrawer");
            compare(glyph.rotation, 0);
            mouseClick(disclosure);
            tryCompare(glyph, "rotation", 90);
            tryCompare(drawer, "reveal", 1);
            mouseClick(disclosure);
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            compare(glyph.rotation, 0);
            compare(drawer.reveal, 0);
            mouseClick(disclosure);
            compare(glyph.rotation, 90);
            compare(drawer.reveal, 1);
        }
        function test_display_layout_uses_logical_geometry_even_without_native_details() {
            scene.standaloneMode=true;
            scene.standaloneScreens=[{name:"DP-1",x:0,y:0,width:1280,height:720},
                {name:"HDMI-A-1",x:-1080,y:-100,width:1080,height:1920}];
            const map=findChild(controls,"standaloneDisplayLayout");
            verify(map.visible);
            // Qt Quick lays out the newly visible group and creates delegates
            // on a later polish pass, rather than synchronously on assignment.
            tryVerify(()=>findChild(controls,"displayLayout-HDMI-A-1")!==null
                && findChild(controls,"displayLayout-DP-1")!==null);
            const left=findChild(controls,"displayLayout-HDMI-A-1");
            const right=findChild(controls,"displayLayout-DP-1");
            tryVerify(()=>left.x<right.x && left.height>right.height);
            verify(findChild(controls,"standaloneDisplayFallback-HDMI-A-1")!==null);
            scene.standaloneDisplays=[{name:"DP-1",width:2560,height:1440,scale:2,refreshHz:60,transform:"normal"}];
            tryVerify(()=>findChild(controls,"standaloneDisplayFallback-DP-1")===null);
            scene.standaloneScreens=[scene.standaloneScreens[0]];
            tryVerify(()=>findChild(controls,"displayLayout-HDMI-A-1")===null);
            compare(scene.actions.length,0);
        }
        function test_standalone_display_information_is_read_only_and_hides_kde_routes() {
            scene.standaloneMode = true;
            scene.modules = ["kcm_kscreen"];
            scene.standaloneDisplays = [{name:"DP-1",width:2560,height:1440,refreshHz:119.88,scale:1.5,transform:"normal"}];
            const group=findChild(controls,"standaloneDisplayGroup");
            verify(group.visible);
            compare(controls.modules.length,0);
            const mode=findChild(controls,"standaloneDisplayMode-DP-1");
            verify(mode!==null);
            verify(mode.text.includes("2560 × 1440"));
            verify(mode.text.includes("119.88 Hz"));
            verify(mode.text.includes("150%"));
            compare(scene.actions.length,0);
            scene.standaloneDisplays=[{name:"DP-1",width:2560,height:1440,refreshHz:119.88,scale:2,scaleKind:"integer-buffer",transform:"90"}];
            tryVerify(()=>findChild(controls,"standaloneDisplayMode-DP-1").text.includes("버퍼 배율 2×"));
            verify(findChild(controls,"standaloneDisplayMode-DP-1").text.includes("변환 90"));
            verify(!findChild(controls,"standaloneDisplayMode-DP-1").text.includes("200%"));
            scene.standaloneDisplays=[];
            tryVerify(()=>findChild(controls,"standaloneDisplayMode-DP-1")===null);
            scene.standaloneMode=false;
            tryCompare(group,"visible",false);
            compare(controls.modules.length,1);
        }
        function test_standalone_logout_requires_explicit_confirmation() {
            scene.standaloneMode = true;
            scene.sessionActions = ["logout"];
            activate("session_logout");
            compare(scene.actions.length, 0);
            verify(controls.logoutConfirmation);
            const confirmation = findChild(controls, "confirmStandaloneLogout");
            verify(confirmation && confirmation.visible);
            confirmation.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(scene, "actions", [{action:"session",value:"logout"}]);
            verify(!controls.logoutConfirmation);
        }
        function test_screen_idle_request_is_independent_bounded_and_revocable() {
            scene.standaloneMode=true;
            scene.idleInhibit=idleLease;
            verify(!idleLease.startScreen(15));
            idleLease.screenAvailable=true;
            scene.screenIdleReady=true;
            activate("screenIdle-15");
            verify(idleLease.screenRequested);
            compare(idleLease.mode,"screen");
            verify(!idleLease.start(30));
            verify(!findChild(idleLease,"idleInhibitWorker").running);
            idleLease.tickScreen(idleLease.screenDeadline);
            verify(!idleLease.screenRequested);
            compare(idleLease.phase,"idle");
            verify(idleLease.startScreen(30));
            idleLease.screenAvailable=false;
            compare(idleLease.phase,"idle");
            idleLease.screenAvailable=true;
            verify(!idleLease.screenRequested,"no replay after recovery");
            verify(idleLease.startScreen(60));
            activate("idleInhibitStop");
            verify(!idleLease.screenRequested);
        }
        function test_idle_inhibit_is_shared_bounded_and_requires_active_ack() {
            scene.standaloneMode=true;
            scene.idleInhibit=idleLease;
            const worker=findChild(idleLease,"idleInhibitWorker");
            verify(!idleLease.start(61));
            activate("idleInhibit-15");
            compare(worker.command,["fixture-daemon","--idle-inhibit","15"]);
            compare(idleLease.phase,"starting");
            verify(!idleLease.start(30));
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:30}));
            compare(idleLease.phase,"starting");
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"active");
            activate("idleInhibitStop");
            compare(idleLease.phase,"stopping");
            verify(worker.sentSignals.includes(15));
            const watchdog=findChild(idleLease,"idleInhibitShutdown");
            verify(watchdog.running);
            watchdog.triggered();
            verify(worker.sentSignals.includes(9));
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"active",minutes:15}));
            compare(idleLease.phase,"stopping");
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            verify(!worker.running);
            activate("idleInhibit-30");
            worker.stdout.read(JSON.stringify({version:1,kind:"idle-inhibit",state:"unavailable"}));
            worker.running=false;
            tryCompare(idleLease,"phase","idle");
            verify(idleLease.message.includes("사용할 수 없습니다"));
        }
        function test_session_diagnostics_is_on_demand_and_rejects_invalid_reply() {
            scene.standaloneMode=true;
            const request=findChild(controls,"standaloneDiagnosticRequest");
            const worker=findChild(request,"bridgeWorker");
            verify(!request.running);
            activate("standaloneDiagnosticsToggle");
            verify(request.running);
            compare(worker.command[worker.command.length-1],"--bridge");
            verify(!findChild(controls,"standaloneDiagnosticsRefresh").enabled);
            worker.stdout.text=JSON.stringify({ok:true,value:{schema:1,backend:"<b>private</b>"}});
            worker.stdout.streamFinished();
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>!request.running);
            compare(controls.diagnosticRows.length,0);
            verify(controls.diagnosticMessage.includes("실패"));
            activate("standaloneDiagnosticsRefresh");
            verify(request.running);
            const value={schema:1,backend:"niri",waylandSocket:true,pipewireSocket:true,managedSession:"ready",
                services:{portal:"running",fcitx5:"not-running",screensaver:"unknown"},
                portalVersions:{ScreenCast:5,Screenshot:2,FileChooser:3,GlobalShortcuts:null},
                imeEnvironment:{GTK_IM_MODULE:"fcitx",QT_IM_MODULE:"unset",XMODIFIERS:"other"},
                tools:{swaylock:true,grim:true,slurp:false,spectacle:false},
                inputMethods:{current:"hangul",configured:["keyboard-us","hangul"]}};
            worker.stdout.text=JSON.stringify({ok:true,value:value});
            worker.stdout.streamFinished();
            worker.running=false;
            worker.exited(0,0);
            tryVerify(()=>!request.running);
            compare(controls.diagnosticRows.length,22);
            verify(controls.diagnosticRows.some(row=>row.label==="Fcitx5 현재 입력기" && row.value==="hangul"));
            verify(controls.diagnosticMessage.includes("관측"));
            activate("standaloneDiagnosticsToggle");
            verify(!controls.diagnosticsExpanded);
            compare(scene.actions.length,0);
        }
        function test_suspend_requires_fresh_confirmation_and_capability() {
            scene.standaloneMode=true;
            scene.sessionActions=["lock","logout","suspend"];
            activate("session_suspend");
            verify(controls.suspendConfirmation);
            compare(scene.actions.length,0);
            activate("cancelStandaloneSuspend");
            verify(!controls.suspendConfirmation);
            activate("session_suspend");
            scene.sessionActions=["lock","logout"];
            verify(!controls.suspendConfirmation);
            scene.sessionActions=["lock","logout","suspend"];
            activate("session_suspend");
            activate("confirmStandaloneSuspend");
            tryCompare(scene,"actions",[{action:"session",value:"suspend"}]);
            verify(!controls.suspendConfirmation);
        }
        function test_power_profile_buttons_follow_supported_values() {
            scene.device = {powerProfile:"balanced",powerProfiles:["power-saver","balanced"]};
            const saver = findChild(controls,"powerProfile-power-saver");
            verify(saver && saver.visible);
            verify(findChild(controls,"powerProfile-performance") === null);
            saver.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(scene.actions[0],{action:"power-profile",value:"power-saver"});
        }
        function test_compact_shortcuts_keep_their_keyboard_routes_and_session_actions() {
            scene.captureReady = true;
            scene.pairingVerified = true;
            scene.notify = {count: 2};
            scene.sessionActions = ["lock", "logout", "reboot", "shutdown"];
            controls.width = 240;
            wait(20);
            const grid = findChild(controls, "shellPageShortcuts");
            compare(grid.columns, 2);
            for (const [index, action] of scene.sessionActions.entries()) {
                const session = activate("session_" + action);
                verify(session.mapToItem(controls, session.width, session.height).x <= controls.width);
                verify(session.mapToItem(controls, 0, session.height).y < grid.mapToItem(controls, 0, 0).y);
                compare(scene.actions[index], {action: "session", value: action});
            }
            const pages = [
                ["notificationCenter", "알림", "notifications"], ["openMemo", "메모", "memo"],
                ["openTasks", "할 일", "tasks"], ["captureScreen", "화면 캡처", "capture"],
                ["openTools", "빠른 도구", "tools"],
                ["appearanceTab", "모양과 움직임", "appearance"],
                ["openAppLab", "앱 꾸미기 실험실", "app-lab"], ["openWeather", "날씨와 배경", "weather"],
                ["openPairing", "두 창 나란히", "windows"], ["openTips", "쓰는 법", "tips"]
            ];
            button(pages[0][0]).forceActiveFocus(Qt.TabFocusReason);
            for (const [name, text, destination] of pages) {
                const shortcut = button(name);
                compare(shortcut.text, text);
                verify(shortcut.activeFocus, name + " receives Tab focus");
                verify(shortcut.mapToItem(controls, shortcut.width, 0).x <= controls.width);
                keyClick(Qt.Key_Return);
                compare(scene.page, destination);
                keyClick(Qt.Key_Tab);
            }
            verify(scene.pairingRequested);
            const dock = button("openDock");
            verify(dock.activeFocus);
            keyClick(Qt.Key_Return);
            compare(scene.actions[4], {action: "dock", value: true});
            compare(scene.actions.length, 5);
        }
        function test_microphone_and_outputs_use_live_controls_then_snapshot_fallback() {
            scene.liveVolume = pipewire;
            scene.device = {mic: {available: true, muted: true},
                sinks: [{id: 3, name: "스피커"}, {id: 4, name: "헤드폰"}], defaultSink: 3};
            wait(20);
            const mic = button("micToggle");
            const picker = button("audioOutputPicker");
            compare(mic.text, "마이크 음소거");
            compare(picker.text, "소리 출력");
            compare(picker.note, "스피커");
            mouseClick(mic);
            compare(scene.actions[0], {action: "mic", value: "toggle"});
            mouseClick(picker);
            compare(scene.actions[1], {action: "sinks", value: ""});
            wait(20);
            const headphones = button("audioOutput_4");
            mouseClick(headphones);
            compare(scene.actions[2], {action: "set-sink", value: "4"});
            verify(!headphones.visible);

            pipewire.outputs = [{id: 5, name: "내장 출력"}, {id: 6, name: "HDMI"}];
            pipewire.defaultSink = 5;
            pipewire.sinkReady = true;
            pipewire.sourceReady = true;
            compare(mic.text, "마이크 켜짐");
            compare(picker.note, "내장 출력");
            activate("micToggle");
            compare(pipewire.micMuted, true);
            compare(mic.text, "마이크 음소거");
            activate("audioOutputPicker");
            wait(20);
            activate("audioOutput_6");
            compare(pipewire.defaultSink, 6);
            compare(picker.note, "HDMI");
            verify(picker.activeFocus, "keyboard focus returns to the collapsed picker");
            compare(scene.actions.length, 3, "live operations did not use the bridge");

            scene.liveVolume = null;
            scene.device = {sinks: [{id: 3, name: "스피커"}], defaultSink: 3};
            verify(!mic.visible);
            verify(picker.visible);
            compare(picker.note, "스피커");
            scene.device = {sinks: [{id: 3}], defaultSink: 3};
            verify(picker.visible);
            compare(picker.note, "기본 출력");
        }
        function test_audio_picker_can_load_outputs_from_a_basic_status() {
            scene.device = {sound: {value: 42, muted: false}};
            const picker = activate("audioOutputPicker");
            compare(picker.note, "기본 출력");
            compare(scene.actions[0], {action: "sinks", value: ""});
            scene.device = Object.assign({}, scene.device, {sinks: [{id: 4, name: "헤드폰"}], defaultSink: 4});
            tryCompare(picker, "note", "헤드폰");
            verify(button("audioOutput_4").visible);
        }
        function test_cards_follow_the_roundness_setting() {
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            scene.calendarOpen = true;
            for (const roundness of [8, 24, 40]) {
                config.applyOptions(config.normalized({surfaceRoundness: roundness, animationsEnabled: false}));
                wait(20);
                const wifi = button("wifiToggle").background;
                compare(wifi.radius, Math.min(roundness, wifi.height / 2), "toggle tile at " + roundness);
                const welcome = findChild(controls, "beginnerWelcome");
                compare(welcome.radius, Math.min(roundness, welcome.height / 2), "group at " + roundness);
                const timer = findChild(controls, "focusStart");
                let card = timer.parent;
                while (card && card.color === undefined) card = card.parent;
                compare(card.radius, Math.min(roundness, card.height / 2), "timer card at " + roundness);
                const calendar = findChild(controls, "controlCalendar").parent;
                compare(calendar.radius, Math.min(roundness, calendar.height / 2), "calendar at " + roundness);
            }
        }
        function test_toggle_focus_ring_survives_motion_changes_and_keyboard_activation() {
            config.applyOptions(config.normalized({animationsEnabled: true, motionDistance: 12,
                motionBase: "oneui", motionDessert: "mochi"}));
            scene.device = {wifi: {enabled: true, name: "연결됨"}};
            const wifi = button("wifiToggle");
            wifi.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            compare(wifi.background.border.width, 2);
            compare(wifi.background.border.color, config.berry);
            keyPress(Qt.Key_Space);
            config.setOption("reducedMotion", true);
            // This suite deliberately controls FileView completion: the new
            // preference becomes visible only after the real save handler runs.
            const store = findChild(config, "settingsStore");
            verify(store !== null);
            store.finishSave();
            compare(config.reducedMotion, true);
            compare(wifi.background.scale, 1);
            compare(wifi.background.border.width, 2);
            keyRelease(Qt.Key_Space);
            compare(scene.actions.length, 1);
            compare(scene.actions[0].action, "wifi");
        }
        function volumeActions() { return scene.actions.filter(item => item.action === "volume"); }
        function test_mouse_click_and_wheel_apply_slider_levels_data() {
            return [
                {tag: "volume", objectName: "volumeBar", action: "volume"},
                {tag: "brightness", objectName: "brightnessBar", action: "brightness"}
            ];
        }
        function test_mouse_click_and_wheel_apply_slider_levels(row) {
            controls.height = 300;
            scene.device = {sound: {value: 30, muted: false}, brightness: 30};
            wait(20);
            const bar = button(row.objectName);
            bar.forceActiveFocus(Qt.TabFocusReason);
            wait(20);
            const x = Math.round(bar.width * 0.7);
            const y = bar.height / 2;
            compare(bar.value, 30);
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "the label stays a safe click target");
            compare(scene.actions.length, 0);
            mouseClick(bar, x, y);
            compare(bar.value, 70);
            compare(scene.actions[0], {action: row.action, value: "70"});
            mouseWheel(bar, x, y, 0, 120);
            compare(bar.value, 75);
            compare(scene.actions[1], {action: row.action, value: "75"});
            mouseWheel(bar, x, y, 0, -240);
            compare(bar.value, 65);
            compare(scene.actions[2], {action: row.action, value: "65"});
            compare(scene.actions.length, 3);
        }
        // C11: hardware keys and output changes show in the open control center at once.
        function test_volume_follows_the_live_output() {
            scene.device = {sound: {value: 10, muted: false}};
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            compare(bar.value, 30, "the live reading wins over the polled snapshot");
            pipewire.percent = 55;
            compare(bar.value, 55, "same turn, no poll");
            pipewire.muted = true;
            compare(findChild(controls, "muteToggle").on, true);
            scene.liveVolume = null;
            compare(bar.value, 10, "the snapshot remains the fallback");
        }
        // C10: readings of writes sent mid-drag must not pull the bar back after release.
        function test_released_level_ignores_stale_readings() {
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            compare(bar.value, 30);
            const y = bar.height / 2;
            // Settle the test window's pointer state on the icon before sending touch.
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "clicking the icon does not change the level");
            const finger = touchEvent(bar);
            finger.press(0, bar, 60, y).commit();
            wait(20);
            for (let step = 1; step <= 10; ++step) {
                finger.move(0, bar, 60 + step * bar.width / 20, y).commit();
                wait(40);
            }
            finger.release(0, bar, 60 + bar.width / 2, y).commit();
            compare(bar.value, 80);
            verify(volumeActions().length >= 2, "levels were sent while dragging");
            compare(volumeActions()[volumeActions().length - 1].value, "80");
            const stale = Number(volumeActions()[0].value);
            verify(stale > 30 && stale < 80);
            pipewire.percent = stale;
            compare(bar.value, 80, "an older write's reading does not move the bar");
            pipewire.percent = 80;
            compare(bar.value, 80);
            pipewire.percent = 60;
            compare(bar.value, 60, "later changes, such as hardware keys, show again");
        }
        function test_failed_write_shows_the_actual_level_after_waiting() {
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            bar.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Right);
            compare(bar.value, 35);
            // The write fails: the device never reports 35.
            wait(1000);
            compare(bar.value, 35, "the bar waits for the device's answer");
            tryCompare(bar, "value", 30, 4000, "the device's own level returns when no echo arrives");
        }
        // C12: a vertical scroll that starts on the bar scrolls the sheet.
        function test_vertical_drag_on_the_bar_scrolls_instead_of_changing_volume() {
            controls.height = 220;
            scene.liveVolume = pipewire;
            const bar = findChild(controls, "volumeBar");
            let flick = bar;
            while (flick && flick.contentY === undefined) flick = flick.parent;
            verify(flick !== null);
            flick.contentY = 0;
            wait(20);
            verify(bar.mapToItem(controls, 0, 0).y + bar.height <= controls.height, "the bar starts in view");
            const y = bar.height / 2;
            mouseClick(bar, 20, y);
            compare(bar.value, 30, "clicking the icon leaves the initial level in place");
            const before = flick.contentY;
            const finger = touchEvent(bar);
            finger.press(0, bar, 100, y).commit();
            // A thumb starts diagonally before the scroll becomes clearly vertical.
            const path = [[9, -9], [12, -30], [14, -50], [16, -70], [18, -90]];
            for (const [dx, dy] of path) {
                finger.move(0, bar, 100 + dx, y + dy).commit();
                wait(20);
            }
            finger.release(0, bar, 118, y - 90).commit();
            wait(50);
            compare(bar.value, 30, "the level is unchanged");
            compare(volumeActions().length, 0);
            verify(flick.contentY > before, "the sheet scrolled");
        }
    }
}
