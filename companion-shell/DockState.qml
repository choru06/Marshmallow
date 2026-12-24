// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "motion.js" as Motion
import "ReachLayout.js" as Reach
import "DockEntries.js" as DockEntries
import "LauncherLogic.js" as LauncherLogic
import "app-icons" as Artwork
import "app-launch" as AppLaunch

Scope {
    id: scene
    // Shell services and sibling surfaces are supplied by the per-output host.
    required property var host
    required property var legacyWindowState
    required property var startHintTimer
    required property bool sheetVisible
    required property var sheetItem
    required property bool actionRunning
    readonly property alias panelMotion: sheetStyle
    required property DockScene dockPanel

    required property var targetScreen
    required property var theme

    property var startupReveal: null
    function finishStartup() { if (startupReveal) startupReveal.finish(); }
    MotionStyle { id: sheetStyle; theme: scene.theme; channel: "sheet" }

    property string page: ""
    // All source coordinates are output-local logical pixels. Do not assume
    // Wayland exposes a globally positioned native window.
    property rect sheetSourceRect: Qt.rect(0, 0, 0, 0)
    property real sheetSourceRadius: 0
    function captureSheetSource(origin) {
        sheetSourceRect = Qt.rect(0, 0, 0, 0);
        sheetSourceRadius = 0;
        if (page !== "") return;
        let rect, corner;
        if (origin === "lead" || origin === "status") {
            const chip = scene.host.chipSourceGeometry(origin);
            if (!chip) return;
            rect = chip.rect;
            corner = chip.corner;
        } else if ((origin === "dock-apps" || origin === "dock-windows") && dockPanel.visible
                && dockPanel.bodyVisible && panelMotion.spatial && panelMotion.resolved.sheetSharedElement > 0) {
            const bounds = dockPanel.buttonGeometry(origin);
            rect = bounds.rect;
            corner = bounds.corner;
        }
        if (Motion.validSharedRect(rect, targetScreen.width, targetScreen.height)) {
            sheetSourceRect = rect;
            sheetSourceRadius = Math.max(0, Math.min(corner, rect.width / 2, rect.height / 2));
        }
    }

    property bool calendarOpen: false
    property string initialQuery: ""
    property int sessionExtrasRequest: 0
    property bool fullscreenWindow: false
    property string activeAppId: ""

    property string islandNotice: ""
    property string actionMessage: ""

    function retireStartHint() {
        if (theme.startHintShown !== true && typeof theme.setOption === "function") theme.setOption("startHintShown", true);
    }

    readonly property var runningIds: standaloneMonitor ? taskMonitor.appIds : scene.legacyWindowState && scene.legacyWindowState.appIds ? scene.legacyWindowState.appIds : []

    // One feedback endpoint for this output and its library. The root owns
    // the execution queue, so neither closing a sheet nor removing an output
    // interrupts an already accepted request. Isolated scenes use a local queue.
    property var sharedAppLauncher: null
    property alias appLauncher: pinnedLauncher
    AppLaunch.AppLauncher {
        id: pinnedLauncher
        sharedLauncher: scene.sharedAppLauncher
        visibleAppIds: scene.runningIds
        dark: scene.theme.isDark === true
        onLaunchFailed: (appId, appName, message) => scene.handleLaunchFailure(appId, appName, message)
    }
    function togglePinned(entry) {
        // The pending list, so two quick pins keep both.
        const pending = theme.editingOptions && Array.isArray(theme.editingOptions.pinnedApps) ? theme.editingOptions.pinnedApps : theme.pinnedApps;
        let pins = (pending || []).slice();
        const at = DockEntries.pinIndex(pins,entry,Artwork.AppIcons.entries,Artwork.AppIcons.exactEntries);
        // A pin whose app is no longer installed has no dock icon to unpin, so
        // it must not hold one of the eight places against a visible app.
        const known = Artwork.AppIcons.entries || {};
        if (at < 0 && pins.length >= 8 && Object.keys(known).length > 0)
            pins = pins.filter(id => !!DockEntries.resolveEntry(id,known,Artwork.AppIcons.exactEntries));
        if (at >= 0) pins.splice(at, 1);
        else if (pins.length < 8) pins.push(entry.id);
        else {
            // The same limit the app library explains; the dock says it on the island.
            scene.host.showNotice("앱 바에는 앱을 여덟 개까지 고정할 수 있습니다.");
            return;
        }
        theme.setOption("pinnedApps", pins);
    }
    function launchPinned(row, source, retry) {
        // Publish the actual visible delegate BEFORE hiding the dock.
        // KWin owns the minimize/restore animation and can ignore the hint.
        if (row.running && source && dockShown && dockPanel.windowAnchorEnabled
                && taskMonitor && typeof taskMonitor.publishAppAnchor === "function")
            taskMonitor.publishAppAnchor(row.running, outputRect, source);
        dismissDock();
        // An app that is already open comes to the front instead of starting again.
        // Plasma's task model also cycles its windows and minimizes the one in front.
        if (row.running) {
            if (standaloneMonitor) {
                if (!taskMonitor.activateApp(row.running, outputRect, scene, targetScreen ? targetScreen.name : null))
                    scene.host.showNotice("창 전환을 시작할 수 없습니다.");
                return;
            }
            const shown = taskMonitor && typeof taskMonitor.activateApp === "function"
                ? taskMonitor.activateApp(row.running, outputRect)
                : !!scene.legacyWindowState && scene.legacyWindowState.activateApp(row.running);
            if (shown) return;
        }
        const entry = row.entry;
        const menuRetry = row.menuRetry === true;
        // A second ordinary press can arrive before a detached app maps its
        // first window. Preserve the original feedback, anchor and retry.
        if (!row.running && !menuRetry && retry !== true
                && typeof pinnedLauncher.hasRecentDispatch === "function"
                && pinnedLauncher.hasRecentDispatch(entry.id)) return;
        if (!pinnedLauncher.hasPendingProfile(entry.id)) scene.trackFirstLaunch(row,source);
        scene.trackLaunch(entry.id, entry.name, () => scene.launchPinned(
            {entry: entry, pinned: row.pinned, running: "", menuRetry: menuRetry}, null, true));
        // A deliberate retry is a fresh request from its original surface.
        // Ordinary dock launches never participate in the drawer's history.
        if (menuRetry && typeof pinnedLauncher.launchWithResult === "function")
            pinnedLauncher.launchWithResult(entry, scene.theme.styleApps, scene.theme.flavour,
                LauncherLogic.recentAppReceipt(scene.theme, entry.id));
        else pinnedLauncher.launch(entry, scene.theme.styleApps, scene.theme.flavour);
    }

    readonly property bool dockPinned: theme.dockAutoHide === false
    // Apps with a window asking for attention. Plasma's task model reports
    // them; a monitor that does not leaves the list empty.
    readonly property var attentionIds: taskMonitor && Array.isArray(taskMonitor.attentionIds) ? taskMonitor.attentionIds : []
    // Whether a window's application ID belongs to this dock row.
    function rowIsApp(row, appId) {
        if (!row || !row.entry) return false;
        const entry = DockEntries.resolveEntry(appId, Artwork.AppIcons.entries,
            scene.exactAppIds ? Artwork.AppIcons.exactEntries : null);
        return !!entry && entry.id === row.entry.id;
    }

    // Per-output dock access to the shared standalone or Plasma task model.
    property var taskMonitor: null
    readonly property bool standaloneMonitor: !!taskMonitor && taskMonitor.standalone === true
    readonly property bool exactAppIds: standaloneMonitor && taskMonitor.exactAppIds === true

    readonly property var runningCounts: taskMonitor && taskMonitor.appCounts ? taskMonitor.appCounts : ({})
    // One bounded in-memory observation per output. Only a permanently
    // visible dock can safely publish a new task's delegate after launch.
    property var pendingLaunchAnchor: null
    readonly property bool launchAnchorAvailable: dockPinned && dockShown && !fullscreenWindow
        && page==="" && dockPanel.windowAnchorEnabled && !!taskMonitor
        && typeof taskMonitor.publishAppAnchor==="function"
    function clearLaunchAnchor() {
        pendingLaunchAnchor=null;
        if (launchAnchorExpiry) launchAnchorExpiry.stop();
    }
    function anchorCounts(desktopId,wireId) {
        // The wire hint stays folded; the observation uses the exact app.
        const counts = Object.create(null);
        counts[wireId] = appIsRunning(desktopId) ? 1 : 0;
        return counts;
    }
    function trackFirstLaunch(row,source) {
        clearLaunchAnchor();
        const id=Motion.launchAnchorId(row && row.entry && row.entry.id);
        // The existing task geometry protocol uses folded IDs. It cannot
        // distinguish case-colliding desktop entries, so omit only that hint.
        if (id && Artwork.AppIcons.entries[id] === null) return;
        if(!launchAnchorAvailable || !source || !source.visible || !id || row.running
            || Motion.launchAnchorDecision({id:id,until:Date.now()+5000},anchorCounts(row.entry.id,id),Date.now(),true)!=="wait")
            return;
        pendingLaunchAnchor={id:id,desktopId:String(row.entry.id),until:Date.now()+5000,source:source,monitor:taskMonitor,
            output:[outputRect.x,outputRect.y,outputRect.width,outputRect.height]};
        launchAnchorExpiry.restart();
    }
    function observeLaunchAnchor() {
        const request=pendingLaunchAnchor;
        if(!request) return;
        const decision=Motion.launchAnchorDecision(request,anchorCounts(request.desktopId,request.id),Date.now(),launchAnchorAvailable
            && request.monitor===taskMonitor && JSON.stringify(request.output)===JSON.stringify(
                [outputRect.x,outputRect.y,outputRect.width,outputRect.height]));
        if(decision==="wait") return;
        clearLaunchAnchor();
        if(decision!=="observed") return;
        const source=request.source;
        if(!source || !source.visible || !source.row || !source.row.entry || source.row.entry.id!==request.desktopId
            || Artwork.AppIcons.entries[request.id]===null || Motion.launchAnchorId(source.row.entry.id)!==request.id
            || source.width<=0 || source.height<=0) return;
        const point=source.mapToItem(dockPanel.pinnedViewport,0,0);
        if(![point.x,point.y,source.width,source.height].every(Number.isFinite)
            || point.x<0 || point.y<0 || point.x+source.width>dockPanel.pinnedViewport.width+0.01
            || point.y+source.height>dockPanel.pinnedViewport.height+0.01) return;
        taskMonitor.publishAppAnchor(request.id,outputRect,source);
    }
    onExactAppIdsChanged: {
        observeLaunchAnchor();
        settleLaunch();
    }
    onRunningCountsChanged: {
        observeLaunchAnchor();
        settleLaunch();
    }
    onLaunchAnchorAvailableChanged: if (!launchAnchorAvailable) clearLaunchAnchor()
    onTaskMonitorChanged: {
        clearLaunchAnchor();
        if (scene.host.standaloneMode) scene.host.refreshWindows();
    }
    onOutputRectChanged: clearLaunchAnchor()
    Timer {
        id: launchAnchorExpiry
        objectName: "dockLaunchAnchorExpiry"
        interval: 5000
        repeat: false
        onTriggered: scene.clearLaunchAnchor()
    }
    // Opening an app says so on the island whether or not the dock stays up.
    // The notice clears when the app is running; after launchFeedbackTimeout
    // without it, the island says so and offers to try again. The library
    // calls trackLaunch(appId, name, retry) for its own launches; `retry` is a
    // function or a launchable entry (default: the app's known entry).
    property int launchFeedbackTimeout: 10000
    property var pendingLaunch: null
    readonly property var dockPinOrder: (theme.editingOptions && Array.isArray(theme.editingOptions.pinnedApps)
        ? theme.editingOptions.pinnedApps : theme.pinnedApps) || []
    function appIsRunning(appId) {
        const id = String(appId || "");
        if (!id) return false;
        const entries = Artwork.AppIcons.entries || {};
        const exact = Artwork.AppIcons.exactEntries;
        const matches = (open, allowExact) => {
            const raw = String(open);
            const key = raw.toLowerCase();
            if (!allowExact && entries[key] === null) return false;
            // Keep this feedback predicate usable independently of the dock.
            const entry = allowExact && exact && Object.prototype.hasOwnProperty.call(exact, raw)
                ? exact[raw] : Object.prototype.hasOwnProperty.call(entries, key) ? entries[key] : null;
            if (entry) return entry.id === id;
            if (Object.prototype.hasOwnProperty.call(entries, key)) return false;
            return raw === id;
        };
        return (scene.runningIds || []).some(open => matches(open, scene.exactAppIds))
            || Object.keys(runningCounts).some(open => Number(runningCounts[open]) > 0
                && matches(open, scene.exactAppIds));
    }
    function quotedAppName(name) { return "‘" + name + "’"; }
    function launchRetryAction(request) {
        return {kind: "launch", label: "다시 시도", name: quotedAppName(request.name) + " 실행 다시 시도",
                run: () => scene.retryLaunch(request)};
    }
    function trackLaunch(appId, name, retry) {
        const id = String(appId || "");
        if (!id || appIsRunning(id)) return false;
        if (pinnedLauncher.hasPendingProfile(appId)) {
            // A second output may ask for the same launch; do not create a
            // second window observation, retry action or animation anchor.
            if (!pendingLaunch) scene.host.showNotice(quotedAppName(name || appId)
                + (pinnedLauncher.profileWindowWaitRemaining(appId) > 0 ? " 창을 기다리는 중…" : " 실행 준비 중…"));
            return false;
        }
        const label = String(name || appId);
        pendingLaunch = {id: id, desktopId: String(appId), name: label, retry: retry || null,
                         notice: quotedAppName(label) + " 여는 중…"};
        scene.host.showNotice(pendingLaunch.notice);
        launchFeedback.interval = Math.max(1000, launchFeedbackTimeout);
        launchFeedback.restart();
        return true;
    }
    function cancelLaunchFeedback() {
        const request = pendingLaunch;
        pendingLaunch = null;
        launchFeedback.stop();
        if (request && islandNotice === request.notice) islandNotice = "";
    }
    // A queued App Lab request can finish after the user has started a
    // different app. Never clear that newer app's geometry or feedback.
    function handleLaunchFailure(appId, appName, message) {
        const desktopId = String(appId || "");
        if (!desktopId) return;
        const id = desktopId;
        if (pendingLaunchAnchor && pendingLaunchAnchor.desktopId === desktopId) clearLaunchAnchor();
        const request = pendingLaunch && pendingLaunch.desktopId === desktopId ? pendingLaunch : null;
        if (request) cancelLaunchFeedback();
        const label = String(appName || appId);
        const detail = quotedAppName(label) + ": " + String(message || qsTr("앱을 열지 못했습니다."));
        // Preserve another app's pending timer and retry. The error identifies
        // its own app even when the island is showing a more recent launch.
        if (request && !appIsRunning(id))
            scene.host.showNotice(detail, launchRetryAction(request));
        else
            scene.host.showNotice(detail);
    }
    function handleLaunchUnknown(appId, appName) {
        const desktopId = String(appId || "");
        if (!desktopId) return;
        if (pendingLaunchAnchor && pendingLaunchAnchor.desktopId === desktopId) clearLaunchAnchor();
        if (pendingLaunch && pendingLaunch.desktopId === desktopId) cancelLaunchFeedback();
        // A lost reply is not proof that the application failed to start.
        if (!appIsRunning(desktopId))
            scene.host.showNotice(quotedAppName(appName || desktopId) + ": 실행 여부를 확인하지 못했습니다. 열린 창을 확인해 주세요.");
    }
    function settleLaunch() {
        if (pendingLaunch && appIsRunning(pendingLaunch.id)) cancelLaunchFeedback();
    }
    function retryLaunch(request) {
        if (!request || appIsRunning(request.id) || pinnedLauncher.hasPendingProfile(request.desktopId || request.id)) return;
        if (typeof request.retry === "function") {
            request.retry();
            return;
        }
        const id = request.desktopId || request.id;
        const exact = Artwork.AppIcons.exactEntries || {};
        const folded = (Artwork.AppIcons.entries || {})[String(id).toLowerCase()];
        const entry = request.retry && request.retry.id ? request.retry : exact[id] || folded;
        if (!entry || String(entry.id) !== id) return;
        dismissDock();
        trackLaunch(entry.id, request.name, request.retry);
        pinnedLauncher.launch(entry, scene.theme.styleApps, scene.theme.flavour);
    }
    Timer {
        id: launchFeedback
        objectName: "dockLaunchFeedback"
        repeat: false
        onTriggered: {
            const request = scene.pendingLaunch;
            if (!request) return;
            if (!scene.appIsRunning(request.desktopId || request.id) && pinnedLauncher.hasPendingProfile(request.desktopId)) {
                // The helper is still preparing the app; absence of a window
                // is not a failed launch. The transport owns its deadline.
                // Avoid another full ten-second interval if the timer fires
                // slightly before the shared observation reservation expires.
                launchFeedback.interval = 1000;
                launchFeedback.restart();
                if (!scene.islandNotice || scene.islandNotice === request.notice)
                    scene.host.showNotice(request.notice);
                return;
            }
            scene.pendingLaunch = null;
            if (scene.appIsRunning(request.desktopId || request.id)) {
                if (scene.islandNotice === request.notice) scene.islandNotice = "";
                return;
            }
            // Direct execution can also succeed without a visible window.
            // Only explicit launch failures should say the app failed to start.
            scene.host.showNotice(scene.quotedAppName(request.name) + " 창을 확인하지 못했습니다. 열린 창을 확인해 주세요.",
                                  scene.launchRetryAction(request));
        }
    }
    onRunningIdsChanged: settleLaunch()
    Connections {
        target: pinnedLauncher
        function onLaunchOutcomeUnknown(appId, appName) { scene.handleLaunchUnknown(appId, appName); }
        function onProfileLaunchAccepted(appId) {
            if (scene.pendingLaunch && scene.pendingLaunch.desktopId === appId) {
                const request = scene.pendingLaunch;
                const notice = scene.quotedAppName(request.name) + " 창을 기다리는 중…";
                scene.pendingLaunch = Object.assign({}, request, {notice: notice});
                if (scene.islandNotice === request.notice) scene.host.showNotice(notice);
                launchFeedback.interval = Math.max(1000, scene.launchFeedbackTimeout);
                launchFeedback.restart(); // Give the new window its full observation interval.
            }
        }
    }
    // Moves a pinned app one place toward the start (-1) or the end (+1).
    function movePinned(entry, step) {
        const pins = dockPinOrder.slice();
        const at = DockEntries.pinIndex(pins,entry,Artwork.AppIcons.entries,Artwork.AppIcons.exactEntries);
        const to = at + step;
        if (at < 0 || to < 0 || to >= pins.length) return false;
        pins.splice(to, 0, pins.splice(at, 1)[0]);
        theme.setOption("pinnedApps", pins);
        return true;
    }

    readonly property bool canCloseApps: !!taskMonitor && typeof taskMonitor.closeApp === "function" && (!standaloneMonitor || taskMonitor.canClose)
    readonly property rect outputRect: Qt.rect(Number(targetScreen.x) || 0, Number(targetScreen.y) || 0,
                                               Number(targetScreen.width) || 0, Number(targetScreen.height) || 0)
    // Where the open sheet was asked for: "lead" from the top-left app chip.
    property string sheetOrigin: ""
    function launchNewWindow(entry) {
        if (!entry) return;
        dismissDock();
        pinnedLauncher.launch(entry, scene.theme.styleApps, scene.theme.flavour);
    }
    function closeAppWindows(row,source) {
        // Publish the existing native hint for local windows before close.
        // Applications can still display unsaved-work dialogs; no effect is forced.
        if(row && row.running && source && dockShown && dockPanel.windowAnchorEnabled
                && taskMonitor && typeof taskMonitor.publishAppAnchor==="function")
            taskMonitor.publishAppAnchor(row.running,outputRect,source);
        dismissDock();
        if (!row || !row.running || !canCloseApps || !(standaloneMonitor ? taskMonitor.closeApp(row.running, scene) : taskMonitor.closeApp(row.running)))
            scene.host.showNotice("닫을 창이 없습니다.");
    }
    function toggleDock() {
        if (dockRequested && dockShown && page === "") {
            dismissDock();
            return;
        }
        showDockFromControls(true);
    }
    // Only one output shows a sheet: both would ask for exclusive keyboard
    // focus. Opening one here closes the other output's, unless an operation
    // there (두 창 나란히) must finish first. Shared through shell.qml.
    property var sheetOwner: null
    function followSheetOwner() {
        if (!sheetOwner) return;
        if (page !== "") sheetOwner.owner = scene;
        else if (sheetOwner.owner === scene) sheetOwner.owner = null;
    }
    Connections {
        target: scene
        function onPageChanged() { scene.followSheetOwner(); }
    }
    Connections {
        target: scene.sheetOwner
        function onOwnerChanged() {
            if (scene.sheetOwner.owner && scene.sheetOwner.owner !== scene && scene.page !== "") scene.closeSheet();
        }
    }
    // A pinned dock still hides over a fullscreen app and returns from the bottom edge.
    readonly property bool dockAutomatic: !dockPinned || fullscreenWindow
    property bool dockRequested: false
    property bool dockKeyboard: false
    property bool dockKeyboardGrant: false
    property bool dockPending: false
    property bool dockPendingKeyboard: false
    property bool dockTouch: false
    readonly property bool gesturesEnabled: theme.touchGesturesEnabled !== false

    readonly property int floatingChipInset: 8
    function floatingChipGeometry(leading, bodyWidth, shadowPadding) {
        return {x: leading ? floatingChipInset : shadowPadding, y: floatingChipInset,
            windowWidth: bodyWidth + floatingChipInset + shadowPadding};
    }
    readonly property string reachHand: Reach.hand(theme.reachHand)
    onReachHandChanged: if (dockPanel) dockPanel.cancelGestures()
    Connections {
        target: scene.targetScreen
        function onWidthChanged() { if (scene.dockPanel) scene.dockPanel.cancelGestures(); }
        function onHeightChanged() { if (scene.dockPanel) scene.dockPanel.cancelGestures(); }
    }

    readonly property bool dockShown: !dockAutomatic || (dockRequested && page === "")
    readonly property bool dockProtected: dockKeyboardGrant || (dockPanel && dockPanel.inputHeld)
    function revealDock(keyboard, touch) {
        finishStartup();
        if (page !== "" || scene.sheetVisible || scene.host.notificationBusy) return;
        dockTouch = touch === true;
        dockKeyboard = keyboard === true;
        dockKeyboardGrant = dockKeyboard;
        dockRequested = true;
        if (dockKeyboard) {
            Qt.callLater(focusDockApp);
            releaseKeyboard.restart();
        }
    }
    function focusDockApp() {
        if (dockKeyboardGrant && dockShown)
            dockPanel.focusApps();
    }
    function dismissDock() {
        dockRequested = false;
        dockKeyboard = false;
        dockKeyboardGrant = false;
    }
    function switchWorkspace(actionName) {
        const shortcut=Motion.workspaceShortcut(actionName);
        if(!shortcut || !scene.host.shortcuts.includes(shortcut) || scene.actionRunning || scene.host.actionQueue.length>0)
            return false;
        dismissDock();
        scene.host.runAction("shortcut",shortcut);
        return true;
    }
    function showHome() {
        if (!scene.host.homeAction || scene.actionRunning) return;
        dismissDock();
        scene.host.runAction("home", "");
    }
    function showDockFromControls(keyboard) {
        if (scene.host.notificationBusy || (scene.sheetItem && scene.sheetItem.operationBusy)) return;
        dockPendingKeyboard = keyboard !== false;
        dockPending = true;
        page = "";
        Qt.callLater(finishDockReveal);
    }
    function finishDockReveal() {
        if (!dockPending || scene.sheetVisible) return;
        dockPending = false;
        revealDock(dockPendingKeyboard, false);
    }
    Timer {
        interval: 1600
        running: scene.dockAutomatic && scene.dockRequested && !scene.dockProtected
        onTriggered: scene.dismissDock()
    }
    Timer {
        id: releaseKeyboard
        interval: 180
        onTriggered: {
            scene.focusDockApp();
            scene.dockKeyboardGrant = false;
        }
    }
    Connections {
        target: scene.dockPanel ? scene.dockPanel.focusWindow : null
        function onActiveChanged() { if (scene.dockKeyboardGrant) Qt.callLater(scene.focusDockApp); }
    }

    // Opens a sheet unless an operation on this output must finish first.
    // Returns whether the sheet opened.
    function openPage(name, origin) {
        finishStartup();
        if (scene.host.notificationBusy || (scene.sheetItem && scene.sheetItem.operationBusy)) return false;
        scene.host.rememberFocusReturn();
        if (!scene.host.pullCommitting) captureSheetSource(origin);
        scene.host.collapseIsland();
        dockPending = false;
        dismissDock();
        sheetOrigin = typeof origin === "string" ? origin : "";
        page = name;
        // The first-start hint has done its job once anything is opened.
        if (scene.startHintTimer.running) { scene.startHintTimer.stop(); islandNotice = ""; }
        retireStartHint();
        // Opening the guide is not reading it: Tips.qml marks it seen once
        // the user picks one of its actions or says "다 봤어요".
        actionMessage = "";
        if (name === "windows") scene.host.refreshWindows();
        if (name !== "controls") {
            calendarOpen = false;
            sessionExtrasRequest = 0;
        }
        return true;
    }
    // The same request again closes the sheet: a shortcut, or a second tap.
    function togglePage(name, origin) {
        if (page === name) return closeSheet();
        return openPage(name, origin);
    }
    // A refused open leaves no calendar or search text behind for a later one.
    function openCalendar() {
        if (openPage("controls")) calendarOpen = true;
    }
    function openAppSearch(text) {
        initialQuery = text;
        if (!openPage("apps")) initialQuery = "";
    }
    // Like every other way of closing, this waits for a busy operation (두 창 나란히).
    function closeSheet() {
        if (scene.host.notificationBusy || (scene.sheetItem && scene.sheetItem.operationBusy)) return false;
        page = "";
        return true;
    }
}
