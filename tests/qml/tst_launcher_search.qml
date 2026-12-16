// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "shell" as Shell

Item {
    id: fixture
    width: 900
    height: 760
    EverydayTheme { id: toolsTheme }
    EverydayState { id: toolsState; theme: toolsTheme }
    Component { id: toolsComponent; Shell.ToolsPanel { stateModel: toolsState; width: 400; height: 620 } }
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
        property bool recentAppsRecording: true
        property bool savingSettings: false
        property bool settingsWritable: true
        property bool settingsLoaded: true
        property var pinnedApps: []
        property var favoriteFolders: []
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
            if (!editingOptions) {
                colors[key] = value;
                if (key === "recentAppsRecording" && value === false) recentApps = [];
                return true;
            }
            const next = Object.assign({}, editingOptions);
            next[key] = value;
            if (key === "recentAppsRecording" && value === false) next.recentApps = [];
            editingOptions = next;
            return true;
        }
    }
    QtObject {
        id: model
        property var theme: colors
        property string page: "apps"
        property string initialQuery: ""
        property bool captureReady: false
        property bool standaloneMode: false
        property var recordingTool: null
        property var sessionExtras: null
        property var audioState: null
        property var liveVolume: null
        property var idleInhibit: null
        property var modules: []
        property var notify: null
        property bool calendarOpen: false
        property var shellTimer: QtObject {
            property int started: 0
            property bool running: false
            property bool paused: false
            property bool finished: false
            readonly property bool active: running || paused
            function start(minutes) { started = minutes; return true; }
            function startFocus(minutes) { started = 25; return true; }
            function startBreak() { started = 5; return true; }
        }
        property string customization: ""
        property string customizationTarget: ""
        function openCustomization(section, target) { if (refuse) return false; customization = section; customizationTarget = target || ""; page = "appearance"; return true; }
        property bool refuse: false
        property var togglePinned: null
        property var device: null
        property var deviceState: QtObject {
            property int reads: 0
            function refresh(full) { reads += 1; }
        }
        property var runningIds: []
        property var taskMonitor: null
        property bool standaloneMonitor: false
        property var targetScreen: ({name: "DP-1"})
        property var outputRect: Qt.rect(0, 0, 900, 760)
        property string notice: ""
        property var openedPlaces: []
        property bool filePlaceBusy: false
        property string filePlaceMessage: ""
        function openFilePlace(id) { openedPlaces = openedPlaces.concat([id]); return true; }
        function openFavoriteFolder(path) { openedPlaces = openedPlaces.concat([path]); return true; }
        function cancelFilePlace() { filePlaceMessage = ""; }
        function showNotice(message) { notice = message; }
        property var appLauncher: null
        property var trackLaunch: null
        property var launchPinned: null
        property var focusSetting: null
        function openPage(page) { if (refuse) return false; model.page = page; return true; }
    }
    QtObject {
        id: delayed
        property var receipts: []
        property string dispatchedId: ""
        function hasRecentDispatch(id) { return id === dispatchedId; }
        function launch(entry, enabled, flavour) { Quickshell.testLastLaunch = entry.id; }
        function launchWithResult(entry, enabled, flavour, callback) {
            launch(entry, enabled, flavour);
            receipts = receipts.concat([callback]);
        }
    }
    QtObject {
        id: plasma
        property var requests: []
        function windowCards(id, rect) { return [{key: "7"}, {key: "8"}]; }
        function requestWindow(id, key, close) { requests = requests.concat([[id, key, close]]); return true; }
        function activateApp(id, rect) { requests = requests.concat([["toggle", id]]); return true; }
    }
    QtObject {
        id: standalone
        property var receipt: null
        function windowActionWithResult(verb, id, owner, callback) {
            if (typeof callback !== "function" || !windowAction(verb, id, owner)) return false;
            receipt = callback;
            return true;
        }
        property var requests: []
        property bool accepts: true
        property bool ready: true
        property bool canActivate: true
        property bool actionBusy: false
        property int observedEpoch: 1
        property var windows: [
            {id: "0x1", appId: "firefox", output: "HDMI-1", active: false},
            {id: "0x2", appId: "firefox", output: "DP-1", active: false}]
        function windowAction(verb, id, owner) { requests = requests.concat([[verb, id]]); return accepts; }
    }
    Component { id: shortLived; Shell.Launcher { stateModel: model; width: 600; height: 600 } }
    SignalSpy { id: activated; target: launcher; signalName: "settingActivated" }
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
        function chooseScope(id) {
            const trigger = findChild(launcher, "searchScopeControl");
            verify(trigger !== null);
            verify(trigger.width >= 48 && trigger.height >= 48);
            trigger.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(trigger.popup, "opened", true);
            const list = trigger.popup.contentItem;
            const index = trigger.model.findIndex(choice => choice.id === id);
            verify(index >= 0, id + " is an available search scope");
            list.positionViewAtIndex(index, ListView.Contain);
            tryVerify(() => list.itemAtIndex(index) !== null);
            const option = list.itemAtIndex(index);
            verify(option.visible && option.height >= 48);
            mouseClick(option);
            tryVerify(() => search.activeFocus && launcher.activeScope === id);
        }
        function init() {
            colors.typeScale = {caption: 13, control: 15, body: 16};
            colors.favoriteFolders = [];
            launcher.category = "";
            launcher.searchScope = "";
            search.text = "";
            model.page = "apps";
            model.customization = "";
            model.captureReady = false;
            model.standaloneMode = false;
            model.recordingTool = null;
            model.sessionExtras = null;
            model.audioState = null;
            model.liveVolume = null;
            model.idleInhibit = null;
            model.modules = [];
            Quickshell.testLastLaunch = "";
            Quickshell.clipboardText = "";
            model.shellTimer.started = 0;
            model.shellTimer.running = false;
            model.shellTimer.paused = false;
            model.shellTimer.finished = false;
            colors.editingOptions = null;
            colors.recentApps = [];
            colors.recentAppsRecording = true;
            colors.pinnedApps = [];
            colors.savingSettings = false;
            colors.settingsWritable = true;
            model.device = null;
            model.runningIds = [];
            model.taskMonitor = null;
            model.standaloneMonitor = false;
            model.appLauncher = null;
            delayed.receipts = [];
            delayed.dispatchedId = "";
            standalone.receipt = null;
            model.trackLaunch = null;
            model.launchPinned = null;
            model.focusSetting = null;
            model.notice = "";
            model.openedPlaces = [];
            model.filePlaceBusy = false;
            model.filePlaceMessage = "";
            plasma.requests = [];
            standalone.requests = [];
            standalone.accepts = true;
            standalone.ready = true;
            standalone.canActivate = true;
            standalone.actionBusy = false;
            standalone.observedEpoch = 1;
            standalone.windows = [
                {id: "0x1", appId: "firefox", output: "HDMI-1", active: false},
                {id: "0x2", appId: "firefox", output: "DP-1", active: false}];
            activated.clear();
            fixture.width = 900;
            fixture.height = 760;
        }
        function test_grid_focus_is_identity_bound_and_never_steals_search_focus() {
            search.forceActiveFocus(Qt.TabFocusReason);
            tryVerify(() => grid.count >= 2);
            const first = launcher.entries[0];
            const stale = {index:0, id:first.id, origin:search, model:launcher.entries};
            launcher.focusEntry(1);
            tryCompare(grid, "currentIndex", 1);
            tryVerify(() => findChild(launcher, "appTile-1").activeFocus);
            compare(launcher.finishGridFocus(stale), false);
            launcher.replaceSearch("");
            verify(search.activeFocus);
            launcher.focusEntry(0);
            launcher.replaceSearch("no such application zzz");
            wait(20);
            verify(search.activeFocus);
            compare(launcher.finishGridFocus(stale), false);
            compare(Quickshell.testLastLaunch, "");
            launcher.replaceSearch("");
            tryVerify(() => grid.count >= 2);
            launcher.focusEntry(0);
            tryVerify(() => findChild(launcher, "appTile-0").activeFocus);
            keyClick(Qt.Key_Right);
            tryCompare(grid, "currentIndex", 1);
            tryVerify(() => findChild(launcher, "appTile-1").activeFocus);
            keyClick(Qt.Key_Left);
            tryCompare(grid, "currentIndex", 0);
            tryVerify(() => findChild(launcher, "appTile-0").activeFocus);
        }
        function test_window_search_switches_exact_document_and_never_launches_app() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            standalone.windows = [
                {id:"one", appId:"blender", title:"Scene.blend"},
                {id:"two", appId:"blender", title:"Other.blend"}];
            fixture.width = 320;
            fixture.height = 420;
            chooseScope("windows");
            compare(search.text, "");
            tryCompare(grid, "count", 0);
            compare(launcher.actions.length, 2);
            search.text = "other";
            tryCompare(launcher, "enterTarget", "action");
            compare(launcher.actions[0].label, "Other.blend");
            const row = findChild(launcher, "quickAction-0");
            verify(row.height >= 48);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(standalone.requests, [["activate", "two"]]);
            compare(model.page, "");
            compare(Quickshell.testLastLaunch, "");
        }
        function test_window_search_enter_prefers_exact_app_identity() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            standalone.windows = [
                {id:"notes", appId:"kate", title:"Notes about Blender"},
                {id:"tutorial", appId:"firefox", title:"Blender tutorial"},
                {id:"scene", appId:"org.blender.Blender", title:"Scene.blend"},
                {id:"other", appId:"blender", title:"Other.blend"}];
            chooseScope("windows");
            compare(launcher.actions[0].label, "Notes about Blender");
            search.text = "blender";
            tryCompare(launcher, "enterTarget", "action");
            compare(launcher.actions.length, 4);
            compare(launcher.actions[0].label, "Scene.blend");
            compare(launcher.actions[1].label, "Other.blend");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(standalone.requests, [["activate", "scene"]]);
            compare(model.page, "");
            compare(Quickshell.testLastLaunch, "");
        }
        function test_window_search_revalidates_duplicate_ids_at_activation() {
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            const row = {id:"one", appId:"firefox", title:"First"};
            standalone.windows = [row, {id:"two", appId:"firefox", title:"Second"}];
            search.text = "window: first";
            tryCompare(launcher, "enterTarget", "action");
            const stale = launcher.actions[0];

            standalone.windows = [row, {id:"one", appId:"editor", title:"Unrelated"}];
            tryVerify(() => launcher.actions.length === 0);
            verify(!stale.run());
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(standalone.requests.length, 0);
            compare(model.page, "apps");
            compare(Quickshell.testLastLaunch, "");
        }
        function test_window_search_captures_title_before_a_row_mutates() {
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            standalone.windows = [{id:"one", appId:"firefox", title:"First", output:"DP-1"}];
            search.text = "window:";
            tryCompare(launcher, "enterTarget", "action");
            const stale = launcher.actions[0];
            const live = standalone.windows[0];
            live.title = "Replacement";
            verify(!stale.run());
            compare(standalone.requests.length, 0);
            compare(model.page, "apps");

            standalone.windows = [live];
            tryVerify(() => launcher.actions[0].label === "Replacement");
            const current = launcher.actions[0];
            live.output = "HDMI-1";
            verify(current.run());
            compare(standalone.requests, [["activate", "one"]]);
        }
        function test_window_search_rejects_stale_busy_and_unsupported_results() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            standalone.windows = [{id:"one", appId:"firefox", title:"First"}];
            search.text = "창: first";
            tryCompare(launcher, "enterTarget", "action");
            const stale = launcher.actions[0];
            standalone.observedEpoch++;
            verify(!stale.run());
            standalone.actionBusy = true;
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(standalone.requests.length, 0);
            standalone.actionBusy = false;
            standalone.canActivate = false;
            tryCompare(launcher, "noResults", true);
            keyClick(Qt.Key_Return);
            compare(standalone.requests.length, 0);
            compare(model.page, "apps");
            keyClick(Qt.Key_Escape);
            compare(launcher.windowSearching, false);
        }
        function test_recent_history_clear_disable_and_resume() {
            fixture.width = 320;
            colors.recentApps = ["firefox","org.kde.kate"];
            colors.pinnedApps = ["firefox"];
            const bar = findChild(launcher,"recentAppsConfirmation");
            const clear = findChild(launcher,"recentAppsClear");
            const recording = findChild(launcher,"recentAppsRecording");
            verify(bar && clear && recording);
            tryCompare(clear,"visible",true);
            verify(clear.width >= 48 && clear.height >= 48);
            mouseClick(clear);
            tryCompare(bar,"confirming",true);
            colors.recentApps = ["org.kde.dolphin","firefox","org.kde.kate"];
            tryCompare(bar,"confirming",false);
            compare(colors.recentApps.length,3);
            clear.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryCompare(bar,"confirming",true);
            keyClick(Qt.Key_Escape);
            tryCompare(bar,"confirming",false);
            compare(colors.recentApps.length,3);
            mouseClick(clear);
            tryCompare(bar,"confirming",true);
            tryVerify(() => bar.height >= bar.implicitHeight);
            verify(bar.confirmButton.visible && bar.confirmButton.enabled);
            mouseClick(bar.confirmButton);
            tryVerify(() => colors.recentApps.length === 0);
            compare(colors.pinnedApps.join(","),"firefox");
            tryCompare(clear,"visible",false);
            colors.recentApps = ["firefox"];
            mouseClick(recording);
            tryCompare(bar,"confirming",true);
            tryVerify(() => bar.height >= bar.implicitHeight);
            verify(bar.confirmButton.visible && bar.confirmButton.enabled);
            mouseClick(bar.confirmButton);
            tryCompare(colors,"recentAppsRecording",false);
            compare(colors.recentApps.length,0);
            launcher.launch(app("org.kde.kate"));
            compare(colors.recentApps.length,0);
            model.page = "apps";
            colors.savingSettings = true;
            tryCompare(recording,"enabled",false);
            colors.savingSettings = false;
            mouseClick(recording);
            tryCompare(colors,"recentAppsRecording",true);
            launcher.launch(app("firefox"));
            compare(colors.recentApps.join(","),"firefox");
        }
        function test_forget_one_recent_app_preserves_other_settings_and_focus() {
            colors.recentApps = ["firefox","org.kde.kate","org.kde.dolphin"];
            colors.pinnedApps = ["firefox"];
            const menu = findChild(launcher,"appContextMenu");
            const action = findChild(launcher,"forgetRecentAppAction");
            tryVerify(() => findChild(launcher,"recentApp-0") !== null);
            const source = findChild(launcher,"recentApp-0");
            launcher.openAppMenu(app("firefox"),source,true);
            tryCompare(menu,"opened",true);
            tryVerify(() => action.visible && action.enabled && action.height>=48);
            const old = launcher.menuRecentTarget;
            colors.recentApps = ["org.kde.kate","firefox","org.kde.dolphin"];
            verify(!action.enabled);
            verify(!launcher.forgetRecent(old));
            compare(colors.recentApps.join(","),"org.kde.kate,firefox,org.kde.dolphin");
            colors.recentApps = old.ids.slice();
            verify(!action.enabled, "a changed menu snapshot never becomes valid again");
            colors.recentApps = ["org.kde.kate","firefox","org.kde.dolphin"];
            menu.close();
            tryCompare(menu,"opened",false);
            tryVerify(() => findChild(launcher,"recentApp-1") !== null);
            launcher.openAppMenu(app("firefox"),findChild(launcher,"recentApp-1"),true);
            tryCompare(menu,"opened",true);
            tryCompare(menu,"currentIndex",1);
            for (let step = 0; step < menu.count && menu.itemAt(menu.currentIndex) !== action; ++step)
                keyClick(Qt.Key_Down);
            verify(menu.itemAt(menu.currentIndex) === action, "keyboard can open the recent history action");
            verify(action.enabled);
            keyClick(Qt.Key_Return);
            tryCompare(menu,"opened",false);
            tryCompare(colors,"recentApps",["org.kde.kate","org.kde.dolphin"]);
            compare(colors.pinnedApps.join(","),"firefox");
            compare(model.page,"apps");
            tryVerify(() => search.activeFocus);
            verify(launcher.searchIndex.some(record=>record.entry.id==="firefox"));
        }
        function test_forget_recent_app_uses_pending_list_and_honors_privacy_guard() {
            colors.recentApps = ["firefox","org.kde.kate"];
            colors.editingOptions = {recentApps:["org.kde.dolphin","firefox","org.kde.kate"],pinnedApps:["firefox"]};
            const target={id:"firefox",ids:colors.editingOptions.recentApps.slice()};
            colors.savingSettings = true;
            verify(!launcher.forgetRecent(target));
            colors.savingSettings = false;
            verify(launcher.forgetRecent(target));
            compare(colors.editingOptions.recentApps.join(","),"org.kde.dolphin,org.kde.kate");
            compare(colors.editingOptions.pinnedApps.join(","),"firefox");
            compare(colors.recentApps.join(","),"firefox,org.kde.kate");
            colors.editingOptions = null;
            colors.recentAppsRecording = false;
            verify(!launcher.forgetRecent({id:"firefox",ids:colors.recentApps.slice()}));
        }
        function test_recent_history_pending_privacy_applies_across_launches() {
            colors.recentApps = ["firefox"];
            colors.editingOptions = {recentAppsRecording:false,recentApps:[],pinnedApps:[]};
            tryCompare(launcher,"recentRecording",false);
            launcher.launch(app("org.kde.kate"));
            compare(colors.editingOptions.recentApps.length,0);
            colors.recentAppsRecording = false;
            colors.editingOptions = {recentAppsRecording:true,recentApps:[],pinnedApps:[]};
            launcher.launch(app("org.kde.kate"));
            compare(colors.editingOptions.recentApps.length,0);
        }
        function test_favorite_folder_namespace_search_and_stale_action() {
            colors.favoriteFolders = ["/home/user/Blender/Assets","/mnt/Blender","/home/user/작업 #"];
            search.text = "즐겨찾기: blender";
            search.forceActiveFocus(Qt.TabFocusReason);
            tryCompare(launcher,"favoriteSearching",true);
            compare(launcher.actions.map(row=>row.hint),["/mnt/Blender","/home/user/Blender/Assets"]);
            compare(launcher.entries.length,0);
            const stale = launcher.actions[0];
            model.filePlaceBusy = true;
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces,[]);
            model.filePlaceBusy = false;
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces,["/mnt/Blender"]);
            search.text = "favorites: 작업";
            tryCompare(launcher,"favoriteQuery","작업");
            verify(!stale.run());
            compare(model.openedPlaces,["/mnt/Blender"]);
            const removed = launcher.actions[0];
            colors.favoriteFolders = ["/mnt/Blender"];
            tryCompare(launcher,"actions",[]);
            verify(!removed.run());
            launcher.clearSearch();
            compare(search.text, "");
            verify(launcher.favoriteSearching);
            compare(launcher.actions[0].hint,"/mnt/Blender");
            launcher.searchScope = "";
            search.text = "파일: 다운로드";
            verify(!launcher.favoriteSearching);
            verify(launcher.fileSearching);
        }
        function test_file_place_namespace_uses_fixed_navigation_and_keyboard() {
            launcher.searchScope = "";
            fixture.width = 320;
            fixture.height = 420;
            search.text = "파일:";
            tryCompare(launcher, "fileSearching", true);
            tryCompare(grid, "count", 0);
            compare(launcher.actions.length, 7);
            const first = findChild(launcher, "quickAction-0");
            verify(first.height >= 48);
            verify(first.width <= fixture.width);
            search.text = "파일: 다운로드";
            tryCompare(launcher, "enterTarget", "action");
            compare(launcher.actions[0].label, "다운로드 폴더");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces, ["downloads"]);
            model.filePlaceBusy = true;
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces.length, 1);
            model.filePlaceBusy = false;
            model.filePlaceMessage = "폴더를 찾지 못했습니다.";
            verify(findChild(launcher, "filePlaceStatus").visible);
            search.text = "파일: /etc/passwd";
            tryCompare(launcher, "noResults", true);
            verify(!findChild(launcher, "noResultsSettings").visible);
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces.length, 1);
            keyClick(Qt.Key_Escape);
            compare(launcher.fileSearching, false);
            search.text = "firefox";
            tryCompare(grid, "count", 1);
            compare(launcher.enterTarget, "app");
        }
        function finishScoped(result) {
            const request = findChild(launcher, "launcherScopedRequest");
            const worker = findChild(request, "bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify(result);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
        }
        function test_scoped_quick_actions_validate_selection_and_preview() {
            const root="/home/user/Assets";
            colors.favoriteFolders=[root];
            search.text="파일 검색: model";
            const a={root:root,path:root+"/model #%.txt",kind:"file",openToken:"a".repeat(64)};
            const b={root:root,path:root+"/model.blend",kind:"file"};
            const request=findChild(launcher,"launcherScopedRequest");
            const worker=findChild(request,"bridgeWorker");
            Quickshell.clipboardText="original";
            verify(launcher.actions[0].run());
            finishScoped({ok:true,value:{rows:[a,b],limited:false,skipped:0,failedRoots:0}});
            const toggle=findChild(launcher,"launcherScopedActions-0");
            tryVerify(()=>toggle.visible && toggle.enabled && toggle.width>=48 && toggle.height>=48);
            toggle.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(toggle.activeFocus, "quick action must have keyboard focus");
            verify(launcher.scopedRows.length === 2, "search results must still exist");
            verify(launcher.scopedActionRow !== null, "Return must expand the first row");
            compare(launcher.scopedActionRow.path,a.path);
            const copy=findChild(launcher,"launcherScoped_copy_0");
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-4),["copy-result",root,a.path,"file"]);
            finishScoped({ok:true,value:{path:b.path,kind:"file"}});
            compare(Quickshell.clipboardText,"original");
            copy.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            finishScoped({ok:true,value:{path:a.path,kind:"file"}});
            compare(Quickshell.clipboardText,a.path);
            const preview=findChild(launcher,"launcherScoped_preview_0");
            preview.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-4),["preview-result",root,a.path,a.openToken]);
            finishScoped({ok:true,value:{path:a.path,openToken:"b".repeat(64),kind:"text",text:"stale",truncated:false}});
            compare(launcher.scopedPreview,null);
            verify(launcher.runScopedQuick("preview",launcher.scopedActionRow,launcher.scopedActionEpoch));
            finishScoped({ok:true,value:{path:a.path,openToken:a.openToken,kind:"text",text:"<b>literal</b>",truncated:false}});
            compare(launcher.scopedPreview.text,"<b>literal</b>");
            compare(findChild(launcher,"launcherScopedPreviewText-0").text,"<b>literal</b>");
            preview.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(launcher.scopedPreview,null);
            keyClick(Qt.Key_Return);
            verify(request.running);
            const current=launcher.scopedActionRow;
            const epoch=launcher.scopedActionEpoch;
            launcher.closeScopedActions();
            verify(launcher.toggleScopedActions(current,launcher.scopedGeneration,launcher.scopedQuery));
            finishScoped({ok:true,value:{path:a.path,openToken:a.openToken,kind:"text",text:"late",truncated:false}});
            compare(launcher.scopedPreview,null);
            verify(!launcher.runScopedQuick("copy",current,epoch));
            Quickshell.clipboardText="unchanged after query";
            verify(launcher.runScopedQuick("copy",current,launcher.scopedActionEpoch));
            search.text="other";
            finishScoped({ok:true,value:{path:a.path,kind:"file"}});
            compare(Quickshell.clipboardText,"unchanged after query");
            compare(launcher.scopedActionRow,null);
        }
        function loadedTool(tools, tab) {
            const pane = findChild(tools, "toolsPane_" + tab);
            verify(pane !== null);
            const loader = pane.children.find(item => item.item !== undefined);
            verify(!!loader && !!loader.item);
            return loader.item;
        }
        function test_tools_routes_validate_and_deliver_repeated_entry_intents() {
            toolsState.toolTab = "units";
            const tools = createTemporaryObject(toolsComponent, fixture);
            verify(tools !== null);
            tools.openRoute({kind:"tool",tab:"exec"});
            tools.openRoute({kind:"workspace",workspace:10});
            compare(toolsState.toolTab,"units");
            tools.openRoute({kind:"tool",tab:"world"});
            compare(toolsState.toolTab,"world");
            tools.openRoute({kind:"workspace",workspace:3});
            compare(toolsState.toolTab,"overview");
            compare(tools.overviewIntent.workspace,3);
            tools.openRoute({kind:"profile",name:"creative"});
            compare(toolsState.toolTab,"profiles");
            compare(tools.profileIntent.name,"creative");
            tools.openRoute({kind:"search",query:"blender"});
            compare(toolsState.toolTab,"window-search");
            compare(tools.searchIntent.query,"blender");
            const serial = tools.searchIntent.serial;
            tools.openRoute({kind:"search",query:"blender"});
            verify(tools.searchIntent.serial > serial);
            tools.openRoute({kind:"search",query:"a b c d e f g h i"});
            compare(tools.searchIntent.query,"blender");
            const search = loadedTool(tools,"window-search");
            compare(search.entryIntent.serial,tools.searchIntent.serial);
            compare(loadedTool(tools,"profiles").entryIntent.name,"creative");
            compare(loadedTool(tools,"overview").entryIntent.workspace,3);
        }
        function test_navigator_and_palette_signals_route_to_tools() {
            toolsState.toolTab = "navigator";
            const tools = createTemporaryObject(toolsComponent, fixture);
            verify(tools !== null);
            const navigator = loadedTool(tools,"navigator");
            navigator.profileRequested("creative");
            compare(toolsState.toolTab,"profiles");
            compare(tools.profileIntent.name,"creative");
            navigator.windowSearchRequested("blender");
            compare(toolsState.toolTab,"window-search");
            compare(tools.searchIntent.query,"blender");
            navigator.toolRequested("overview");
            compare(toolsState.toolTab,"overview");
            const palette = loadedTool(tools,"palette");
            palette.routeRequested({kind:"workspace",workspace:2});
            compare(tools.overviewIntent.workspace,2);
            compare(toolsState.toolTab,"overview");
        }
        function test_scoped_search_requires_enter_and_routes_selected_root() {
            const a="/home/user/A", b="/home/user/B";
            colors.favoriteFolders=[a,b];
            const request=findChild(launcher,"launcherScopedRequest");
            const worker=findChild(request,"bridgeWorker");
            let opened="";
            launcher.openScopedUri=uri=>{opened=uri;return true;};
            search.text="model";
            verify(!request.running);
            search.text="파일 검색: model ext:blend";
            tryCompare(launcher,"scopedSearching",true);
            tryCompare(grid,"count",0);
            verify(!request.running);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(request.running);
            compare(worker.command.slice(-4),["search-all-open","model ext:blend",a,b]);
            const row={root:b,path:b+"/Assets/model.blend",kind:"file"};
            finishScoped({ok:true,value:{rows:[row],limited:true,skipped:0,failedRoots:1}});
            compare(launcher.actions[0].label,"model.blend");
            verify(launcher.scopedMessage.includes("접근하지 못한"));
            const action=findChild(launcher,"quickAction-0");
            verify(action.height>=48);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(()=>action.activeFocus);
            keyClick(Qt.Key_Return);
            compare(worker.command.slice(-4),["resolve-result",b,row.path,"file"]);
            finishScoped({ok:true,value:{uri:"file:///home/user/A"}});
            compare(opened,"");
            verify(launcher.actions[0].run());
            finishScoped({ok:true,value:{uri:"file:///home/user/B/Assets"}});
            compare(opened,"file:///home/user/B/Assets");
            compare(model.page,"");
        }
        function test_scoped_search_reserves_before_generation_notification() {
            const root = "/home/user/Assets";
            colors.favoriteFolders = [root];
            chooseScope("scoped-files");
            search.text = "model";
            let attempted = false, nested = null;
            const reenter = () => {
                if (attempted) return;
                attempted = true;
                nested = launcher.startScopedSearch(launcher.scopedGeneration, launcher.scopedQuery);
            };
            launcher.scopedGenerationChanged.connect(reenter);
            try {
                verify(launcher.actions[0].run());
                verify(attempted);
                compare(nested, false);
                verify(launcher.scopedBusy);
            } finally {
                launcher.scopedGenerationChanged.disconnect(reenter);
            }
            const row = {root:root,path:root+"/model.blend",kind:"file"};
            finishScoped({ok:true,value:{rows:[row],limited:false,skipped:0,failedRoots:0}});
            tryVerify(() => !launcher.scopedBusy);
            compare(launcher.scopedRows.length, 1);
        }
        function test_scoped_rows_notification_cannot_publish_old_summary() {
            const root = "/home/user/Assets";
            colors.favoriteFolders = [root];
            chooseScope("scoped-files");
            search.text = "model";
            verify(launcher.actions[0].run());
            let changed = false;
            const reenter = () => {
                if (changed || !launcher.scopedRows.length) return;
                changed = true;
                search.text = "other";
            };
            launcher.scopedRowsChanged.connect(reenter);
            try {
                const row = {root:root,path:root+"/model.blend",kind:"file"};
                finishScoped({ok:true,value:{rows:[row],limited:false,skipped:0,failedRoots:0}});
                tryVerify(() => !launcher.scopedBusy);
                verify(changed);
                compare(launcher.scopedQuery, "other");
                compare(launcher.scopedRows.length, 0);
                compare(launcher.scopedMessage, "");
            } finally {
                launcher.scopedRowsChanged.disconnect(reenter);
            }
        }
        function test_scoped_search_discards_stale_actions_and_replies() {
            const root="/home/user/Assets";
            colors.favoriteFolders=[root];
            chooseScope("scoped-files");
            search.text="model";
            const request=findChild(launcher,"launcherScopedRequest");
            const row={root:root,path:root+"/model.blend",kind:"file"};
            const response={ok:true,value:{rows:[row],limited:false,skipped:0,failedRoots:0}};
            verify(launcher.actions[0].run());
            search.text="other";
            search.text="model";
            finishScoped(response);
            compare(launcher.scopedRows.length,0);
            verify(!request.running);
            verify(launcher.actions[0].run());
            finishScoped(response);
            const stale=launcher.actions[0];
            verify(stale.run());
            colors.favoriteFolders=[];
            colors.favoriteFolders=[root];
            let opened="";
            launcher.openScopedUri=uri=>{opened=uri;return true;};
            finishScoped({ok:true,value:{uri:"file:///home/user/Assets"}});
            compare(opened,"");
            verify(!stale.run());
            verify(launcher.actions[0].run());
            finishScoped({ok:true,value:{rows:[Object.assign({}, row, {root:"/tmp"})],limited:false,skipped:0,failedRoots:0}});
            compare(launcher.scopedRows.length,0);
            verify(launcher.actions[0].run());
            model.page="controls";
            finishScoped(response);
            compare(launcher.scopedRows.length,0);
        }
        function finishRecent(result, code) {
            const request = findChild(launcher, "launcherRecentRequest");
            const worker = findChild(request, "bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify(result);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(code, 0);
            tryVerify(() => !request.running);
        }
        function test_recent_file_search_is_explicit_and_opens_selected_file() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            fixture.width = 320;
            fixture.height = 420;
            let opened = "";
            launcher.openRecentUri = uri => { opened = uri; return true; };
            const request = findChild(launcher, "launcherRecentRequest");
            search.text = "blender";
            verify(!request.running);
            search.text = "최근 파일";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(launcher, "recentSearching", true);
            compare(launcher.recentQuery, "");
            verify(!request.running);
            search.text = "한글";
            tryVerify(() => request.running);
            compare(findChild(request, "bridgeWorker").command.slice(-2), ["search", "한글"]);
            const row = {id: "a".repeat(64), name: "한글.blend", folder: "/home/user/Documents", canOpen: true};
            finishRecent({ok:true, value:{rows:[row]}}, 0);
            tryCompare(launcher, "enterTarget", "action");
            compare(launcher.actions[0].label, row.name);
            const action = findChild(launcher, "quickAction-0");
            verify(action.height >= 48);
            verify(action.width <= fixture.width);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => action.activeFocus);
            keyClick(Qt.Key_Return);
            verify(request.running);
            compare(findChild(request, "bridgeWorker").command.slice(-4), ["resolve-search", row.id, "file", "한글"]);
            finishRecent({ok:true, value:{uri:"file:///home/user/Documents/test.blend"}}, 0);
            compare(opened, "");
            compare(model.page, "apps");
            verify(launcher.selectRecent(launcher.recentRows[0],launcher.recentGeneration));
            const expected = "file:///home/user/Documents/%ED%95%9C%EA%B8%80.blend";
            finishRecent({ok:true, value:{uri:expected}}, 0);
            compare(opened, expected);
            compare(model.page, "");
        }
        function test_recent_rows_notification_restarts_latest_query() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            const request = findChild(launcher, "launcherRecentRequest");
            const worker = findChild(request, "bridgeWorker");
            search.text = "최근 파일: old";
            tryCompare(launcher, "recentQuery", "old");
            tryVerify(() => request.running, 2000);
            let changed = false;
            const reenter = () => {
                if (changed || !launcher.recentRows.length) return;
                changed = true;
                search.text = "최근 파일: new";
            };
            launcher.recentRowsChanged.connect(reenter);
            try {
                const row = {id:"a".repeat(64),name:"old.blend",folder:"/home/user",canOpen:true};
                finishRecent({ok:true,value:{rows:[row]}}, 0);
                verify(changed);
                compare(launcher.recentQuery, "new");
                compare(launcher.recentRows.length, 0);
                compare(launcher.recentLoaded, false);
                compare(launcher.recentMessage, "최근 파일을 찾는 중…");
                tryVerify(() => request.running, 2000);
                compare(worker.command.slice(-2), ["search", "new"]);
                finishRecent({ok:true,value:{rows:[]}}, 0);
                compare(launcher.recentLoaded, true);
                compare(launcher.recentMessage, "최근 파일 · 0개");
            } finally {
                launcher.recentRowsChanged.disconnect(reenter);
            }
        }
        function test_recent_failure_notification_cannot_overwrite_new_query() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            const request = findChild(launcher, "launcherRecentRequest");
            const worker = findChild(request, "bridgeWorker");
            search.text = "최근 파일: old";
            tryCompare(launcher, "recentQuery", "old");
            tryVerify(() => request.running, 2000);
            let changed = false;
            const reenter = () => {
                if (changed || !launcher.recentFailed) return;
                changed = true;
                search.text = "최근 파일: new";
            };
            launcher.recentFailedChanged.connect(reenter);
            try {
                finishRecent({ok:false,message:"obsolete failure"}, 1);
                verify(changed);
                compare(launcher.recentQuery, "new");
                compare(launcher.recentFailed, false);
                compare(launcher.recentMessage, "최근 파일을 찾는 중…");
                tryVerify(() => request.running, 2000);
                compare(worker.command.slice(-2), ["search", "new"]);
                finishRecent({ok:true,value:{rows:[]}}, 0);
                compare(launcher.recentLoaded, true);
                compare(launcher.recentMessage, "최근 파일 · 0개");
            } finally {
                launcher.recentFailedChanged.disconnect(reenter);
            }
        }
        function test_recent_file_search_discards_stale_search_and_open_replies() {
            launcher.searchScope = "";
            model.standaloneMode = true;
            let opened = "";
            launcher.openRecentUri = uri => { opened = uri; return true; };
            const request = findChild(launcher, "launcherRecentRequest");
            search.text = "최근 파일: old";
            tryCompare(launcher, "recentQuery", "old");
            tryVerify(() => request.running, 2000, "direct entry into recent search must start the first request");
            const old = {id:"a".repeat(64), name:"old.blend", folder:"/home/user", canOpen:true};
            const current = {id:"b".repeat(64), name:"new.sh", folder:"/home/user", canOpen:false};
            search.text = "최근 파일: new";
            finishRecent({ok:true, value:{rows:[old]}}, 0);
            compare(launcher.recentRows.length, 0);
            tryVerify(() => request.running);
            compare(findChild(request, "bridgeWorker").command.slice(-2), ["search", "new"]);
            finishRecent({ok:true, value:{rows:[current]}}, 0);
            compare(launcher.recentRows.length, 1);
            compare(launcher.actions[0].hint, "폴더 열기 · /home/user");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(request.running);
            compare(findChild(request, "bridgeWorker").command.slice(-4), ["resolve-search", current.id, "folder", "new"]);
            search.text = "firefox";
            finishRecent({ok:true, value:{uri:"file:///home/user"}}, 0);
            compare(opened, "");
            compare(model.page, "apps");
            compare(launcher.recentRows.length, 0);
            verify(!launcher.recentSearching);
        }
        function test_literal_folder_path_is_explicit_and_stale_rows_do_not_open() {
            launcher.searchScope = "";
            search.text = "폴더: ~/Work/Blender #1";
            tryCompare(launcher,"fileSearching",true);
            compare(grid.count,0);
            compare(launcher.actions.length,1);
            const stale=launcher.actions[0];
            search.text="folder: ~/Work/CaseSensitive";
            stale.run();
            compare(model.openedPlaces.length,0);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces,["folder:~/Work/CaseSensitive"]);
            model.filePlaceBusy=true;
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces.length,1);
            model.filePlaceBusy=false;
            search.text="폴더: ~/../etc";
            tryCompare(launcher,"noResults",true);
            verify(!findChild(launcher,"noResultsSettings").visible);
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces.length,1);
            search.text="폴더: ~/" + "x".repeat(search.maximumLength);
            tryCompare(launcher,"noResults",true);
            keyClick(Qt.Key_Return);
            compare(model.openedPlaces.length,1);
            verify(!launcher.openFolderPath(launcher.folderQuery));
            search.text="파일: ~/Work";
            compare(launcher.actions.length,0);
            search.text="폴더: ~/Work";
            keyClick(Qt.Key_Escape);
            verify(!launcher.fileSearching);
        }
        function finishTrash(result, code) {
            const request = findChild(launcher,"trashRequest");
            const worker = findChild(request,"bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify(result);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(code,0);
            tryVerify(() => !request.running);
        }
        function test_trash_navigation_is_explicit_and_recovers_from_failure() {
            launcher.searchScope = "";
            search.text = "휴지통 비우기";
            verify(!launcher.actions.some(row => row.label === "휴지통 열기"));
            search.text = "휴지통";
            tryCompare(launcher,"enterTarget","action");
            compare(launcher.actions[0].label,"휴지통 열기");
            const request = findChild(launcher,"trashRequest");
            verify(!request.running,"typing never launches a file manager");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            verify(request.running);
            compare(findChild(request,"bridgeWorker").command.slice(-1),["open-trash"]);
            compare(launcher.openTrash(),false,"duplicate request is rejected");
            finishTrash({ok:false,error:"trash-open-failed"},1);
            compare(model.page,"apps");
            verify(findChild(launcher,"trashOpenStatus").visible);
            keyClick(Qt.Key_Return);
            search.text = "firefox";
            finishTrash({ok:true,value:{requested:true}},0);
            compare(model.page,"apps","an old result must not close the new search");
            search.text = "trash";
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            finishTrash({ok:true,value:{requested:true}},0);
            compare(model.page,"");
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
        function test_search_recovers_wrong_layout_and_typo() {
            launcher.searchScope = "";
            for (const pair of [["vkdlf", "org.kde.dolphin"], ["friefox", "firefox"]]) {
                model.page = "apps";
                Quickshell.testLastLaunch = "";
                search.text = pair[0];
                tryCompare(grid, "count", 1);
                compare(launcher.entries[0].id, pair[1]);
                compare(launcher.enterTarget, "app");
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(Quickshell, "testLastLaunch", pair[1]);
                tryCompare(model, "page", "");
            }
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
            search.text = "설정: ㄱㄲ";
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
        function test_standalone_settings_command_keeps_app_tiles_and_refuses_stale_results() {
            model.standaloneMode = true;
            withApps([{id: "thirdparty", name: "Settings Manager", keywords: [], categories: ["Settings"]}], () => {
                search.text = "Settings";
                tryCompare(grid, "count", 1);
                compare(launcher.enterTarget, "action");
                const action = launcher.actions[0];
                compare(action.destination, "settings//");
                search.text = "Settings Manager";
                action.run();
                compare(model.page, "apps");
                search.text = "설정";
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                tryCompare(model, "page", "settings");
                compare(Quickshell.testLastLaunch, "");
            });
        }
        function test_everyday_settings_routes_reject_old_queries_and_lost_capabilities() {
            let focused = "";
            model.focusSetting = target => { focused = target; };
            model.standaloneMode = true;
            model.recordingTool = {};
            model.sessionExtras = {};
            model.audioState = {outputSelectionAvailable:true,outputNodes:[{}],sourceNodes:[{}]};
            for (const [query,target] of [["화면 녹화","screenRecordingToggle"],["클립보드 기록","clipboardCurrent"],
                    ["타이머 설정","timerCurrent"],["소리 출력","audioOutputPicker"],["소리 입력","audioInputPicker"],
                    ["앱별 음량","audioDevicesToggle"],["키보드 테스트","inputCheckToggle"],["화면 켜 두기","keepAwakeCurrent"]]) {
                model.page = "apps";
                search.text = "설정: " + query;
                const action = launcher.actions.find(row=>row.destination === "settings//" + target);
                verify(!!action, query);
                search.text = "설정: 글꼴";
                action.run();
                compare(model.page,"apps");
                search.text = "설정: " + query;
                launcher.actions.find(row=>row.destination === "settings//" + target).run();
                compare(model.page,"settings");
                compare(focused,target);
                compare(model.shellTimer.started,0);
                compare(Quickshell.testLastLaunch,"");
            }
            model.page = "apps";
            search.text = "설정: 화면 녹화";
            const stale = launcher.actions.find(row=>row.destination === "settings//screenRecordingToggle");
            model.recordingTool = null;
            stale.run();
            compare(model.page,"apps");
            verify(!launcher.actions.some(row=>row.destination === "settings//screenRecordingToggle"));
        }
        function test_quiet_search_never_starts_focus_and_respects_capability() {
            let focused = "";
            model.focusSetting = target => { focused = target; };
            model.device = {dnd: {enabled: false}};
            for (const query of ["방해 금지", "방해금지", "dnd", "알림 일시 중지", "do not disturb"]) {
                model.page = "apps";
                search.text = query;
                compare(launcher.actions[0].label, "방해 금지");
                compare(launcher.enterTarget, "action");
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Return);
                compare(model.page, "controls");
                compare(focused, "dndToggle");
                compare(model.shellTimer.started, 0);
            }
            model.page = "apps";
            search.text = "방해 금지";
            const stale = launcher.actions[0];
            model.device = null;
            focused = "";
            stale.run();
            compare(model.page, "apps");
            compare(focused, "");
            verify(!launcher.actions.some(row => row.label === "방해 금지"));
            compare(model.shellTimer.started, 0);
            search.text = "집중";
            verify(launcher.actions[0].label.includes("집중 시작"));
        }
        function test_input_settings_search_only_navigates_and_checks_availability() {
            let focused = "";
            model.focusSetting = target => { focused = target; };
            for (const pair of [["단축키", "kcm_keys"], ["keyboard layout", "kcm_keyboard"],
                               ["마우스", "kcm_mouse"], ["trackpad", "kcm_touchpad"]]) {
                model.page = "apps";
                model.modules = [];
                search.text = "설정: " + pair[0];
                const destination = "controls//" + pair[1];
                verify(!launcher.actions.some(row => row.destination === destination));
                model.modules = [pair[1]];
                const action = launcher.actions.find(row => row.destination === destination);
                verify(!!action, destination);
                model.modules = [];
                action.run();
                compare(model.page, "apps", "a stale search result is refused");
                model.modules = [pair[1]];
                launcher.actions.find(row => row.destination === destination).run();
                compare(model.page, "controls");
                compare(focused, pair[1]);
                compare(Quickshell.testLastLaunch, "");
                model.page = "apps";
                search.text = pair[0];
                verify(launcher.settingRows.some(row => row.destination === "controls//" + pair[1]));
                model.standaloneMode = true;
                verify(!launcher.settingRows.some(row => row.destination === destination));
                model.standaloneMode = false;
            }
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
        function test_exact_accessibility_search_uses_navigation_not_motion_studio() {
            launcher.searchScope = "";
            search.text = "움직임 줄이기";
            tryCompare(launcher, "enterTarget", "action");
            compare(launcher.actions[0].label, "움직임 줄이기");
            verify(!launcher.actions.some(row => row.destination === "motion//"));
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "appearance");
            compare(model.customization,"behavior");
            compare(model.customizationTarget,"reducedMotionToggle");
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
        function appButton(recent) {
            model.appLauncher = delayed;
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            colors.recentApps = ["org.kde.kate", "firefox"];
            const name = recent ? "recentApp-1"
                                : "appTile-" + launcher.entries.findIndex(row => row.id === "firefox");
            tryVerify(() => !!findChild(launcher, name));
            const button = findChild(launcher, name);
            waitForRendering(launcher);
            verify(button.visible && button.enabled);
            compare(button.Accessible.name, "Firefox");
            return button;
        }
        function tileAndRecent() {
            return [{tag: "tile", recent: false}, {tag: "recent", recent: true}];
        }
        function test_touch_tap_only_launches_data() { return tileAndRecent(); }
        function test_touch_tap_only_launches(data) {
            const button = appButton(data.recent);
            const menu = findChild(launcher, "appContextMenu");
            const finger = touchEvent(button);
            const x = button.width / 2, y = button.height / 2;
            finger.press(0, button, x, y).commit();
            wait(Math.max(1, Math.round(Qt.styleHints.mousePressAndHoldInterval / 16)));
            finger.release(0, button, x, y).commit();
            tryCompare(model, "page", "");
            compare(Quickshell.testLastLaunch, "firefox");
            compare(delayed.receipts.length, 1);
            const opened = menu.visible;
            if (opened) {
                menu.close();
                tryCompare(menu, "visible", false);
            }
            verify(!opened, "touch must not also synthesize a context action");
        }
        function test_touch_hold_only_opens_menu_data() { return tileAndRecent(); }
        function test_touch_hold_only_opens_menu(data) {
            const button = appButton(data.recent);
            const menu = findChild(launcher, "appContextMenu");
            const finger = touchEvent(button);
            const x = button.width / 2, y = button.height / 2;
            finger.press(0, button, x, y).commit();
            try {
                tryCompare(menu, "opened", true);
            } finally {
                finger.release(0, button, x, y).commit();
            }
            compare(launcher.menuSource, button);
            compare(delayed.receipts.length, 0);
            compare(model.page, "apps");
            menu.close();
            tryCompare(menu, "visible", false);
        }
        function test_middle_click_new_window_data() { return tileAndRecent(); }
        function test_middle_click_new_window(data) {
            model.runningIds = ["firefox"];
            delayed.dispatchedId = "firefox";
            const button = appButton(data.recent);
            mouseClick(button, button.width / 2, button.height / 2, Qt.MiddleButton);
            compare(standalone.requests, []);
            compare(Quickshell.testLastLaunch, "firefox");
            compare(delayed.receipts.length, 1);
            compare(model.page, "");
            compare(colors.recentApps, ["org.kde.kate", "firefox"]);
            delayed.receipts[0]("dispatched");
            compare(colors.recentApps, ["firefox", "org.kde.kate"]);
        }
        function test_middle_drag_cancels_even_after_return_data() { return tileAndRecent(); }
        function test_middle_drag_cancels_even_after_return(data) {
            const button = appButton(data.recent);
            const x = button.width / 2, y = button.height / 2;
            mousePress(button, x, y, Qt.MiddleButton);
            mouseMove(button, button.width + Qt.styleHints.startDragDistance, y, -1, Qt.MiddleButton);
            mouseMove(button, x, y, -1, Qt.MiddleButton);
            mouseRelease(button, x, y, Qt.MiddleButton);
            compare(delayed.receipts.length, 0);
            compare(model.page, "apps");
            verify(!findChild(launcher, "appContextMenu").visible);
        }
        function test_stale_pointer_release_data() { return tileAndRecent(); }
        function test_stale_pointer_release(data) {
            const button = appButton(data.recent);
            const point = button.mapToItem(fixture, button.width / 2, button.height / 2);
            mousePress(fixture, point.x, point.y, Qt.MiddleButton);
            if (data.recent)
                colors.recentApps = ["firefox", "org.kde.kate"];
            else {
                model.page = "";
                model.page = "apps";
            }
            mouseRelease(fixture, point.x, point.y, Qt.MiddleButton);
            compare(Quickshell.testLastLaunch, "");
            compare(delayed.receipts.length, 0);
            compare(model.page, "apps");
        }
        function test_right_click_context_does_not_launch_data() { return tileAndRecent(); }
        function test_right_click_context_does_not_launch(data) {
            const button = appButton(data.recent);
            const menu = findChild(launcher, "appContextMenu");
            const forget = findChild(launcher, "forgetRecentAppAction");
            mouseClick(button, button.width / 2, button.height / 2, Qt.RightButton);
            tryCompare(menu, "opened", true);
            compare(launcher.menuSource, button);
            compare(launcher.menuEntry.id, "firefox");
            verify(forget.visible && forget.enabled);
            mouseClick(forget);
            tryCompare(menu, "opened", false);
            tryCompare(colors, "recentApps", ["org.kde.kate"]);
            compare(delayed.receipts.length, 0);
            compare(Quickshell.testLastLaunch, "");
            compare(model.page, "apps");
        }
        function test_recent_dispatch_skips_only_cold_ordinary_click_data() { return tileAndRecent(); }
        function test_recent_dispatch_skips_only_cold_ordinary_click(data) {
            const button = appButton(data.recent);
            let tracked = 0;
            model.trackLaunch = () => { ++tracked; };
            delayed.dispatchedId = "firefox";
            mouseClick(button);
            compare(delayed.receipts.length, 0);
            compare(tracked, 0);
            compare(colors.recentApps, ["org.kde.kate", "firefox"]);
            compare(model.page, "");

            model.page = "apps";
            model.runningIds = ["firefox"];
            mouseClick(button);
            compare(standalone.requests, [["activate", "0x2"]]);
            standalone.receipt(true);
            compare(colors.recentApps, ["firefox", "org.kde.kate"]);
            compare(delayed.receipts.length, 0);
        }
        function test_modified_app_activation_data() { return tileAndRecent(); }
        function test_modified_app_activation(data) {
            const button = appButton(data.recent);
            button.forceActiveFocus(Qt.TabFocusReason);
            for (const key of [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select]) {
                for (const modifier of [Qt.ControlModifier, Qt.ShiftModifier, Qt.AltModifier, Qt.MetaModifier]) {
                    verify(button.activeFocus);
                    keyClick(key, modifier);
                    compare(delayed.receipts.length, 0, "modified key: " + key + "/" + modifier);
                }
            }
            compare(model.page, "apps");
            keyClick(Qt.Key_Select);
            compare(delayed.receipts.length, 1);
            compare(Quickshell.testLastLaunch, "firefox");
        }
        function test_delayed_history_data() {
            return [{tag:"refused", outcome:"failed"}, {tag:"unknown", outcome:"unknown"},
                    {tag:"clear", change:"clear"}, {tag:"off-on", change:"disable"},
                    {tag:"forget-target", change:"firefox"}, {tag:"forget-other", change:"org.kde.kate"}];
        }
        function test_delayed_history(data) {
            const history = ["org.kde.dolphin", "org.kde.kate", "firefox"];
            colors.recentApps = history.slice();
            model.appLauncher = delayed;
            launcher.launch(app("firefox"));
            compare(colors.recentApps, history, "sending the request must not promote an old row");
            compare(delayed.receipts.length, 1);
            model.page = "apps";
            let expected = history;
            if (data.change === "clear" || data.change === "disable") {
                launcher.recentClearTarget = history.slice();
                launcher.recentDisableRequested = data.change === "disable";
                verify(launcher.applyRecentClear());
                if (data.change === "disable") {
                    compare(colors.recentAppsRecording, false);
                    colors.setOption("recentAppsRecording", true);
                }
                expected = [];
            } else if (data.change) {
                verify(launcher.forgetRecent({id:data.change, ids:history.slice()}));
                expected = data.change === "firefox" ? ["org.kde.dolphin", "org.kde.kate"]
                                                      : ["firefox", "org.kde.dolphin"];
            }
            delayed.receipts[0](data.outcome || "accepted");
            compare(colors.recentApps, expected, "a late result cannot undo the user's changes");
        }
        function test_recording_disabled_and_reenabled_after_page_destruction() {
            model.appLauncher = delayed;
            const page = shortLived.createObject(fixture);
            page.launch(app("firefox"));
            page.destroy();
            wait(0);
            compare(delayed.receipts.length, 1);
            colors.setOption("recentAppsRecording", false);
            colors.setOption("recentAppsRecording", true);
            delayed.receipts[0]("accepted");
            compare(colors.recentApps, []);
        }
        function test_late_acceptance_preserves_click_order_and_pending_edits() {
            model.appLauncher = delayed;
            colors.editingOptions = {recentApps: ["org.kde.dolphin"], pinnedApps: ["firefox"]};
            launcher.launch(app("firefox"));
            model.page = "apps";
            launcher.launch(app("org.kde.kate"));
            compare(delayed.receipts.length, 2);
            delayed.receipts[1]("dispatched");
            compare(colors.editingOptions.recentApps, ["org.kde.kate", "org.kde.dolphin"]);
            delayed.receipts[0]("accepted");
            compare(colors.editingOptions.recentApps, ["org.kde.kate", "firefox", "org.kde.dolphin"]);
            compare(colors.editingOptions.pinnedApps, ["firefox"]);
            compare(colors.recentApps, [], "nothing saved yet");
        }
        function test_native_focus_still_works_with_history_disabled() {
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            model.runningIds = ["firefox"];
            colors.recentAppsRecording = false;
            launcher.launch(app("firefox"));
            compare(standalone.requests, [["activate", "0x2"]]);
            compare(model.page, "");
            if (standalone.receipt) standalone.receipt(true);
            compare(colors.recentApps, []);
            compare(Quickshell.testLastLaunch, "");
        }
        function test_running_app_waits_for_its_native_activation_result() {
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            model.runningIds = ["firefox"];
            const before = ["org.kde.kate", "firefox"];
            colors.recentApps = before.slice();
            for (const ok of [false, true]) {
                model.page = "apps";
                standalone.receipt = null;
                const index = launcher.entries.findIndex(row => row.id === "firefox");
                const tile = findChild(launcher, "appTile-" + index);
                verify(!!tile && tile.visible);
                waitForRendering(launcher);
                mouseClick(tile, 35, 55);
                compare(model.page, "");
                compare(colors.recentApps, before);
                verify(typeof standalone.receipt === "function");
                standalone.receipt(ok);
                compare(colors.recentApps, ok ? ["firefox", "org.kde.kate"] : before);
            }
            compare(standalone.requests, [["activate","0x2"], ["activate","0x2"]]);
            compare(Quickshell.testLastLaunch, "", "a focus refusal must not start a second instance");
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
            compare(pin.text, "앱 바가 가득 찼습니다 (8/8)");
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
        function test_search_timer_preserves_existing_session() {
            model.shellTimer.running = true;
            search.text = "10m";
            compare(launcher.actions[0].label, "현재 타이머 보기");
            let target = "";
            model.focusSetting = name => { target = name; };
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "controls");
            compare(target, "timerCurrent");
            compare(model.shellTimer.started, 0);
            model.page = "apps";
            model.shellTimer.running = false;
            model.shellTimer.finished = true;
            compare(launcher.actions[0].label, "현재 타이머 보기");
            const stale = launcher.actions[0];
            model.shellTimer.finished = false;
            stale.run();
            compare(model.shellTimer.started, 0);
            compare(model.page, "controls");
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
        function app(id) { return launcher.searchIndex.find(record => record.entry.id === id).entry; }
        function test_plain_search_lists_settings_below_apps_and_only_navigates() {
            withApps([{id: "font.viewer", name: "글꼴 보기", genericName: "", keywords: [], categories: ["Utility"]}], () => {
                search.text = "글꼴";
                tryCompare(grid, "count", 1);
                compare(launcher.actions.length, 0);
                compare(launcher.settingRows.length, 1);
                compare(launcher.enterTarget, "app", "apps keep Enter");
                waitForPolish(launcher);
                const row = findChild(launcher, "settingResult-0");
                const frame = findChild(launcher, "appGridFrame");
                tryVerify(() => row.mapToItem(launcher, 0, 0).y >= frame.y + frame.height);
                verify(frame.height >= 136, "the app tile keeps its height");
                verify(row.mapToItem(launcher, 0, 0).y < frame.y + frame.height + 40, "directly below the apps");
                search.forceActiveFocus(Qt.TabFocusReason);
                keyClick(Qt.Key_Down);
                tryVerify(() => grid.currentItem && grid.currentItem.children[0].activeFocus);
                keyClick(Qt.Key_Down);
                verify(row.activeFocus);
                keyClick(Qt.Key_Up);
                tryVerify(() => grid.currentItem.children[0].activeFocus);
                mouseClick(row);
                compare(model.customization, "appearance");
                compare(model.customizationTarget, "fontSelector");
                compare(activated.count, 1);
                compare(activated.signalArguments[0][2], "fontSelector");
                compare(Quickshell.testLastLaunch, "");
            });
        }
        function test_enter_opens_the_first_setting_when_nothing_else_matches() {
            let focused = "";
            model.focusSetting = target => { focused = target; };
            search.text = "와이파이";
            compare(launcher.enterTarget, "setting");
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "controls");
            compare(focused, "wifiToggle");
            focused = "";
            model.page = "apps";
            model.refuse = true;
            keyClick(Qt.Key_Return);
            compare(focused, "", "a refused page is not asked to focus");
            model.refuse = false;
        }
        function test_brightness_follows_the_device() {
            const reads = model.deviceState.reads;
            search.text = "밝기";
            verify(model.deviceState.reads > reads, "searching asks about devices");
            compare(launcher.settingRows.length, 0);
            model.device = {brightness: null};
            compare(launcher.settingRows.length, 0);
            model.device = {brightness: 40};
            compare(launcher.settingRows[0].label, "화면 밝기");
            search.text = "설정: 밝기";
            compare(launcher.actions[0].label, "화면 밝기");
        }
        function test_settings_entry_browses_all_and_keeps_namespace_when_cleared() {
            fixture.width = 400;
            fixture.height = 650;
            chooseScope("settings");
            tryCompare(launcher, "settingsSearching", true);
            verify(launcher.actions.length > 20);
            verify(!findChild(launcher, "categoryStrip").visible);
            compare(findChild(launcher, "settingsResultCount").text, "설정 " + launcher.actions.length + "개");
            search.text = "최근 파일";
            compare(launcher.actions[0].label, "최근 파일");
            model.focusSetting = target => { model.customizationTarget = target; };
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(model.page, "controls");
            compare(model.customizationTarget, "recentFilesToggle");
            model.page = "apps";
            search.text = "settings: no-such-setting";
            compare(findChild(launcher, "noResultsText").text, "맞는 설정이 없습니다.");
            keyClick(Qt.Key_Escape);
            compare(search.text, "");
            verify(launcher.settingsSearching);
            verify(launcher.actions.length > 20);
            keyClick(Qt.Key_Escape);
            verify(!launcher.settingsSearching);
            verify(findChild(launcher, "categoryStrip").visible);
        }
        function test_browsing_settings_scrolls_within_the_sheet() {
            fixture.height = 500;
            search.text = "설정:";
            verify(launcher.actions.length > 20);
            waitForPolish(launcher);
            const scroll = findChild(launcher, "actionScroll");
            tryVerify(() => scroll.contentHeight > scroll.height);
            verify(scroll.y + scroll.height <= launcher.height + 1);
            search.forceActiveFocus(Qt.TabFocusReason);
            const count = launcher.actions.length;
            for (let index = 0; index < count; index++) keyClick(Qt.Key_Down);
            const last = findChild(launcher, "quickAction-" + (count - 1));
            verify(last.activeFocus);
            verify(scroll.contentY > 0, "the focused row is scrolled into view");
        }
        function test_running_apps_are_shown_instead_of_started_again() {
            let tracked = 0;
            model.trackLaunch = () => { tracked += 1; };
            model.taskMonitor = plasma;
            model.runningIds = ["firefox"];
            launcher.launch(app("firefox"));
            compare(JSON.stringify(plasma.requests), JSON.stringify([["firefox", "7", false]]));
            compare(Quickshell.testLastLaunch, "");
            compare(tracked, 0);
            compare(model.page, "");
            compare(colors.recentApps[0], "firefox");
        }
        function test_standalone_focuses_the_window_on_this_output_or_says_why_not() {
            model.standaloneMonitor = true;
            model.taskMonitor = standalone;
            model.runningIds = ["firefox"];
            launcher.launch(app("firefox"));
            compare(JSON.stringify(standalone.requests), JSON.stringify([["activate", "0x2"]]));
            if (standalone.receipt) standalone.receipt(true);
            compare(model.page, "");
            model.page = "apps";
            standalone.accepts = false;
            launcher.launch(app("firefox"));
            compare(model.page, "apps", "the library stays open");
            verify(model.notice !== "");
            compare(Quickshell.testLastLaunch, "");
        }
        function test_new_window_is_offered_only_for_running_apps() {
            model.taskMonitor = plasma;
            launcher.menuEntry = app("firefox");
            const item = findChild(launcher, "newWindowAction");
            compare(item.offered, false);
            compare(item.height, 0);
            model.runningIds = ["firefox"];
            compare(item.offered, true);
            verify(item.height > 0);
            item.triggered();
            compare(Quickshell.testLastLaunch, "firefox");
            compare(plasma.requests.length, 0);
            launcher.menuEntry = null;
        }
        function test_new_launches_are_tracked_with_a_retry_that_outlives_the_page() {
            const calls = [];
            const retried = [];
            model.trackLaunch = (id, name, retry) => { calls.push([id, name, retry]); };
            model.launchPinned = row => { retried.push(row.entry.id + ":" + row.running); };
            const page = shortLived.createObject(fixture);
            page.launch(app("firefox"));
            compare(Quickshell.testLastLaunch, "firefox");
            compare(calls.length, 1);
            compare(calls[0][0], "firefox");
            page.destroy();
            wait(0);
            calls[0][2]();
            compare(retried.join(), "firefox:");
        }
        function test_empty_search_mascot_tracks_results_without_launching() {
            search.text = "zzqqxx";
            const mascot = findChild(launcher, "launcherEmptyMascot");
            verify(mascot !== null);
            tryCompare(launcher, "noResults", true);
            compare(mascot.mood, "curious");
            verify(mascot.presentationActive);
            verify(!mascot.celebrating);
            search.text = "firefox";
            tryCompare(launcher, "noResults", false);
            compare(mascot.presentationActive, false);
            compare(model.page, "apps");
        }
        function test_no_results_offers_recovery() {
            search.text = "zzqqxx";
            const actions = findChild(launcher, "noResultsActions");
            tryCompare(actions, "visible", true);
            waitForPolish(launcher);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            const clearButton = findChild(launcher, "noResultsClear");
            verify(clearButton.activeFocus);
            mouseClick(clearButton);
            compare(search.text, "");
            verify(search.activeFocus);
            compare(actions.visible, false);
            search.text = "zzqqxx";
            waitForPolish(launcher);
            mouseClick(findChild(launcher, "noResultsSettings"));
            compare(search.text, "", "no syntax is written into the field");
            verify(search.activeFocus);
            compare(launcher.searchScope, "settings");
            compare(launcher.settingsSearching, true);
            verify(findChild(launcher, "settingsResultCount").visible);
            verify(launcher.actions.length > 20);
            compare(actions.visible, false);
            search.text = "글꼴";
            compare(launcher.actions[0].label, "글꼴");
            search.text = "zzqqxx";
            compare(findChild(launcher, "noResultsText").text, "맞는 설정이 없습니다.");
            compare(findChild(launcher, "noResultsSettings").visible, false);
            keyClick(Qt.Key_Escape);
            compare(search.text, "");
            compare(launcher.searchScope, "settings", "the first Esc only clears");
            keyClick(Qt.Key_Escape);
            compare(launcher.searchScope, "");
            compare(model.page, "apps");
            launcher.findInSettings();
            waitForPolish(launcher);
            chooseScope("");
            compare(launcher.searchScope, "");
            verify(search.activeFocus);
        }
        function test_wallpaper_queries_open_only_the_standalone_page() {
            model.standaloneMode = true;
            for (const prefix of ["", "설정: "]) {
                for (const query of ["바탕화면", "마시멜로 위치", "배경 그림", "리본 배경"]) {
                    launcher.replaceSearch(prefix + query);
                    const destinations = launcher.actions.concat(launcher.settingRows).map(row => row.destination);
                    compare(destinations, ["wallpaper//"]);
                    compare(launcher.enterTarget, "action");
                    keyClick(Qt.Key_Return);
                    tryCompare(model, "page", "wallpaper");
                    model.page = "apps";
                }
            }
            launcher.setSearchScope("settings", "배경 그림");
            const stale = launcher.actions[0];
            model.standaloneMode = false;
            stale.run();
            compare(model.page, "apps");
            for (const scope of ["", "settings"]) {
                for (const query of ["바탕화면", "마시멜로 위치", "배경 그림", "리본 배경", "wallpaper", "배경"]) {
                    launcher.setSearchScope(scope, query);
                    verify(!launcher.actions.concat(launcher.settingRows).some(row => row.destination === "wallpaper//"));
                }
            }
            compare(model.page, "apps");
        }
        function test_weather_and_widget_routes_keep_their_existing_destinations() {
            for (const standaloneMode of [false, true]) {
                model.standaloneMode = standaloneMode;
                for (const query of ["날씨", "날씨 정보", "배경", "weather", "wallpaper", "설정: 날씨"]) {
                    launcher.replaceSearch(query);
                    compare(launcher.actions[0].destination, "weather//");
                    const rows = launcher.actions.concat(launcher.settingRows);
                    compare(rows.filter(row => row.destination === "weather//").length, 1);
                    keyClick(Qt.Key_Return);
                    tryCompare(model, "page", "weather");
                    model.page = "apps";
                }
                launcher.replaceSearch("바탕 화면 카드");
                keyClick(Qt.Key_Return);
                tryCompare(model, "page", "appearance");
                compare(model.customization, "widgets");
                model.page = "apps";
            }
        }
        function test_each_destination_is_listed_once() {
            model.captureReady = true;
            for (const query of ["위젯", "바탕 화면 카드", "테마", "날씨", "모션", "아일랜드", "진행 중인 일",
                    "프리셋", "저장한 꾸밈", "아이콘", "캡처", "설정", "모양"]) {
                search.text = query;
                verify(launcher.actions.length > 0, query + " is still found");
                const places = launcher.actions.concat(launcher.settingRows).map(row => row.destination).filter(Boolean);
                compare(places.length, new Set(places).size, query + ": " + places.join(", "));
            }
        }
        function test_inline_clear_keeps_the_search_field_width() {
            const clear = findChild(launcher, "clearLauncherSearch");
            compare(search.placeholderText, "앱 이름을 입력하세요");
            verify(!clear.visible);
            verify(waitForPolish(launcher));
            const width = search.width;
            search.text = "a";
            tryCompare(clear, "visible", true);
            compare(search.width, width);
            verify(clear.width >= 48);
            mouseClick(clear);
            compare(search.text, "");
            verify(search.activeFocus);
        }
        function test_search_scope_opens_recent_file_search_without_a_prefix() {
            model.standaloneMode = true;
            const trigger = findChild(launcher, "searchScopeControl");
            trigger.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryCompare(trigger.popup, "opened", true);
            const index = trigger.model.findIndex(choice => choice.id === "recent");
            for (let i = 0; i < index; i++) keyClick(Qt.Key_Down);
            compare(trigger.highlightedIndex, index);
            keyClick(Qt.Key_Return);
            tryCompare(trigger.popup, "opened", false);
            tryVerify(() => search.activeFocus && launcher.activeScope === "recent");
            compare(search.text, "");
            compare(search.placeholderText, "파일 이름을 입력하세요");
            search.text = "한글";
            compare(launcher.recentQuery, "한글");
            keyClick(Qt.Key_Escape);
            compare(search.text, "");
            verify(launcher.recentSearching);
            keyClick(Qt.Key_Escape);
            verify(!launcher.recentSearching);
            compare(model.page, "apps");
        }

        function test_empty_search_keeps_information_and_actions_in_order_on_a_short_sheet() {
            fixture.width = 280;
            fixture.height = 240;
            colors.typeScale = {caption: 18, control: 22, body: 24};
            search.text = "zzqqxx";
            const message = findChild(launcher, "noResultsText");
            const clear = findChild(launcher, "noResultsClear");
            const settings = findChild(launcher, "noResultsSettings");
            tryVerify(() => message.visible && clear.visible && settings.visible);
            verify(waitForRendering(launcher));
            verify(search.width - search.leftPadding - search.rightPadding >= 60,
                   "the compact toolbar leaves room for the query and the clear target");
            verify(!findChild(launcher, "categoryStrip").visible);
            const messageEnd = message.mapToItem(launcher, 0, message.height).y;
            compare(clear.mapToItem(launcher, 0, 0).y >= messageEnd, true);
            verify(clear.height >= 48 && settings.height >= 48);
            verify(settings.mapToItem(launcher, settings.width, 0).x <= launcher.width);
            fixture.height = 204;
            waitForPolish(launcher);
            search.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Down);
            tryVerify(() => clear.activeFocus);
            keyClick(Qt.Key_Right);
            tryVerify(() => settings.activeFocus
                && settings.mapToItem(launcher, 0, settings.height).y <= launcher.height);
            colors.typeScale = {caption: 13, control: 15, body: 16};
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
