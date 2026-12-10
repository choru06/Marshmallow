pragma ComponentBehavior: Bound
import QtQuick
import "motion.js" as Motion
import "ReachLayout.js" as Reach
import QtQuick.Controls as QQC
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import "design.js" as Design
import "ActionQueue.js" as ActionQueue
import "ListSync.js" as ListSync
import "DockEntries.js" as DockEntries
import "DockCandy.js" as DockCandy
import "FavoriteFolderLogic.js" as Folders
import "icons/Fluent.js" as Fluent
import "app-icons" as Artwork
import "app-launch" as AppLaunch
import "standalone" as StandaloneUi
import "standalone/StandaloneLogic.js" as StandaloneLogic

Scope {
    id: scene
    required property var targetScreen
    required property var theme
    required property var clock
    required property var capabilityMonitor
    property var startupReveal: null
    function finishStartup() { if (startupReveal) startupReveal.finish(); }
    MotionStyle { id: panelMotion; theme: scene.theme; channel: "sheet" }
    property bool blurAvailable: false
    function backdropColor(available, role) {
        return typeof theme.backdropColor === "function" ? theme.backdropColor(available, role) : theme.surfaceColor(available, role);
    }
    readonly property bool panelBlurAvailable: blurAvailable && backdropColor(true, "panel").a < 1
    readonly property bool dockBlurAvailable: blurAvailable && backdropColor(true, "dock").a < 1
    readonly property color panelColor: backdropColor(panelBlurAvailable, "panel")
    readonly property color dockColor: backdropColor(dockBlurAvailable, "dock")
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
        if ((origin === "lead" && lead.visible) || (origin === "status" && top.visible)) {
            const left = origin === "lead";
            const body = left ? leadBody : statusBody;
            const owner = left ? lead : top;
            const bounds = body.mapToItem(null, Qt.rect(0, 0, body.width, body.height));
            const windowX = left ? owner.margins.left : targetScreen.width - owner.width - owner.margins.right;
            rect = Qt.rect(windowX + bounds.x, owner.margins.top + bounds.y, bounds.width, bounds.height);
            corner = body.radius * bounds.height / body.height;
        } else if ((origin === "dock-apps" || origin === "dock-windows") && dock.visible && dockBody.visible
                && panelMotion.spatial && panelMotion.resolved.sheetSharedElement > 0) {
            const button = origin === "dock-apps" ? dockApps : dockWindows;
            const a = button.mapToItem(dockBody.parent, 0, 0);
            const b = button.mapToItem(dockBody.parent, button.width, button.height);
            rect = Qt.rect((targetScreen.width - dock.width) / 2 + a.x,
                targetScreen.height - dock.height + a.y, b.x - a.x, b.y - a.y);
            corner = button.curve;
        }
        if (Motion.validSharedRect(rect, targetScreen.width, targetScreen.height)) {
            sheetSourceRect = rect;
            sheetSourceRadius = Math.max(0, Math.min(corner, rect.width / 2, rect.height / 2));
        }
    }
    property string appearanceSection: "appearance"
    // A control a settings search result asked the open sheet to focus. One
    // shot: Surface clears it once used, and a page change or close drops it.
    property string pendingSettingTarget: ""
    property string displayedPage: ""
    onPageChanged: {
        if (page !== "controls") cancelDisplayIdentification();
        pendingSettingTarget = "";
        cancelFilePlace();
        if (page !== "wallpaper" && !wallpaperPicking) wallpaperPickerMessage = "";
        if (page !== "") displayedPage = page;
        // "프리셋을 적용했습니다." belongs to the sheet it was shown on, not to the next one.
        else {
            sessionExtrasRequest = 0;
            if (typeof theme.dismissNotice === "function") theme.dismissNotice();
        }
        if (deviceState) deviceState.watch(scene, page === "controls" || page === "appearance");
        if (page !== "" && (!capabilitiesComplete || (standaloneMode && page === "controls"))) probeCapabilities();
    }
    readonly property var shortcuts: capabilityMonitor.state.shortcuts
    readonly property string homeAction: capabilityMonitor.state.homeAction
    readonly property var modules: capabilityMonitor.state.modules
    // The bridge's verified session actions, plus "lock" (and "suspend" with
    // the bridge's permission) when the Marshmallow lock is the provider.
    readonly property var bridgeSessionActions: capabilityMonitor.state.session
    readonly property bool nativeSuspendReady: capabilityMonitor.state.nativeSuspend
    // standalone/LockRouter.qml, shared by every output (standalone only).
    property var lockRouter: null
    readonly property bool nativeLockEffective: standaloneMode && !!lockRouter && lockRouter.nativeEffective === true
    property var sessionActions: StandaloneLogic.lockSessionActions(bridgeSessionActions, nativeLockEffective, nativeSuspendReady)
    readonly property bool captureReady: capabilityMonitor.state.capture
    property bool calendarOpen: false
    property var captureTool: null
    property var recordingTool: null
    property var remoteTool: null
    property string toolTab: "units"
    function openTools(tab) {
        if (["units", "ratio", "color", "date", "text", "world", "split", "zones",
             "profiles", "overview", "window-search", "navigator", "palette", "random"].includes(tab)) toolTab = tab;
        openPage("tools");
    }
    // Capture is shared by every output (CaptureState in shell.qml). Each
    // output reports when its own sheet, dock, island and focus have settled.
    readonly property bool sheetOperationBusy: notificationBusy || (!!content.item && content.item.operationBusy === true)
    CaptureSurface {
        captureState: scene.captureTool
        // A window arrangement or notification hand-off on this output is never
        // interrupted; CaptureState refuses to start or fails while it runs.
        operationBusy: scene.sheetOperationBusy
        // Device changes queued before the capture finish first, in order.
        actionBusy: action.running || scene.actionQueue.length > 0 || (scene.standaloneMonitor && scene.taskMonitor.actionBusy)
        panelVisible: scene.page !== "" || overlay.visible
        // The pinned dock is intentionally part of the desktop capture.
        dockVisible: dock.bubbleShown || (scene.dockAutomatic && (scene.dockShown || dockTransition.running))
        islandExpanded: island.expanded
        islandResizing: island.morphing
        focusHeld: scene.shellHeld
        focusReturning: releaseHold.running
    }
    Connections {
        target: scene.captureTool
        function onHideRequested() {
            // Respect this output's own busy operation instead of clearing its page.
            if (scene.sheetOperationBusy) return;
            scene.page = "";
            scene.dockPending = false;
            scene.dismissDock();
            dock.hideBubble();
            island.collapse();
        }
        function onCompleted(result) {
            const tool = scene.captureTool;
            if (result && result.ok === true && tool.lastCapture) {
                // Freeze the exact saved result, not whatever was captured later.
                const savedPath = result.value.path;
                scene.showNotice(tool.statusText, {
                    kind: "capture", label: "열기", name: "저장한 스크린샷 열기",
                    run: () => {
                        scene.captureOpenPending = tool.openCapture("file", savedPath);
                        if (!scene.captureOpenPending)
                            scene.showNotice("지금은 파일을 열 수 없습니다. 캡처 패널에서 다시 시도하세요.");
                    }
                });
            } else scene.showNotice(tool.errorMessage || tool.statusText);
        }
        function onOpeningChanged() {
            const tool = scene.captureTool;
            if (tool.opening) {
                // Opened from one screen: the same offer leaves the others.
                if (scene.islandNoticeAction && scene.islandNoticeAction.kind === "capture") scene.islandNotice = "";
            } else if (scene.captureOpenPending) {
                scene.captureOpenPending = false;
                if (tool.errorMessage) scene.showNotice(tool.errorMessage);
            }
        }
    }
    Connections {
        target: scene.remoteTool
        function onHideRequested() {
            if (scene.sheetOperationBusy) return;
            scene.page = "";
            scene.dockPending = false;
            scene.dismissDock();
            dock.hideBubble();
            island.collapse();
        }
        function onNotified(message) {
            if (message) scene.showNotice(message);
        }
    }
    property var windows: []
    Connections {
        target: scene.standaloneMonitor ? scene.taskMonitor : null
        function onWindowsChanged() { scene.refreshWindows(); }
        function onConnectionMessageChanged() { scene.refreshWindows(); }
        function onActionBusyChanged() { if (!scene.taskMonitor.actionBusy) Qt.callLater(scene.nextAction); }
        function onRadioSlotsChanged() { Qt.callLater(scene.nextAction); }
        function onParallelRadioActionsChanged() { Qt.callLater(scene.nextAction); }
        function onRadioGenerationChanged() { Qt.callLater(scene.nextAction); }
        function onRadioServiceEpochsChanged() { Qt.callLater(scene.nextAction); }
        function onDeviceActionFinished(owner, verb, result) {
            if (owner !== scene || !scene.nativeRadioTokens[verb]) return;
            scene.finishRadioSlot(verb,result);
        }
        function onBtPairingReplied(owner, verb, ok, message) {
            if (owner === scene) scene.btPairingReplied(verb, ok, message);
        }
        function onActionFinished(owner, verb, ok, message) {
            if (owner !== scene) return;
            if (!ok) { scene.actionMessage = message; scene.showNotice(message); }
            else if (verb === "activate" && scene.page === "windows") scene.closeSheet();
            else if (verb === "move-workspace" || verb === "move-workspace-ref") scene.showNotice("작업공간 이동 요청을 전달했습니다.");
            else if (verb === "focus-workspace") scene.showNotice("작업공간 전환 요청을 전달했습니다.");
        }
    }
    readonly property bool pairingVerified: capabilityMonitor.state.pairing
        && (!standaloneMode || Quickshell.env("MARSHMALLOW_COMPOSITOR") === "kwin")
    property bool pairingRequested: false
    property string initialQuery: ""
    readonly property bool windowStateModule: capabilityMonitor.state.windowState
    required property var shellFocus
    required property var shellTimer
    required property var deviceState
    property var sessionExtras: null
    property string focusReturnKey: ""
    ClipboardPasteGate {
        id: pasteGate
        allowed: !!scene.sessionExtras && scene.sessionExtras.automaticPaste && scene.sessionExtras.recording
        eligibleValues: scene.sessionExtras ? scene.sessionExtras.history : []
        activeKey: scene.taskMonitor ? String(scene.taskMonitor.activeKey || "") : ""
        shellFocused: scene.shellFocused || scene.shellHeld
        onMessageChanged: if (message) scene.showNotice(message)
    }
    function rememberFocusReturn() {
        if (page === "") focusReturnKey = taskMonitor && !shellHeld ? String(taskMonitor.activeKey || "") : "";
    }
    function pastePrevious(value) {
        if (!sessionExtras || !sessionExtras.recording || !sessionExtras.automaticPaste || !sessionExtras.history.includes(value)) return;
        // Expiry can clear the history while handling this very input.
        if (sessionExtras.copy(value) === false) return;
        if (!pasteGate.arm(focusReturnKey, value)) {
            showNotice("이전 창을 확인할 수 없어 복사만 했습니다. 직접 붙여넣으세요.");
            return;
        }
        if (!closeSheet()) pasteGate.cancel("열린 작업이 끝나면 다시 시도하세요.");
    }
    readonly property var trayParentWindow: overlay
    property int sessionExtrasRequest: 0
    property int sessionExtrasSerial: 0
    property bool sessionExtrasFocusRequested: false
    function openSessionExtras(keyboard) {
        if (!sessionExtras || !openPage("controls")) return false;
        sessionExtrasFocusRequested = keyboard === true;
        sessionExtrasRequest = ++sessionExtrasSerial;
        return true;
    }
    property bool filePlacePending: false
    property string filePlaceFavorite: ""
    property string filePlaceMessage: ""
    readonly property bool filePlaceBusy: filePlaceRequest.running
    // The bridge can publish running=false before finished. Reserve ownership
    // without a QML notification and hold it through terminal publication.
    readonly property var filePlaceGate: ({current:null, launching:false, clearing:false})
    function cancelFilePlace() {
        const op = filePlaceGate.current;
        if (op) op.cancelled = true;
        if (filePlaceGate.clearing) return;
        filePlaceGate.clearing = true;
        try {
            filePlacePending = false;
            filePlaceFavorite = "";
            filePlaceMessage = "";
        } finally { filePlaceGate.clearing = false; }
    }
    function hasFavoriteFolder(path) {
        return theme.settingsLoaded === true && typeof path === "string" && !!path
            && Folders.folderPath(path) === path && Array.isArray(theme.favoriteFolders)
            && theme.favoriteFolders.includes(path);
    }
    function filePlaceCurrent(op) {
        return !!op && filePlaceGate.current === op && !op.cancelled && page === "apps"
            && (!op.favorite || hasFavoriteFolder(op.favorite));
    }
    // Once the selected favorite disappears, this request is no longer
    // authorized even if another output re-adds the same literal path.
    function validatePendingFavorite() {
        const op = filePlaceGate.current;
        if (!op || op.cancelled || !op.favorite || hasFavoriteFolder(op.favorite)) return;
        cancelFilePlace();
        filePlaceMessage = qsTr("즐겨찾는 폴더를 다시 확인하세요.");
    }
    function startFilePlace(favorite, args) {
        if (page !== "apps" || filePlaceBusy || filePlaceGate.current || filePlaceGate.launching
                || filePlaceGate.clearing || (favorite && !hasFavoriteFolder(favorite))) return false;
        const op = {favorite:favorite, cancelled:false, finishing:false};
        filePlaceGate.current = op;
        filePlaceGate.launching = true;
        let accepted = false;
        try {
            filePlacePending = true;
            if (!filePlaceCurrent(op)) return false;
            filePlaceFavorite = favorite;
            if (!filePlaceCurrent(op)) return false;
            filePlaceMessage = qsTr("폴더를 확인하는 중입니다.");
            if (!filePlaceCurrent(op)) return false;
            accepted = filePlaceRequest.start(args);
            if (!accepted && filePlaceCurrent(op))
                filePlaceMessage = qsTr("폴더를 열지 못했습니다. 다시 시도하세요.");
            return accepted && !op.cancelled;
        } finally {
            if (!accepted && filePlaceGate.current === op) {
                filePlacePending = false;
                filePlaceFavorite = "";
                filePlaceGate.current = null;
            }
            filePlaceGate.launching = false;
        }
    }
    function openFavoriteFolder(path) {
        if (!hasFavoriteFolder(path)) return false;
        return startFilePlace(path,["python3","-B",Quickshell.shellPath("favorite_folders.py"),"resolve",path]);
    }
    function openFilePlace(id) {
        if (typeof id !== "string") return false;
        const folder = id.startsWith("folder:") ? id.slice(7) : null;
        // The bridge independently resolves and confines the literal path.
        if (folder !== null ? !folder || folder.length > 4096
                : !["home","downloads","documents","pictures","desktop","music","videos"].includes(id)) return false;
        return startFilePlace("",["python3","-B",Quickshell.shellPath("bridge.py"),
                folder !== null ? "file-folder" : "file-place",folder !== null ? folder : id]);
    }
    BridgeProcess {
        id: filePlaceRequest
        objectName: "filePlaceRequest"
        timeoutMs: 6000
        onFinished: result => {
            const op = scene.filePlaceGate.current;
            if (!op || op.finishing) return;
            op.finishing = true;
            try {
                if (!scene.filePlaceCurrent(op)) return;
                scene.filePlacePending = false;
                if (!scene.filePlaceCurrent(op)) return;
                scene.filePlaceFavorite = "";
                if (!scene.filePlaceCurrent(op)) return;
                const favorite = op.favorite;
                const url = result.ok && result.value && (favorite ? result.value.uri : result.value.url);
                if (favorite && !Folders.acceptedUri(url, favorite)) {
                    scene.filePlaceMessage = qsTr("즐겨찾는 폴더를 다시 확인하세요.");
                    return;
                }
                if (typeof url !== "string" || !url.startsWith("file:///") || /[?#\x00-\x1f]/.test(url)) {
                    scene.filePlaceMessage = qsTr("이 폴더를 찾지 못했습니다. 파일 관리자에서 위치를 확인하세요.");
                    return;
                }
                if (!scene.filePlaceCurrent(op)) return;
                if (!Qt.openUrlExternally(url)) {
                    if (scene.filePlaceCurrent(op))
                        scene.filePlaceMessage = qsTr("폴더를 열지 못했습니다. 기본 파일 관리자를 확인하세요.");
                    return;
                }
                if (scene.filePlaceCurrent(op)) scene.closeSheet();
            } finally {
                scene.filePlacePending = false;
                scene.filePlaceFavorite = "";
                scene.filePlaceGate.current = null;
            }
        }
    }
    Connections {
        target: scene.theme
        ignoreUnknownSignals: true
        function onFavoriteFoldersChanged() { scene.validatePendingFavorite(); }
        function onSettingsLoadedChanged() { scene.validatePendingFavorite(); }
    }
    function createDesktopShortcut(id) {
        if (typeof id === "string" && id) runAction("desktop-shortcut", id);
    }
    property var notificationState: null
    property var idleInhibit: null
    property var powerPolicy: null
    property var autoLockState: null
    // standalone/NightLightState.qml, shared by every output; null under Plasma.
    property var nightLight: null
    readonly property bool screenIdleReady: screenIdleAdapter.status === Loader.Ready && top.visible
    property var appLab: null
    property var weather: null
    // The shell's notification service, or null while Plasma serves notifications.
    property var notify: null
    property bool firstScreen: true
    // The output the user is working on (shell.qml follows the active window).
    // Empty when unknown; then the first output hosts the shared popups.
    property string activeOutput: ""
    readonly property bool toastOutput: activeOutput !== "" ? activeOutput === String(targetScreen.name) : firstScreen
    readonly property var standaloneWindowState: standaloneMonitor ? taskMonitor.stateForOutput(String(targetScreen.name)) : null
    readonly property bool liveExpanded: standaloneMonitor ? standaloneWindowState.expanded : windowState.item ? windowState.item.expanded === true : false
    readonly property bool liveFullscreen: standaloneMonitor ? standaloneWindowState.fullscreen : liveExpanded && windowState.item.fullscreen === true
    // While a shell surface on any output holds keyboard focus, no task is active.
    // Keep the last app state so the bar does not change shape under an open sheet.
    property bool expandedWindow: false
    property bool fullscreenWindow: false
    property string activeAppId: ""
    readonly property var activeEntry: DockEntries.resolveEntry(activeAppId, Artwork.AppIcons.entries,
        exactAppIds ? Artwork.AppIcons.exactEntries : null)
    readonly property bool shellFocused: page !== "" || overlay.visible || island.keyboardFocused
                                        || islandPress.pressed || reachPress.pressed || island.morphing || pullActive
                                        || status.pressed || statusSwipe.pressed || leadButton.pressed || leadSwipe.pressed
                                        || desktopWidgets.keyboardActive || dockKeyboardGrant
                                        || (dockShown && (dockAutomatic || dockProtected || dockKeyboard))
    readonly property bool shellHeld: shellFocus.count > 0
    property bool countedFocus: false
    // KWin's report does not depend on focus, so it is never held back.
    readonly property bool liveSteady: windowState.item ? windowState.item.focusIndependent === true : false
    function syncWindowState() {
        const held = shellFocused || shellHeld || releaseHold.running;
        if (held && !liveSteady) return;
        expandedWindow = liveExpanded;
        fullscreenWindow = liveFullscreen;
        if (!held) activeAppId = liveAppId;
    }
    readonly property string liveAppId: standaloneMonitor ? (taskMonitor.activeOutput === targetScreen.name ? taskMonitor.activeAppId : "") : windowState.item && windowState.item.activeAppId ? windowState.item.activeAppId : ""
    onLiveAppIdChanged: {
        // The compositor can clear focus just before the shell receives the press.
        if (!liveAppId && activeAppId && !shellHeld) releaseHold.restart();
        syncWindowState();
    }
    onLiveExpandedChanged: syncWindowState()
    onLiveFullscreenChanged: syncWindowState()
    onLiveSteadyChanged: syncWindowState()

    // Island sources. Each loads on its own so a missing service only hides its part.
    // One player choice for every output (shell.qml), so "다른 플레이어" on one
    // output changes the island and widgets on the others too. This output's
    // own MediaState is only a fallback when none is shared.
    property var sharedSpectrum: null
    property var sharedMedia: null
    Loader { id: mediaState; active: scene.sharedMedia === null; source: Qt.resolvedUrl("MediaState.qml") }
    readonly property var shellMedia: sharedMedia || mediaState.item
    readonly property bool mediaProgressWanted: (island.expanded && islandWindow.visible && island.hasMedia)
        || (scene.page === "controls" && overlay.visible)
    property var progressMedia: null
    function followMediaProgress() {
        if (progressMedia && progressMedia !== shellMedia) progressMedia.watchProgress(scene, false);
        progressMedia = shellMedia;
        if (shellMedia) shellMedia.watchProgress(scene, mediaProgressWanted);
    }
    onMediaProgressWantedChanged: followMediaProgress()
    onShellMediaChanged: followMediaProgress()
    property var privacyState: null
    readonly property bool audioInputActive: !!privacyState && privacyState.active === true
    property var sharedVolume: null
    Loader { id: volumeState; active: scene.sharedVolume === null; source: Qt.resolvedUrl("VolumeState.qml") }
    readonly property var audioState: sharedVolume || volumeState.item
    // The bridge's last reading stands in while PipeWire has no default sink.
    Binding {
        target: volumeState.item
        property: "snapshot"
        value: scene.device
        when: volumeState.item !== null
    }
    // The control center's volume and mute follow this live reading.
    // Preserve native ownership even when its gain is unknown. Falling
    // through to an older bridge snapshot can display a different device.
    readonly property var liveVolume: audioState && (audioState.sinkReady === true
        || (audioState.ready === true && audioState.percent >= 0)) ? audioState : null
    property int shownLevel: -1
    property string islandNotice: ""
    // Optional single action for the notice: {kind, label, name, run}.
    property var islandNoticeAction: null
    property bool captureOpenPending: false
    onIslandNoticeChanged: if (islandNotice === "") islandNoticeAction = null
    property bool levelArmed: false
    Timer {
        interval: 2500
        running: true
        onTriggered: {
            scene.levelArmed = true;
            // Once, on the very first start: point to where the gestures are explained.
            // It is remembered as shown when it leaves, so later starts stay quiet.
            if (scene.firstScreen && !scene.theme.tipsSeen && scene.theme.startHintShown !== true) {
                // The action opens the guide directly, without finding the clock first.
                scene.islandNoticeAction = {kind: "start-hint", label: "쓰는 법", name: "startHintGuide",
                                            run: () => scene.openPage("tips")};
                scene.islandNotice = "처음이라면 여기서 시작하세요";
                firstNotice.restart();
            }
        }
    }
    Timer {
        id: firstNotice
        interval: 9000
        onTriggered: {
            // A fullscreen app hides the island: the hint waits instead of
            // being remembered as shown when nobody could see it.
            if (scene.fullscreenWindow) {
                restart();
                return;
            }
            scene.islandNotice = "";
            scene.retireStartHint();
        }
    }
    // Leaving fullscreen gives the waiting hint its whole time on screen.
    onFullscreenWindowChanged: if (!fullscreenWindow && firstNotice.running) firstNotice.restart()
    function retireStartHint() {
        if (theme.startHintShown !== true && typeof theme.setOption === "function") theme.setOption("startHintShown", true);
    }
    Timer { id: levelRest; interval: 1600; onTriggered: scene.shownLevel = -1 }
    // A notice with an action stays long enough to reach it, and while the
    // island is open to read it.
    Timer {
        id: noticeRest
        interval: scene.islandNoticeAction ? 6000 : 2600
        onTriggered: {
            if (scene.islandNoticeAction && island.expanded) restart();
            // "‘앱’ 여는 중…" stays until the app opens or its wait ends.
            else if (!(scene.pendingLaunch && scene.islandNotice === scene.pendingLaunch.notice))
                scene.islandNotice = "";
        }
    }
    function showNotice(text, noticeAction) {
        if (firstNotice.running) { firstNotice.stop(); retireStartHint(); }
        // Only an empty notice clears its action, so this order keeps it.
        islandNoticeAction = noticeAction && typeof noticeAction.run === "function" ? noticeAction : null;
        islandNotice = text;
        noticeRest.restart();
    }
    function runNoticeAction() {
        const chosen = islandNoticeAction;
        islandNotice = "";
        island.collapse();
        if (chosen) chosen.run();
    }
    Connections {
        target: scene.audioState
        ignoreUnknownSignals: true
        function onPercentChanged() { scene.flashLevel(); }
        function onMutedChanged() { scene.flashLevel(); }
    }
    function flashLevel() {
        // Skip the first reading at start, and readings while the control center shows the bar itself.
        if (!levelArmed || page === "controls" || !audioState || audioState.percent < 0) return;
        shownLevel = audioState.percent;
        levelRest.restart();
    }
    // The root routes shared battery notices to one output; independently
    // constructed scenes still receive notices from their own local source.
    Connections {
        target: scene.sharedBattery === undefined ? scene.batteryState : null
        ignoreUnknownSignals: true
        function onNotice(kind, message) { scene.showNotice(message); }
    }
    onShellFocusedChanged: {
        if (shellFocused === countedFocus) return;
        countedFocus = shellFocused;
        shellFocus.count += shellFocused ? 1 : -1;
    }
    // Focus returns to the app a moment after the shell surface lets go.
    onShellHeldChanged: if (!shellHeld) releaseHold.restart()
    Timer { id: releaseHold; interval: 300; onTriggered: scene.syncWindowState() }
    Component.onCompleted: syncWindowState()
    Component.onDestruction: {
        if (sheetOwner && sheetOwner.owner === scene) sheetOwner.owner = null;
        if (progressMedia) progressMedia.watchProgress(scene, false);
        if (countedFocus) shellFocus.count -= 1;
        if (deviceState) deviceState.forget(scene);
    }
    // A fullscreen app keeps its whole surface. Only the floating clock chip stays above it.
    readonly property bool flatClock: expandedWindow && !fullscreenWindow
    readonly property bool notificationModule: capabilityMonitor.state.notifications
    property string notificationPhase: "idle"
    readonly property bool notificationBusy: notificationPhase !== "idle"
    // Volume, brightness and radios, read while the control center is open.
    readonly property var device: standaloneMode && deviceState.displayValue !== undefined ? deviceState.displayValue : deviceState.value
    readonly property string deviceMessage: deviceState.message
    readonly property var sound: device ? device.sound : null
    // The live PipeWire reading wins; the bridge's snapshot only stands in for it.
    readonly property bool soundMuted: liveVolume ? liveVolume.muted === true : !!sound && sound.muted === true
    readonly property bool quiet: notify ? (theme.doNotDisturb === true || notify.effectiveQuiet === true)
                                         : !!device && !!device.dnd && device.dnd.enabled === true
    // Device, network and audio verbs: each keeps the control center open and
    // hands its (possibly partial) answer to DeviceState for every output.
    readonly property var deviceVerbs: ["sound", "volume", "brightness", "wifi", "bluetooth", "dnd", "mic", "mic-volume", "set-sink", "sinks", "wifi-list", "wifi-connect", "wifi-disconnect", "wifi-join-open", "bt-list", "bt-connect", "bt-disconnect", "power-profile"]
    readonly property var runningIds: standaloneMonitor ? taskMonitor.appIds : windowState.item && windowState.item.appIds ? windowState.item.appIds : []
    // Pinned apps first, then other apps that have a window open. The dock
    // shows ten icons and counts the rest on its "+N" button.
    readonly property var pinnedEntries: DockEntries.pinnedRows(theme.pinnedApps, runningIds, Artwork.AppIcons.entries,
        Artwork.AppIcons.exactEntries, exactAppIds)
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
            showNotice("앱 바에는 앱을 여덟 개까지 고정할 수 있습니다.");
            return;
        }
        theme.setOption("pinnedApps", pins);
    }
    function launchPinned(row, source) {
        // Publish the actual visible delegate BEFORE hiding the dock.
        // KWin owns the minimize/restore animation and can ignore the hint.
        if (row.running && source && dockShown && dockMotion.resolved.dockWindowAnchor
                && taskMonitor && typeof taskMonitor.publishAppAnchor === "function")
            taskMonitor.publishAppAnchor(row.running, outputRect, source);
        dismissDock();
        // An app that is already open comes to the front instead of starting again.
        // Plasma's task model also cycles its windows and minimizes the one in front.
        if (row.running) {
            if (standaloneMonitor) {
                if (!taskMonitor.activateApp(row.running, outputRect, scene, targetScreen ? targetScreen.name : null))
                    showNotice("창 전환을 시작할 수 없습니다.");
                return;
            }
            const shown = taskMonitor && typeof taskMonitor.activateApp === "function"
                ? taskMonitor.activateApp(row.running, outputRect)
                : !!windowState.item && windowState.item.activateApp(row.running);
            if (shown) return;
        }
        const entry = row.entry;
        if (!pinnedLauncher.hasPendingProfile(entry.id)) scene.trackFirstLaunch(row,source);
        scene.trackLaunch(entry.id, entry.name, () => scene.launchPinned({entry: entry, pinned: row.pinned, running: ""}, null));
        pinnedLauncher.launch(entry, scene.theme.styleApps, scene.theme.flavour);
    }
    // The root supplies one shared monitor; an independently created scene
    // can still monitor its own optional battery.
    property var sharedBattery: undefined
    Loader { id: battery; active: scene.sharedBattery === undefined; source: Qt.resolvedUrl("BatteryStatus.qml") }
    readonly property var batteryState: sharedBattery === undefined ? battery.item : sharedBattery
    property string windowMessage: ""
    property string actionMessage: ""
    property string wifiDisconnecting: ""
    readonly property bool powerProfileBusy: action.running || action.mutationToken !== 0 || actionQueue.length > 0
        || deviceActionBlocked("power-profile") || (!!sessionExtras && sessionExtras.powerBusy === true)
    signal wifiOpenJoinFinished(bool ok, string message)
    // A secured join's outcome goes to the Wi-Fi list that asked for it; the
    // error code ("wrong-password", …) lets it keep the password form open.
    signal wifiSecureJoinFinished(bool ok, string error, string message)
    readonly property bool wifiSecureJoinReady: standaloneMonitor && taskMonitor.canRadio("wifi-join-secure")
    readonly property string helper: Quickshell.shellPath("bridge.py")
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
    // Plasma's task model (window-state/ActiveWindowMonitor.qml), shared by
    // every output through shell.qml. Null where it is not available.
    property bool standaloneMode: false
    readonly property bool startupAppsAvailable: standaloneMode && Quickshell.env("MARSHMALLOW_STARTUP_APPS") === "1"
        && Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== ""
    readonly property bool profileShortcuts: standaloneMode && Quickshell.env("MARSHMALLOW_PROFILE_SHORTCUTS") === "2"
    readonly property string profileBackend: standaloneMode ? Quickshell.env("MARSHMALLOW_COMPOSITOR") : ""
    readonly property bool taskManagerShortcut: profileShortcuts
        && Quickshell.env("MARSHMALLOW_TASK_MANAGER_SHORTCUT") === "1"
    readonly property bool magnifierAvailable: standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") === "hyprland"
        && Quickshell.env("MARSHMALLOW_MAGNIFIER_RESET") === "1"
    readonly property var profileKeymap: profileShortcuts
        ? StandaloneLogic.profileShortcutMap(Quickshell.env("MARSHMALLOW_PROFILE_KEYMAP")) : ({})
    property var taskMonitor: null
    readonly property bool standaloneMonitor: !!taskMonitor && taskMonitor.standalone === true
    readonly property bool exactAppIds: standaloneMonitor && taskMonitor.exactAppIds === true
    // New Bluetooth devices: discovery and pairing exist only where the
    // standalone daemon reports pairingControl. Plasma keeps kcm_bluetooth.
    readonly property bool btPairingAvailable: standaloneMonitor && taskMonitor.canBtPairing === true
    readonly property var btPairing: btPairingAvailable ? taskMonitor.btPairing : null
    readonly property bool btPairingOwned: btPairingAvailable && taskMonitor.btPairingOwner === scene
    signal btPairingReplied(string verb, bool ok, string message)
    function btPairingAction(verb, arg) {
        return btPairingAvailable && taskMonitor.sendBtPairing(verb, arg, scene);
    }
    readonly property var runningCounts: taskMonitor && taskMonitor.appCounts ? taskMonitor.appCounts : ({})
    // One bounded in-memory observation per output. Only a permanently
    // visible dock can safely publish a new task's delegate after launch.
    property var pendingLaunchAnchor: null
    readonly property bool launchAnchorAvailable: dockPinned && dockShown && !fullscreenWindow
        && page==="" && dockMotion.resolved.dockWindowAnchor && !!taskMonitor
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
        const point=source.mapToItem(pinnedScroll,0,0);
        if(![point.x,point.y,source.width,source.height].every(Number.isFinite)
            || point.x<0 || point.y<0 || point.x+source.width>pinnedScroll.width+0.01
            || point.y+source.height>pinnedScroll.height+0.01) return;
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
        if (standaloneMode) refreshWindows();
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
    // 이 after a final consonant, 가 after a vowel; 이(가) when it is not Hangul.
    function subjectParticle(name) {
        const last = String(name).charCodeAt(String(name).length - 1);
        if (!(last >= 0xAC00 && last <= 0xD7A3)) return "이(가)";
        return (last - 0xAC00) % 28 === 0 ? "가" : "이";
    }
    function trackLaunch(appId, name, retry) {
        const id = String(appId || "");
        if (!id || appIsRunning(id)) return false;
        if (pinnedLauncher.hasPendingProfile(appId)) {
            // A second output may ask for the same launch; do not create a
            // second window observation, retry action or animation anchor.
            if (!pendingLaunch) showNotice(quotedAppName(name || appId)
                + (pinnedLauncher.profileWindowWaitRemaining(appId) > 0 ? " 창을 기다리는 중…" : " 실행 준비 중…"));
            return false;
        }
        const label = String(name || appId);
        pendingLaunch = {id: id, desktopId: String(appId), name: label, retry: retry || null,
                         notice: quotedAppName(label) + " 여는 중…"};
        showNotice(pendingLaunch.notice);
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
            showNotice(detail, {kind: "launch", label: "다시 시도", name: "launchRetry", run: () => scene.retryLaunch(request)});
        else
            showNotice(detail);
    }
    function handleLaunchUnknown(appId, appName) {
        const desktopId = String(appId || "");
        if (!desktopId) return;
        if (pendingLaunchAnchor && pendingLaunchAnchor.desktopId === desktopId) clearLaunchAnchor();
        if (pendingLaunch && pendingLaunch.desktopId === desktopId) cancelLaunchFeedback();
        // A lost reply is not proof that the application failed to start.
        if (!appIsRunning(desktopId))
            showNotice(quotedAppName(appName || desktopId) + ": 실행 여부를 확인하지 못했습니다. 열린 창을 확인해 주세요.");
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
                    scene.showNotice(request.notice);
                return;
            }
            scene.pendingLaunch = null;
            if (scene.appIsRunning(request.desktopId || request.id)) {
                if (scene.islandNotice === request.notice) scene.islandNotice = "";
                return;
            }
            const message = request.accepted
                ? scene.quotedAppName(request.name) + " 창을 확인하지 못했습니다. 열린 창을 확인해 주세요."
                : scene.quotedAppName(request.name) + scene.subjectParticle(request.name) + " 열리지 않았습니다";
            scene.showNotice(message,
                             {kind: "launch", label: "다시 시도", name: "launchRetry", run: () => scene.retryLaunch(request)});
        }
    }
    Connections {
        target: scene
        ignoreUnknownSignals: true
        function onRunningIdsChanged() { scene.settleLaunch(); }
    }
    Connections {
        target: pinnedLauncher
        function onLaunchOutcomeUnknown(appId, appName) { scene.handleLaunchUnknown(appId, appName); }
        function onProfileLaunchAccepted(appId) {
            if (scene.pendingLaunch && scene.pendingLaunch.desktopId === appId) {
                const request = scene.pendingLaunch;
                const notice = scene.quotedAppName(request.name) + " 창을 기다리는 중…";
                scene.pendingLaunch = Object.assign({}, request, {accepted: true, notice: notice});
                if (scene.islandNotice === request.notice) scene.showNotice(notice);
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
    readonly property var standaloneWindowCapabilities: standaloneMonitor ? taskMonitor.capabilities : []
    readonly property bool standaloneWindowBusy: standaloneMonitor && taskMonitor.actionBusy
    readonly property var standaloneWorkspaces: standaloneMonitor ? taskMonitor.workspaces : []
    readonly property string activeWorkspaceLabel: standaloneWindowCapabilities.includes("workspace-list")
        ? StandaloneLogic.activeWorkspaceLabel(standaloneWorkspaces, targetScreen.name) : ""
    readonly property bool workspaceUndoAvailable: standaloneMonitor && taskMonitor.workspaceUndoAvailable === true
    readonly property string workspaceUndoLabel: workspaceUndoAvailable ? taskMonitor.workspaceUndoLabel : ""
    readonly property string workspaceUndoWindow: workspaceUndoAvailable ? taskMonitor.workspaceUndoWindow : ""
    readonly property int standaloneWindowSessionEpoch: standaloneMonitor && taskMonitor.snapshot ? taskMonitor.snapshot.sessionEpoch : 0
    readonly property var standaloneWorkspacePreset: standaloneMonitor && typeof taskMonitor.workspacePreset !== "undefined" ? taskMonitor.workspacePreset : null
    readonly property var standaloneDisplays: standaloneMonitor ? taskMonitor.displays : []
    readonly property var standaloneScreens: standaloneMode ? Quickshell.screens.map(screen=>({
        name:screen.name,x:screen.x,y:screen.y,width:screen.width,height:screen.height})) : []
    property var displayIdentification: null
    readonly property bool displayIdentificationAvailable: standaloneMode && !!displayIdentification
        && displayIdentification.allowed && displayIdentification.rows.length > 1
    readonly property bool displayIdentificationActive: !!displayIdentification && displayIdentification.active
        && displayIdentification.ownerScreen === targetScreen
    function identifyDisplays() {
        return page === "controls" && displayIdentificationAvailable
            && displayIdentification.begin(targetScreen.name, targetScreen);
    }
    function cancelDisplayIdentification() {
        if (displayIdentification && targetScreen) displayIdentification.cancel(targetScreen.name, targetScreen);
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
        if(row && row.running && source && dockShown && dockMotion.resolved.dockWindowAnchor
                && taskMonitor && typeof taskMonitor.publishAppAnchor==="function")
            taskMonitor.publishAppAnchor(row.running,outputRect,source);
        dismissDock();
        if (!row || !row.running || !canCloseApps || !(standaloneMonitor ? taskMonitor.closeApp(row.running, scene) : taskMonitor.closeApp(row.running)))
            showNotice("닫을 창이 없습니다.");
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
    // A downward pull on a top chip drives its sheet live: the finger owns
    // the sheet's progress until release, then the sheet finishes opening
    // (commit) or springs back up (cancel) from where it is, at the release
    // velocity. Progress is in sheet-reveal units, velocity in units/second.
    property string pullPage: ""
    property string pullOrigin: ""
    property bool pullActive: false
    property real pullProgress: 0
    property real pullVelocity: 0
    // Keeps the overlay's opacity on the sheet's own tracked fade until the
    // release motion that followed a pull has settled.
    property bool pullDriven: false
    property bool pullCommitting: false
    readonly property int floatingChipInset: 8
    function floatingChipGeometry(leading, bodyWidth, shadowPadding) {
        return {x: leading ? floatingChipInset : shadowPadding, y: floatingChipInset,
            windowWidth: bodyWidth + floatingChipInset + shadowPadding};
    }
    // Finger travel, in pixels, that brings a pulled sheet fully into place.
    readonly property real pullTravel: 120
    readonly property string reachHand: Reach.hand(theme.reachHand)
    onReachHandChanged: {
        cancelShellGestures();
        settlePull();
    }
    function beginPull(name, origin) {
        // Keep the top-chip swipe as an explicit release action; its live
        // top-edge preview would contradict the bottom-anchored sheet.
        if (reachHand !== "off") return false;
        if (page !== "" || notificationBusy || (content.item && content.item.operationBusy)) return false;
        finishStartup();
        captureSheetSource(origin);
        sheetOrigin = origin;
        displayedPage = name;
        pullPage = name;
        pullOrigin = origin;
        pullProgress = 0;
        pullVelocity = 0;
        pullActive = true;
        pullDriven = true;
        return true;
    }
    function trackPull(gesture) {
        if (!pullActive || !gesture) return;
        const response = Motion.pullResponse(panelMotion, gesture.translation, pullTravel, 24);
        pullVelocity = gesture.visualVelocity * response.gain / pullTravel;
        pullProgress = response.offset / pullTravel;
    }
    // SwipeGesture reports active=false before committed/canceled, so the
    // sheet's release begins here and the commit only decides its target.
    function endPull() {
        if (!pullActive) return;
        pullActive = false;
        // Without a sheet to finish the release there is nothing to wait for.
        Qt.callLater(() => { if (!content.item || !content.item.presentationAnimating) settlePull(); });
    }
    function commitPull(name, origin) {
        if (!pullDriven || pullPage !== name) return openPage(name, origin);
        pullCommitting = true;
        // The tracked sheet is already on screen: open without re-running the
        // overlay's own fade or reveal from zero.
        content.snappingMotion = true;
        const opened = openPage(name, origin);
        content.snappingMotion = false;
        pullCommitting = false;
        return opened;
    }
    function settlePull() {
        if (pullActive) return;
        pullDriven = false;
        pullPage = "";
        pullOrigin = "";
        pullProgress = 0;
        pullVelocity = 0;
    }
    function cancelShellGestures() {
        if (edgeSwipe) edgeSwipe.cancel();
        if (dockSwipe) dockSwipe.cancel();
        if (leadSwipe) leadSwipe.cancel();
        if (statusSwipe) statusSwipe.cancel();
        endPull();
    }
    Connections {
        target: scene.targetScreen
        function onWidthChanged() { scene.cancelShellGestures(); }
        function onHeightChanged() { scene.cancelShellGestures(); }
    }
    readonly property bool dockShown: !dockAutomatic || (dockRequested && page === "")
    readonly property bool dockProtected: dock.bubbleMenu || dockKeyboardGrant || edgePress.pressed || edgeSwipe.pressed || dockSwipe.pressed || dockPress.active || dockApps.down || dockHome.down || dockWindows.down || dockOverflow.down || dockControls.down
                                        || (dockKeyboard && (dockApps.visualFocus || dockHome.visualFocus || dockWindows.visualFocus || dockOverflow.visualFocus || dockControls.visualFocus))
                                        || (!dockTouch && (edgeHover.hovered || dockHover.hovered))
    function revealDock(keyboard, touch) {
        finishStartup();
        if (page !== "" || overlay.visible || notificationBusy) return;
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
            dockApps.forceActiveFocus(Qt.TabFocusReason);
    }
    function dismissDock() {
        dockRequested = false;
        dockKeyboard = false;
        dockKeyboardGrant = false;
    }
    function switchWorkspace(actionName) {
        const shortcut=Motion.workspaceShortcut(actionName);
        if(!shortcut || !shortcuts.includes(shortcut) || action.running || actionQueue.length>0)
            return false;
        dismissDock();
        runAction("shortcut",shortcut);
        return true;
    }
    function showHome() {
        if (!homeAction || action.running) return;
        dismissDock();
        runAction("home", "");
    }
    function showDockFromControls(keyboard) {
        if (notificationBusy || (content.item && content.item.operationBusy)) return;
        dockPendingKeyboard = keyboard !== false;
        dockPending = true;
        page = "";
        Qt.callLater(finishDockReveal);
    }
    function finishDockReveal() {
        if (!dockPending || overlay.visible) return;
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
        target: dockBody.Window.window
        function onActiveChanged() { if (scene.dockKeyboardGrant) Qt.callLater(scene.focusDockApp); }
    }
    IpcHandler {
        target: "dock-" + scene.targetScreen.name
        function showDock(): void { scene.showDockFromControls(true); }
        function showControls(): void { scene.openPage("controls"); }
        function showApps(): void { scene.openPage("apps"); }
        function searchApps(text: string): void { scene.openAppSearch(text); }
        function showWindows(): void { scene.openPage("windows"); }
        function showAppearance(): void { scene.openPage("appearance"); }
        function showWidgets(): void { scene.openCustomization("widgets"); }
        function showIslandSettings(): void { scene.openCustomization("island"); }
        function showProfiles(): void { scene.openCustomization("profiles"); }
        function showMotion(): void { scene.openPage("motion"); }
        function showMemo(): void { scene.openPage("memo"); }
        function showTasks(): void { scene.openPage("tasks"); }
        function showAppLab(): void { scene.openPage("app-lab"); }
        function showWeather(): void { scene.openPage("weather"); }
        function showTips(): void { scene.openPage("tips"); }
        function showTools(): void { scene.openTools("units"); }
        function showCapture(): void { scene.openPage("capture"); }
        function showRemote(): void { scene.openPage("remote"); }
        function showCalendar(): void { scene.openCalendar(); }
        function showNotifications(): void { scene.openPage(scene.notify ? "notifications" : "controls"); }
        function showPairing(): void {
            scene.pairingRequested = scene.pairingVerified;
            scene.openPage("windows");
        }
        function closePage(): void { scene.closeSheet(); }
        // For checks: the open page, and whether its sheet has actually been built.
        function pageState(): string { return scene.page + ":" + (content.item ? "ready" : "empty"); }
        function pageLoadState(): string {
            if (scene.page === "") return content.item ? ":closing" : ":empty";
            return scene.page + (content.item && content.item.pageReady ? ":ready" : ":loading");
        }
        // For checks: the window state this screen follows, and where it came from.
        function windowReport(): string {
            const live = windowState.item;
            return JSON.stringify({screen: scene.targetScreen.name, source: live ? live.source : "none",
                                   maximized: scene.expandedWindow, fullscreen: scene.fullscreenWindow,
                                   flatBar: scene.flatClock, showingDesktop: live ? live.report.showingDesktop : false,
                                   windows: live ? live.report.windows : -1,
                                   // Height of each chip's input: the drawn chip plus its reach below.
                                   targets: {clock: statusBody.height + statusReach.height, apps: leadBody.height + leadReach.height,
                                             clockButton: status.height, appsButton: leadButton.height}});
        }
        function startTimer(minutes: int): void { if (minutes > 0 && minutes <= 180) scene.shellTimer.start(minutes); }
        function cancelTimer(): void { scene.shellTimer.cancel(); }
        function pauseTimer(): void { scene.shellTimer.pause(); }
        function resumeTimer(): void { scene.shellTimer.resume(); }
        function startBreak(): void { scene.shellTimer.startBreak(); }
        function startFocus(minutes: int): void { if (minutes > 0 && minutes <= 180) scene.shellTimer.startFocus(minutes); }
        function toggleIsland(): void { island.toggleExpanded(); }
        function beginIslandMotionProbe(refresh: real): string { return islandProbe.begin(refresh); }
        function endIslandMotionProbe(): string { return islandProbe.end(); }
    }

    // ---- Standalone wallpaper and window switcher (Wave 4A) ----------------
    // Plasma draws org.marshmallow.lockscreen and KWin shows the
    // org.marshmallow.switcher tabbox; a standalone session has neither, so the
    // shell draws both itself. Nothing here loads under Plasma.
    Loader {
        id: nativeWallpaper
        active: scene.standaloneMode
        sourceComponent: PanelWindow {
            screen: scene.targetScreen
            anchors { left: true; right: true; top: true; bottom: true }
            // Painted at once in the palette's own colour, before the artwork.
            color: scene.theme.wallpaper
            exclusionMode: ExclusionMode.Ignore
            // Input-transparent: every touch and click goes to the desktop below.
            mask: Region {}
            WlrLayershell.namespace: "desktop"
            WlrLayershell.layer: WlrLayer.Background
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
            StandaloneUi.NativeWallpaper {
                anchors.fill: parent
                theme: scene.theme
                weather: scene.weather
                // A maximized or fullscreen window covers it: stop every animation.
                presentationActive: !scene.expandedWindow && !scene.fullscreenWindow
            }
        }
    }
    Loader {
        id: nativeSwitcher
        active: scene.standaloneMode
        sourceComponent: StandaloneUi.NativeSwitcher {
            targetScreen: scene.targetScreen
            theme: scene.theme
            monitor: scene.standaloneMonitor ? scene.taskMonitor : null
            onActivateRequested: windowId => scene.runAction("activate", windowId)
        }
    }
    readonly property bool switcherShown: !!nativeSwitcher.item && nativeSwitcher.item.shown
    // Alt+Tab / Super+Tab. The first press opens the strip on the previous
    // window; each further press moves along (reverse: backwards).
    function openSwitcher(reverse) {
        const item = nativeSwitcher.item;
        // Without the strip, the window list sheet still answers the shortcut.
        if (!item) return togglePage("windows") ? "windows" : "busy";
        // The strip takes the keyboard; an open sheet would fight it for focus.
        if (page !== "" && !closeSheet()) return "busy";
        island.collapse();
        dock.hideBubble();
        return item.open(reverse === true, true);
    }
    function cycleSwitcher(reverse) {
        const item = nativeSwitcher.item;
        return item && item.shown ? item.cycle(reverse === true) : openSwitcher(reverse);
    }
    function switcherCommand(direction) {
        const item = nativeSwitcher.item;
        const verb = String(direction || "next").toLowerCase();
        if (["next", "forward", "open"].includes(verb)) return cycleSwitcher(false);
        if (["previous", "prev", "back", "reverse"].includes(verb)) return cycleSwitcher(true);
        if (!item) return "unavailable";
        if (["commit", "activate", "enter"].includes(verb)) return item.commit();
        if (["cancel", "close", "escape"].includes(verb)) return item.cancel();
        return "invalid-direction";
    }
    // The wallpaper photo chooser. A file dialog is an ordinary window, which
    // the Overlay sheet would cover, so the sheet steps aside while it is open
    // and comes back to the wallpaper page with the result.
    property bool wallpaperPicking: false
    property string wallpaperPickerMessage: ""
    function pickWallpaperMedia() {
        if (wallpaperPicker.running) return false;
        wallpaperPickerMessage = "";
        wallpaperPicking = true;
        // The chooser is an ordinary window: under a sheet that stays open it
        // could not be seen or reached.
        if (page !== "" && closeSheet() === false) {
            wallpaperPicking = false;
            return false;
        }
        wallpaperPicker.running = true;
        return true;
    }
    Process {
        id: wallpaperPicker
        // Independent sessions use the same explicit portal request as the
        // palette picker. Keep the legacy Plasma chooser unchanged.
        command: scene.standaloneMode
            ? ["python3", "-B", Quickshell.shellPath("portal_picker.py"), "wallpaper"]
            : ["sh", "-c",
            "if [ \"${MARSHMALLOW_STANDALONE:-}\" != 1 ] && command -v kdialog >/dev/null 2>&1; then exec kdialog --title '바탕화면 사진' --getopenfilename \"$HOME\" "
            + "'image/png image/jpeg image/webp image/gif image/bmp image/svg+xml'; fi; "
            + "if command -v zenity >/dev/null 2>&1; then exec zenity --file-selection --title='바탕화면 사진' "
            + "--file-filter='사진 | *.png *.jpg *.jpeg *.webp *.gif *.bmp *.svg *.PNG *.JPG *.JPEG *.WEBP *.GIF'; fi; "
            + "exit 127"]
        stdout: StdioCollector { id: wallpaperPickerOutput }
        onExited: (code, status) => {
            const output = String(wallpaperPickerOutput.text || "");
            const path = scene.standaloneMode ? output.replace(/\n$/, "") : output.split("\n")[0].trim();
            scene.wallpaperPicking = false;
            if (code === 0 && path) {
                scene.theme.setOptions({wallpaperMode: "media", wallpaperMediaPath: path}, "바탕화면 사진을 바꿨습니다.");
            } else if (code === 127) {
                scene.wallpaperPickerMessage = "사진 고르기 창이 없어요. 경로를 직접 넣어 주세요.";
            }
            // Come back with the result, but never over a sheet opened meanwhile.
            if (scene.page === "" || scene.page === "wallpaper") scene.openPage("wallpaper");
        }
    }

    function openCustomization(section, focusTarget) {
        appearanceSection = ["appearance", "widgets", "island", "behavior", "profiles"].includes(section) ? section : "appearance";
        if (!openPage("appearance")) return false;
        focusSetting(focusTarget);
        return true;
    }
    // Asks the sheet that is already open to focus a control, never to use it.
    function focusSetting(targetName) {
        pendingSettingTarget = page === "" ? "" : String(targetName || "");
    }
    // Opens a sheet unless an operation on this output must finish first.
    // Returns whether the sheet opened.
    function openPage(name, origin) {
        finishStartup();
        if (notificationBusy || (content.item && content.item.operationBusy)) return false;
        rememberFocusReturn();
        if (!pullCommitting) captureSheetSource(origin);
        island.collapse();
        dockPending = false;
        dismissDock();
        sheetOrigin = typeof origin === "string" ? origin : "";
        page = name;
        // The first-start hint has done its job once anything is opened.
        if (firstNotice.running) { firstNotice.stop(); islandNotice = ""; }
        retireStartHint();
        // Opening the guide is not reading it: Tips.qml marks it seen once
        // the user picks one of its actions or says "다 봤어요".
        actionMessage = "";
        if (name === "windows") refreshWindows();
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
        if (notificationBusy || (content.item && content.item.operationBusy)) return false;
        page = "";
        return true;
    }
    Timer { id: closeRefresh; interval: 450; onTriggered: scene.refreshWindows() }
    function refreshWindows() {
        if (standaloneMode) {
            windows = standaloneMonitor ? taskMonitor.windows : [];
            windowMessage = standaloneMonitor ? (taskMonitor.ready ? "열린 창이 없습니다." : taskMonitor.connectionMessage)
                : "창 데몬이 연결되지 않았습니다.";
            return;
        }
        if (!readWindows.running) readWindows.running = true;
    }
    property var actionQueue: []
    property var nativeRadioTokens: ({})
    readonly property bool nativeRadioBusy: Object.keys(nativeRadioTokens).length > 0
    readonly property bool sinkSelectionBusy: audioState?.sinkSelectionBusy === true
    onSinkSelectionBusyChanged: if (sinkSelectionBusy && Array.isArray(actionQueue))
        actionQueue = actionQueue.filter(item => !["volume", "sound", "set-sink"].includes(item[0]));
    readonly property var volumeTarget: sinkSelectionBusy ? null : liveVolume && liveVolume.sinkReady === true && liveVolume.sink
        ? liveVolume.sink : liveVolume && liveVolume.defaultSink !== null && liveVolume.defaultSink !== undefined
            ? liveVolume.defaultSink : (device?.defaultSink ?? null)
    onVolumeTargetChanged: {
        // A queued absolute level belongs to the output shown at the time of
        // the gesture. Other queued actions must keep their order.
        if (Array.isArray(actionQueue)) actionQueue = actionQueue.filter(item => item[0] !== "volume");
    }
    readonly property bool microphoneSelectionBusy: audioState?.sourceSelectionBusy === true
    readonly property var microphoneTarget: audioState?.sourceReady === true && !microphoneSelectionBusy
        ? audioState.source ?? null : null
    function discardPendingMicLevels() {
        if (Array.isArray(actionQueue)) actionQueue = actionQueue.filter(item => item[0] !== "mic-volume");
    }
    onMicrophoneTargetChanged: discardPendingMicLevels()
    onMicrophoneSelectionBusyChanged: if (microphoneSelectionBusy) discardPendingMicLevels()
    function switchNotifier(toShell) {
        actionMessage = "";
        if (!notificationState) {
            actionMessage = "알림 전환 서비스가 준비되지 않았습니다.";
            return false;
        }
        return notificationState.request(toShell);
    }
    // A system settings page (kcm_*) opened from the control center.
    function openModule(moduleName) {
        runAction("settings", moduleName);
    }
    function nativeAudio(verb) {
        if (!standaloneMode || !audioState) return false;
        if (verb === "mic-volume") return audioState.sourceReady === true && audioState.micPercent >= 0;
        return audioState.sinkReady === true && ["sound","volume"].includes(verb);
    }
    // The queued gesture owns the provider and its continuous default-device
    // lifetime, not whichever node happens to be default at dispatch.
    function audioAuthority(verb) {
        if (!nativeAudio(verb)) return null;
        const input = verb === "mic-volume";
        return {verb:verb, state:audioState, node:input ? audioState.source : audioState.sink,
            epoch:input ? audioState.sourceEpoch : audioState.sinkEpoch};
    }
    function audioAuthorityCurrent(authority) {
        if (!authority || authority.state !== audioState || !nativeAudio(authority.verb)) return false;
        const input = authority.verb === "mic-volume";
        return authority.node === (input ? audioState.source : audioState.sink)
            && authority.epoch === (input ? audioState.sourceEpoch : audioState.sinkEpoch);
    }
    function startNativeAudio(verb,arg,authority) {
        if (!audioAuthorityCurrent(authority)) {
            actionMessage = "소리 장치가 변경되었습니다. 다시 조절하세요.";
            Qt.callLater(nextAction);
            return false;
        }
        audioConfirm.token = deviceState.beginScopedMutation(scene, "audio");
        if (!audioConfirm.token) return false;
        actionMessage = "";
        // Slot and message publication can synchronously change the default.
        if (!deviceState.liveMutation(audioConfirm.token) || !audioAuthorityCurrent(authority)) {
            finishNativeAudio({ok:false,message:"소리 장치가 변경되었습니다. 다시 조절하세요."});
            return false;
        }
        let expected = null;
        try { expected = authority.state.requestSound(verb,arg); } catch (_) {}
        if (!expected) { finishNativeAudio({ok:false,message:"소리 설정을 시작하지 못했습니다."}); return false; }
        audioConfirm.authority = authority;
        audioConfirm.expected = expected;
        audioConfirm.attempts = 0;
        audioConfirm.restart();
        return true;
    }
    function finishNativeAudio(result) {
        const token = audioConfirm.token;
        audioConfirm.authority = null;
        audioConfirm.token = 0;
        deviceState.finishMutation(token, result);
        if (!result.ok) {
            actionQueue = actionQueue.filter(item => deviceVerbs.includes(item[0]));
            actionMessage = result.message || "소리 설정을 완료하지 못했습니다.";
        }
        Qt.callLater(nextAction);
    }
    Timer {
        id: audioConfirm
        interval: 150
        repeat: true
        property var expected: null
        property var authority: null
        property int token: 0
        property int attempts: 0
        onTriggered: {
            attempts++;
            const observed = scene.audioAuthorityCurrent(authority) ? authority.state.soundObservation(expected) : null;
            if ((observed && observed.matches) || attempts >= 12 || !observed) {
                stop();
                expected = null;
                scene.finishNativeAudio({ok:!!observed && observed.matches,value:observed ? observed.value : null,
                    message:"소리 설정 결과를 확인하지 못했습니다. 다시 시도하세요."});
            }
        }
    }
    function nativeRadio(verb) {
        return standaloneMonitor && taskMonitor.canRadio(verb);
    }
    function nativeMutationScope(verb) {
        if (nativeAudio(verb)) return "audio";
        if (!nativeRadio(verb)) return "";
        if (verb === "brightness") return "backlight";
        if (["wifi","wifi-connect","wifi-join-secure"].includes(verb)) return "network";
        if (["bluetooth","bt-connect","bt-disconnect"].includes(verb)) return "bluetooth";
        return verb === "power-profile" ? "power-profiles" : "";
    }
    function deviceActionBlocked(verb) {
        if (!deviceVerbs.includes(verb)) return false;
        const scope = nativeMutationScope(verb);
        if (scope === "audio") return !deviceState.canBeginScopedMutation(scope);
        if (scope) return !deviceState.canBeginScopedMutation(scope) || taskMonitor.radioBusyFor(verb);
        if (standaloneMonitor && taskMonitor.windowRecoveryPending) return true;
        return deviceState.mutationBusy || (standaloneMonitor && taskMonitor.radioBusy);
    }
    function finishNativeRadio(result) {
        const token = action.mutationToken;
        action.mutationToken = 0;
        deviceState.finishMutation(token, result);
        if (!result.ok) {
            actionQueue = actionQueue.filter(item => deviceVerbs.includes(item[0]));
            actionMessage = result.message || "무선 제어를 완료하지 못했습니다.";
        }
        if (action.verb === "power-profile") {
            // The daemon validates the observed active profile against the
            // requested ID. Transport failures may still carry radio wording.
            deviceState.powerProfileMessage = result.ok ? "전원 모드를 변경했습니다."
                : (result.message && result.message.includes("전원") ? result.message : "전원 모드를 변경하지 못했습니다. 다시 시도하세요.");
        }
        Qt.callLater(nextAction);
    }
    function acquireRadioSlot(verb, scope) {
        if (!scope || taskMonitor.radioBusyFor(verb)) return false;
        const token = deviceState.beginScopedMutation(scene,scope);
        if (!token) return false;
        const next = Object.assign({},nativeRadioTokens);
        next[verb] = token;
        nativeRadioTokens = next;
        return true;
    }
    function finishRadioSlot(verb,result) {
        const token = nativeRadioTokens[verb];
        if (!token) return;
        const next = Object.assign({},nativeRadioTokens);
        delete next[verb];
        nativeRadioTokens = next;
        deviceState.finishMutation(token,result);
        if (verb === "wifi-join-secure")
            wifiSecureJoinFinished(result.ok === true,result.error || "",result.message || "");
        else if (verb === "power-profile")
            deviceState.powerProfileMessage = result.ok ? "전원 모드를 변경했습니다."
                : (result.message && result.message.includes("전원") ? result.message : "전원 모드를 변경하지 못했습니다. 다시 시도하세요.");
        if (!result.ok && verb !== "wifi-join-secure") {
            actionQueue = actionQueue.filter(item => deviceVerbs.includes(item[0]));
            actionMessage = result.message || "무선 제어를 완료하지 못했습니다.";
        }
        Qt.callLater(nextAction);
    }
    function startRadioSlot(verb,arg) {
        if (!acquireRadioSlot(verb,nativeMutationScope(verb))) return false;
        actionMessage = "";
        if (!taskMonitor.sendRadio(verb,arg,scene)) {
            finishRadioSlot(verb,{ok:false,message:"무선 제어를 시작할 수 없습니다."});
            return false;
        }
        return true;
    }
    // Not a runAction verb: a password must never wait in the action queue.
    function joinSecureWifi(network, password) {
        if (!wifiSecureJoinReady || action.running || action.mutationToken || actionQueue.length > 0
                || !acquireRadioSlot("wifi-join-secure","network")) return false;
        actionMessage = "";
        if (!taskMonitor.sendWifiJoin(network,password,scene)) {
            // The request was refused before transmission; release the lease
            // without sending the form a spurious asynchronous reply.
            const token = nativeRadioTokens["wifi-join-secure"];
            const next = Object.assign({},nativeRadioTokens);
            delete next["wifi-join-secure"];
            nativeRadioTokens = next;
            deviceState.finishMutation(token,{ok:false,message:""});
            Qt.callLater(nextAction);
            return false;
        }
        return true;
    }
    function runAction(verb, arg) {
        if (verb === "mic-volume" && microphoneSelectionBusy) return false;
        if (["volume", "sound", "set-sink"].includes(verb) && sinkSelectionBusy) return false;
        if (standaloneMode && (["home", "shortcut", "settings", "notifier", "dnd"].includes(verb) || (verb === "session" && (!["lock","logout","suspend"].includes(arg) || !sessionActions.includes(arg))))) {
            actionMessage = "이 독립 세션에서 아직 지원하지 않는 작업입니다.";
            return;
        }
        if (verb === "undo-workspace-move") {
            if (!standaloneMode || !standaloneMonitor || !taskMonitor.undoWorkspaceMove(scene)) {
                actionMessage = "작업 공간 이동을 되돌릴 수 없습니다.";
                showNotice(actionMessage);
                return false;
            }
            actionMessage = "";
            return true;
        }
        if (verb === "move-output") {
            if (!standaloneMode || !standaloneMonitor || !taskMonitor.moveToOutput(arg,scene)) {
                actionMessage = "화면 이동을 시작할 수 없습니다. 다시 선택하세요.";
                return false;
            }
            actionMessage = "";
            return true;
        }
        if (verb === "move-workspace-ref") {
            if (!standaloneMode || !standaloneMonitor || !arg || typeof arg.id !== "string"
                    || typeof arg.workspaceRef !== "string" || !taskMonitor.moveToWorkspace(arg.id,arg.workspaceRef,scene)) {
                actionMessage = "작업공간 이동을 시작할 수 없습니다.";
                return false;
            }
            actionMessage = "";
            return true;
        }
        if (verb === "focus-workspace") {
            if (!standaloneMode || !standaloneMonitor || typeof arg !== "string" || !taskMonitor.focusWorkspace(arg,scene)) {
                actionMessage = "작업공간 전환을 시작할 수 없습니다.";
                return false;
            }
            actionMessage = "";
            return true;
        }
        if (verb === "move-workspace") {
            // Never send workspace requests to the legacy Plasma bridge.
            if (!standaloneMode || !standaloneMonitor || !arg || typeof arg.id !== "string"
                    || !taskMonitor.windowAction(verb, arg.id, scene, arg.workspace)) {
                actionMessage = "작업공간 이동을 시작할 수 없습니다.";
                return false;
            }
            actionMessage = "";
            return true;
        }
        if (standaloneMode && ["activate", "close", "minimize", "restore", "maximize", "unmaximize", "fullscreen", "unfullscreen", "snap-left", "snap-right"].includes(verb)) {
            if (!standaloneMonitor || !taskMonitor.windowAction(verb, arg, scene))
                actionMessage = "창 작업을 시작할 수 없습니다.";
            return;
        }
        // A disconnect refers to a currently observed active connection. Do
        // not replay it after a different device operation or a reconnect.
        if (verb === "wifi-disconnect") {
            if (!standaloneMode || deviceState.stale || !device?.wifiList?.some(row => row.active === true && row.disconnectId === arg)) {
                actionMessage = "선택한 Wi-Fi 연결을 다시 확인하세요.";
                showNotice(actionMessage);
                return false;
            }
            if (action.running || action.mutationToken || actionQueue.length > 0 || deviceActionBlocked(verb)) {
                actionMessage = "앞선 작업을 마친 뒤 다시 시도하세요.";
                showNotice(actionMessage);
                return false;
            }
            wifiDisconnecting = arg;
            showNotice("Wi-Fi 연결을 해제하고 있습니다.");
            startAction(verb, arg);
            return true;
        }
        // A power mode choice belongs to the displayed capability and current
        // gesture, not a delayed queue that could outlive a provider switch.
        if (verb === "power-profile") {
            if (action.running || action.mutationToken || actionQueue.length > 0
                    || deviceActionBlocked(verb) || (!!sessionExtras && sessionExtras.powerBusy === true)) {
                actionMessage = "앞선 작업을 마친 뒤 다시 시도하세요.";
                deviceState.powerProfileMessage = actionMessage;
                return false;
            }
            const fields = nativeRadio(verb) ? taskMonitor.deviceFields : null;
            if (!fields || !Array.isArray(fields.powerProfiles) || !fields.powerProfiles.includes(arg)) {
                actionMessage = "전원 모드를 사용할 수 없습니다. 다시 선택하세요.";
                deviceState.powerProfileMessage = actionMessage;
                return false;
            }
            if (fields.powerProfile === arg) return false;
            deviceState.powerProfileMessage = "";
            startAction(verb, arg);
            return true;
        }
        // A session action is a time-sensitive user decision, in Plasma too.
        // Never deliver it after a preceding volume/brightness/window action.
        if (verb === "session") {
            if (action.running || action.mutationToken || actionQueue.length > 0 || deviceState.mutationBusy
                    || (standaloneMonitor && (taskMonitor.radioBusy || taskMonitor.windowRecoveryPending || taskMonitor.terminating))) {
                actionMessage = "앞선 작업을 마친 뒤 다시 시도하세요.";
                return false;
            }
            // The Marshmallow lock, when chosen and available; otherwise the
            // unchanged bridge (swaylock) path below.
            if (standaloneMode && lockRouter && lockRouter.handles(arg)) {
                actionMessage = "";
                page = "";
                return lockRouter.request(arg);
            }
            startAction(verb,arg);
            return true;
        }
        // Do not accumulate new D-Bus gestures during an uncertain transport
        // recovery. Native audio still has its independent PipeWire path.
        if (standaloneMonitor && taskMonitor.radioService(verb)
                && (taskMonitor.windowRecoveryPending || taskMonitor.terminating)) {
            actionMessage = "기기 제어 연결을 다시 확인한 뒤 시도하세요.";
            return false;
        }
        // PipeWire writes are independently confirmed; do not wait for a
        // native D-Bus radio request on this or another output.
        const audioIntent = audioAuthority(verb);
        if (audioIntent && !action.running && actionQueue.length === 0 && !deviceActionBlocked(verb))
            return startNativeAudio(verb,arg,audioIntent);
        if (nativeRadio(verb) && !action.running && !action.mutationToken && actionQueue.length === 0 && !deviceActionBlocked(verb))
            return startRadioSlot(verb,arg);
        if (action.running || action.mutationToken || actionQueue.length > 0 || deviceActionBlocked(verb)
                || ((audioConfirm.token || nativeRadioBusy) && !nativeRadio(verb) && !nativeAudio(verb))) {
            // Keep taps made while the helper is busy, such as repeated volume steps.
            const epoch = audioIntent || (nativeRadio(verb) ? taskMonitor.radioQueueEpoch(verb) : "");
            // Retired native audio gestures must not occupy the bounded queue
            // and prevent the first new gesture on the replacement device.
            const pending = actionQueue.filter(entry => !entry[2] || typeof entry[2] !== "object"
                || audioAuthorityCurrent(entry[2]));
            const queued = ActionQueue.append(pending, verb, arg, 8, epoch);
            if (queued) actionQueue = queued;
            else actionMessage = "앞선 작업을 마친 뒤 다시 시도하세요.";
            Qt.callLater(nextAction);
            return;
        }
        startAction(verb, arg);
    }
    function startAction(verb, arg) {
        const audioIntent = audioAuthority(verb);
        if (audioIntent) { startNativeAudio(verb,arg,audioIntent); return; }
        actionMessage = "";
        if (nativeRadio(verb)) { startRadioSlot(verb,arg); return; }
        action.verb = verb;
        action.mutationToken = deviceVerbs.includes(verb) ? deviceState.beginMutation(scene) : 0;
        if (deviceVerbs.includes(verb) && !action.mutationToken) return;
        if (standaloneMonitor && verb === "bt-list" && Array.isArray(taskMonitor.deviceFields.btDevices)) {
            finishNativeRadio({ok:true,value:{btDevices:taskMonitor.deviceFields.btDevices}});
            return;
        }
        if (verb === "power-profile" && !nativeRadio(verb)) {
            finishNativeRadio({ok:false,message:"전원 프로필 서비스를 사용할 수 없습니다."});
            return;
        }
        // One-word verbs ("sinks", "wifi-list") are sent without an empty argument.
        // The bridge still reads "home" as the pair ["home", ""].
        const command = ["python3", helper, verb];
        if (arg !== undefined && arg !== null && String(arg) !== "") command.push(arg);
        else if (verb === "home") command.push("");
        action.start(command);
    }
    function nextAction() {
        if (action.running || actionQueue.length === 0) return;
        const retired = entry => entry[2] && typeof entry[2] === "object" ? !audioAuthorityCurrent(entry[2])
            : typeof entry[2] === "string" && ActionQueue.retiredNative(entry,
                standaloneMonitor ? taskMonitor.radioQueueEpoch(entry[0]) : "", nativeRadio(entry[0]));
        const ready = entry => {
            if (retired(entry)) return true;
            const verb = entry[0];
            if (action.mutationToken && !nativeAudio(verb)) return false;
            if ((audioConfirm.token || nativeRadioBusy) && !nativeRadio(verb) && !nativeAudio(verb)) return false;
            return !deviceActionBlocked(verb);
        };
        const parallel = standaloneMonitor && taskMonitor.parallelRadioActions === true;
        const index = ActionQueue.nextIndex(actionQueue, parallel, verb => taskMonitor.radioService(verb), ready);
        if (index < 0) return;
        const next = actionQueue[index];
        actionQueue = actionQueue.slice(0,index).concat(actionQueue.slice(index+1));
        if (retired(next)) {
            actionMessage = typeof next[2] === "object" ? "소리 장치가 변경되었습니다. 다시 조절하세요."
                : "기기 제어 연결이 변경되었습니다. 다시 선택하세요.";
            Qt.callLater(nextAction);
            return;
        }
        if (next[2] && typeof next[2] === "object") {
            startNativeAudio(next[0],next[1],next[2]);
            return;
        }
        startAction(next[0], next[1]);
        if (parallel && typeof next[2] === "string" && actionQueue.length)
            Qt.callLater(nextAction);
    }
    Connections {
        target: scene.deviceState
        function onMutationBusyChanged() {
            if (!scene.deviceState.mutationBusy) Qt.callLater(scene.nextAction);
        }
        function onScopedMutationsChanged() { Qt.callLater(scene.nextAction); }
    }
    function parse(text) {
        return ActionQueue.response(text);
    }
    function openNotifications() {
        if (page !== "controls" || notificationBusy) return;
        if (!notificationModule) {
            actionMessage = "이 환경에서 알림 센터를 열 수 없습니다.";
            return;
        }
        actionMessage = "";
        notificationPhase = "loading";
        notificationAction.source = Qt.resolvedUrl("NotificationAction.qml");
        Qt.callLater(prepareNotificationAction);
    }
    function prepareNotificationAction() {
        if (notificationPhase !== "loading") return;
        if (notificationAction.status === Loader.Error) {
            finishNotification("알림 센터 모듈을 불러올 수 없습니다.");
            return;
        }
        if (notificationAction.status !== Loader.Ready) return;
        const item = notificationAction.item;
        if (!item || item.busy || typeof item.open !== "function") {
            finishNotification("알림 센터가 준비되지 않았습니다.");
            return;
        }
        notificationPhase = "closing";
        page = "";
        Qt.callLater(beginNotificationAction);
    }
    function beginNotificationAction() {
        if (notificationPhase !== "closing" || overlay.visible) return;
        const adapter = notificationAction.item;
        if (!adapter || adapter.busy || typeof adapter.open !== "function") {
            finishNotification("알림 센터가 준비되지 않았습니다.");
            return;
        }
        notificationPhase = "opening";
        try { adapter.open(); }
        catch (_) { finishNotification("알림 센터에 연결할 수 없습니다."); }
    }
    function finishNotification(reason) {
        if (!notificationBusy || notificationPhase === "finishing") return;
        notificationPhase = "finishing";
        // Release this request's adapter after its signal has returned.
        Qt.callLater(() => {
            notificationAction.source = "";
            notificationPhase = "idle";
            if (reason) {
                if (page !== "controls") openPage("controls");
                actionMessage = reason;
            }
        });
    }
    Loader {
        id: notificationAction
        onStatusChanged: Qt.callLater(scene.prepareNotificationAction)
    }
    Connections {
        target: notificationAction.item
        function onOpened() {
            if (scene.notificationPhase === "opening") scene.finishNotification("");
        }
        function onFailed(reason) {
            if (scene.notificationPhase === "opening")
                scene.finishNotification(reason ? "알림 센터를 열 수 없습니다. " + reason : "알림 센터를 열 수 없습니다.");
        }
    }
    onNotificationModuleChanged: {
        if (!notificationModule && notificationBusy) finishNotification("알림 센터 모듈을 찾을 수 없습니다.");
    }
    Loader {
        id: windowState
        active: scene.windowStateModule && !scene.standaloneMode && !scene.standaloneMonitor
        Binding {
            target: windowState.item
            property: "screen"
            value: scene.targetScreen
            when: windowState.item !== null
        }
        onActiveChanged: {
            if (active) setSource(Qt.resolvedUrl("ClockWindowState.qml"), {screen: scene.targetScreen});
            else source = "";
        }
    }

    // Capabilities are session-wide. Each output reads the same snapshot,
    // while explicit refresh and standalone control-center opens still probe.
    readonly property bool capabilitiesComplete: capabilityMonitor.state.complete
    function probeCapabilities() {
        capabilityMonitor.probe(standaloneMode && page === "controls");
    }
    function refreshCapabilities() {
        capabilityMonitor.refresh();
    }
    Process {
        id: readWindows
        command: ["python3", scene.helper, "windows"]
        stdout: StdioCollector {
            onStreamFinished: {
                const result = scene.parse(text);
                // A failed read is often transient (KWin busy, a slow helper):
                // keep the windows already listed instead of emptying the sheet.
                if (result.ok) {
                    const current = Array.isArray(result.value) ? result.value : [];
                    if (JSON.stringify(current) !== JSON.stringify(scene.windows))
                        scene.windows = current;
                }
                scene.windowMessage = result.ok ? "열린 창이 없습니다." : "창 목록을 읽을 수 없습니다.";
            }
        }
    }
    Timer { interval: 5000; running: scene.page === "windows" && !scene.standaloneMode; repeat: true; onTriggered: scene.refreshWindows() }
    BridgeProcess {
        id: action
        property string verb: ""
        property int mutationToken: 0
        onFinished: result => {
            // Queued work that does not belong to an open sheet: device steps.
            const keep = item => scene.deviceVerbs.includes(item[0]);
            if (mutationToken) {
                scene.deviceState.finishMutation(mutationToken, result);
                mutationToken = 0;
            }
            if (!result.ok) {
                // Only this action failed. Volume, mute or microphone steps
                // queued behind it (a blocked Wi-Fi toggle, say) still run;
                // a queued capture or window action is dropped with it.
                scene.actionQueue = scene.actionQueue.filter(keep);
                scene.actionMessage = result.message || "실행하지 못했습니다. 다시 시도하세요.";
                if (verb === "desktop-shortcut" || verb === "wifi-disconnect") scene.showNotice(scene.actionMessage);
                if (verb === "activate" || verb === "close") scene.refreshWindows();
            } else if (scene.deviceVerbs.includes(verb)) {
                // DeviceState publishes this result on every output.
                if (verb === "wifi-disconnect") scene.showNotice("선택한 Wi-Fi 연결을 해제했습니다.");
            } else if (verb === "desktop-shortcut") {
                scene.showNotice("바탕 화면에 앱 바로가기를 만들었습니다.");
            } else if (verb === "close") {
                // The window needs a moment to go, or to ask about unsaved work.
                closeRefresh.restart();
            } else {
                // The sheet closes, so its own taps queued behind this action no
                // longer apply. Device changes (volume keys, the wheel) still do.
                scene.actionQueue = scene.actionQueue.filter(keep);
                scene.page = "";
            }
            if (verb === "wifi-disconnect") scene.wifiDisconnecting = "";
            if (verb === "wifi-join-open") scene.wifiOpenJoinFinished(result.ok, result.ok ? "" : result.message || "");
            Qt.callLater(scene.nextAction);
        }
    }

    Variants {
        model: [0, 1, 2, 3]
        Corner {
            required property int modelData
            quadrant: modelData
            theme: scene.theme
            targetScreen: scene.targetScreen
        }
    }

    // KWin's work area is fixed for the life of each output. Shell focus, dock
    // visibility and window-state transitions must never reflow maximized apps.
    PanelWindow {
        id: workArea
        screen: scene.targetScreen
        anchors { top: true; left: true; right: true }
        implicitHeight: 1
        exclusionMode: ExclusionMode.Normal
        exclusiveZone: 32
        color: "transparent"
        mask: Region {}
        // KWin types a layer surface by its namespace; any name it does not know is a normal
        // window that Show Desktop hides. "dock" keeps every shell surface on screen.
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Bottom
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    }
    // A pinned dock reserves its own strip, so maximized apps end above it.
    PanelWindow {
        screen: scene.targetScreen
        visible: scene.dockPinned
        anchors { bottom: true; left: true; right: true }
        implicitHeight: 1
        exclusionMode: ExclusionMode.Normal
        exclusiveZone: dock.baseHeight - dockShadow.padding
        color: "transparent"
        mask: Region {}
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Bottom
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    }
    // "Today" card on the desktop, under every window: the time, the date and the marshmallow.
    readonly property string greeting: {
        const hour = clock.date.getHours();
        return hour < 5 || hour >= 22 ? "늦은 밤이에요" : hour < 11 ? "좋은 아침이에요"
             : hour < 17 ? "좋은 오후예요" : "좋은 저녁이에요";
    }
    readonly property string mood: quiet || clock.date.getHours() >= 23 || clock.date.getHours() < 6 ? "sleep"
                                 : cheering ? "happy" : "calm"
    property bool cheering: false
    property int knownNotes: 0
    readonly property int noteCount: notify ? notify.count : 0
    readonly property int unreadNoteCount: notify && typeof notify.unreadCount === "number" ? notify.unreadCount : noteCount
    onNoteCountChanged: {
        if (noteCount > knownNotes) { cheering = true; calmDown.restart(); }
        knownNotes = noteCount;
    }
    Timer { id: calmDown; interval: 3200; onTriggered: scene.cheering = false }
    DesktopWidgets { id: desktopWidgets; shell: scene; media: scene.shellMedia }
    // The flat bar behind the chips while a window is maximized. It sits one layer below them.
    PanelWindow {
        screen: scene.targetScreen
        visible: scene.flatClock
        anchors { top: true; left: true; right: true }
        implicitHeight: 32
        color: scene.theme.surfaceColor(false, "dock")
        mask: Region {}
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Top
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    }
    // Left chip: the app in front. A tap lists the open windows.
    PanelWindow {
        id: lead
        screen: scene.targetScreen
        visible: !scene.fullscreenWindow
        anchors.top: true
        anchors.left: true
        margins.left: 0
        margins.top: 0
        readonly property var floatingGeometry: scene.floatingChipGeometry(true, leadButton.implicitWidth, leadShadow.padding)
        implicitWidth: scene.flatClock ? leadButton.implicitWidth + 2 * leadShadow.padding : floatingGeometry.windowWidth
        // Reserve room for the shadow below the floating body. Only the
        // middle of the touch target reaches below the visible chip.
        implicitHeight: scene.flatClock ? Design.touchTarget : leadBody.y + leadBody.height + leadShadow.padding
        color: "transparent"
        mask: Region {
            Region { item: leadBody; radius: leadBody.radius }
            // Join both screen edges to the body, including the outer corner.
            Region {
                x: 0
                y: 0
                width: leadButton.width
                height: leadBody.y
            }
            Region {
                x: 0
                y: leadBody.y
                width: scene.flatClock ? 0 : scene.floatingChipInset
                height: leadBody.height
            }
            Region {
                id: leadReach
                x: leadBody.x + leadBody.radius
                y: leadBody.y + leadBody.height
                width: leadBody.width - 2 * leadBody.radius
                height: Math.max(0, leadButton.y + leadButton.height - y)
            }
        }
        property Region materialRegion: Region { item: leadBody; radius: leadBody.radius }
        BackgroundEffect.blurRegion: scene.dockBlurAvailable && !scene.flatClock ? materialRegion : null
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        WlrLayershell.layer: WlrLayer.Overlay
        MaterialSurface {
            id: leadBody
            visible: !(content.item && content.item.chipMorph && scene.sheetOrigin === "lead")
            opacity: scene.startupReveal ? scene.startupReveal.bar : 1
            scale: scene.startupReveal ? scene.startupReveal.barScale : 1
            transformOrigin: Item.Top
            transform: Translate { y: scene.startupReveal ? scene.startupReveal.barY : 0 }
            theme: scene.theme
            surfaceRole: "dock"
            decorative: false
            preserveContentColor: scene.flatClock
            x: scene.flatClock ? 8 : lead.floatingGeometry.x
            y: scene.flatClock ? 0 : lead.floatingGeometry.y
            width: scene.flatClock ? parent.width - 2 * leadShadow.padding : leadButton.implicitWidth
            height: 32
            radius: Math.min(scene.theme.radius, width / 2, height / 2)
            antialiasing: radius > 0
            color: leadButton.down || leadSwipe.active ? scene.theme.pressed : leadButton.hovered ? scene.theme.hover
                 : scene.flatClock ? "transparent" : scene.dockColor
            border.width: scene.flatClock ? 0 : 1
            border.color: scene.theme.highContrast === true ? scene.theme.ink : Qt.rgba(1, 1, 1, 0.10)
            Rectangle {
                anchors.top: parent.top
                anchors.topMargin: 1
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: leadBody.radius
                anchors.rightMargin: leadBody.radius
                height: 1
                color: Qt.rgba(1, 1, 1, scene.theme.isDark ? 0.16 : 0.64)
                visible: !scene.flatClock && scene.theme.highContrast !== true && scene.theme.reduceTransparency !== true
                Accessible.ignored: true
            }
            SurfaceShadow {
                id: leadShadow
                theme: scene.theme
                dark: scene.theme.isDark
                visible: !scene.flatClock
                cornerRadius: leadBody.radius
                depth: leadButton.down ? 0.25 : 0.55
                strength: (typeof scene.theme.shadowStrength === "number" ? scene.theme.shadowStrength / 100 : 1) * 0.55
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                width: (parent.width - 2 * parent.radius) * leadSwipe.progress
                height: 3
                radius: 1.5
                visible: leadSwipe.active
                color: scene.theme.berry
            }
            RowLayout {
                id: leadRow
                anchors.centerIn: parent
                spacing: 8
                // The chip and its input area stay put; its contents lean after the finger.
                transform: Translate { x: leadPull.offset.x; y: leadPull.offset.y }
                Image {
                    visible: scene.activeEntry !== null
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    sourceSize: Qt.size(32, 32)
                    fillMode: Image.PreserveAspectFit
                    source: scene.activeEntry ? Artwork.AppIcons.source(scene.activeEntry, "", "application-x-executable") : ""
                }
                ShellGlyph {
                    visible: scene.activeEntry === null
                    theme: scene.theme
                    source: Fluent.urlFor("user-home")
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
                Text {
                    Layout.maximumWidth: 220
                    text: scene.activeWorkspaceLabel ? qsTr("작업 공간 %1").arg(scene.activeWorkspaceLabel)
                        + (scene.activeEntry ? " · " + scene.activeEntry.name : "")
                        : scene.activeEntry ? scene.activeEntry.name : "바탕 화면"
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: scene.theme.fontFamily
                    font.pixelSize: 14
                    font.weight: Font.Bold
                    font.variableAxes: scene.theme.fontAxes(Font.Bold)
                    color: scene.theme.ink
                }
            }
        }
        QQC.AbstractButton {
            id: leadButton
            x: scene.flatClock ? leadBody.x : 0
            y: 0
            implicitWidth: Math.max(Design.touchTarget + 24, leadRow.implicitWidth + 28)
            width: implicitWidth + (scene.flatClock ? 0 : scene.floatingChipInset)
            height: Design.touchTarget
            Accessible.name: scene.activeWorkspaceLabel ? qsTr("작업 공간 %1, 열린 창 및 작업 공간 보기").arg(scene.activeWorkspaceLabel)
                : "열린 창 보기, " + (scene.activeEntry ? scene.activeEntry.name : "바탕 화면")
            hoverEnabled: true
            contentItem: null
            background: null
            onClicked: scene.openPage("windows", "lead")
            PointerPull { id: leadPull; objectName: "leadPointerPull"; control: leadButton; theme: scene.theme; pressed: leadButton.down }
            SwipeGesture {
                id: leadSwipe
                visualSmoothing: panelMotion.resolved.gestureVelocitySmoothing
                distanceSensitivity: panelMotion.resolved.gestureDistanceSensitivity
                flickSensitivity: panelMotion.resolved.gestureFlickSensitivity
                deviceFactors: panelMotion.resolved.gestureDeviceFactors
                holdDuration: panelMotion.resolved.gestureHoldDuration
                anchors.fill: parent
                z: 1
                enabled: scene.gesturesEnabled && scene.page === ""
                axis: Qt.Vertical
                direction: 1
                commitDistance: 48
                minimumFlickDistance: 24
                onActiveChanged: {
                    if (active) scene.beginPull("windows", "lead");
                    else scene.endPull();
                }
                onTranslationChanged: scene.trackPull(leadSwipe)
                onVisualVelocityChanged: scene.trackPull(leadSwipe)
                onCommitted: scene.commitPull("windows", "lead")
            }
        }
    }
    ToastStack { shell: scene }
    property string imeOutput: ""
    ImePopup {
        theme: scene.theme
        targetScreen: scene.targetScreen
        ime: scene.sessionExtras ? scene.sessionExtras.ime : null
        ownerOutput: scene.imeOutput
    }
    // On a narrow output the island takes a row of its own under the chips.
    // Desktop cards and notification popups start below that row instead of
    // under the folded pill. It only moves when the output or chips change.
    readonly property real islandRowBottom: islandWindow.separateRow
        ? islandWindow.margins.top + island.compactHeight + 8 : 0
    // Popups also stay clear of the island while it is open in that row, so a
    // new notification is never hidden behind it.
    readonly property real islandBottom: islandWindow.separateRow && island.active
        ? Math.max(islandRowBottom, islandWindow.margins.top + island.targetHeight + 8) : islandRowBottom
    // Centre: the island for a timer, music, or a level that just changed.
    PanelWindow {
        id: islandWindow
        screen: scene.targetScreen
        visible: !scene.fullscreenWindow && (island.active || island.body.opacity > 0)
        anchors.top: true
        // Leave the app and status chips usable, including on portrait displays.
        readonly property real compactSafeWidth: Math.max(0, scene.targetScreen.width
            - 2 * (Math.max(lead.implicitWidth + lead.margins.left, top.implicitWidth + top.margins.right) + 8))
        // The island opens in place: the one pill stretches out and down from
        // where it sits between the chips. It only takes a row of its own
        // under them when the expanded controls would not fit between the chips.
        readonly property bool separateRow: compactSafeWidth < 240
        // Give the island visible breathing room from the top edge and bar.
        readonly property int standardMargin: separateRow ? Math.max(lead.implicitHeight, top.implicitHeight) + 10
                                                         : scene.flatClock ? 3 : scene.floatingChipInset
        margins.top: Math.max(0, standardMargin + (scene.theme.islandTopMargin === "tight" ? -4
            : scene.theme.islandTopMargin === "relaxed" ? 6 : 0))
        readonly property int islandShadowPad: 22
        // Reserve one bounded output-local surface. Activity changes and
        // animation frames change only the internal pill and input mask.
        readonly property int islandOverlayHeight: Motion.islandOverlayHeight(
            scene.targetScreen.height, margins.top, islandShadowPad, island.layoutScale)
        implicitWidth: Math.ceil(island.widthLimit) + 2 * islandShadowPad
        implicitHeight: islandOverlayHeight + islandShadowPad
        color: "transparent"
        // The input region follows the pill's destination, not its animation.
        mask: Region {
            x: Math.round(island.x + (island.width - island.inputWidth) / 2); y: island.y
            width: island.inputWidth
            height: island.inputHeight
            radius: island.inputRadius
            Region { item: islandReach }
        }
        // When the folded pill is sleeker than 48px, a tap just under it still
        // opens it so the accessible touch target stays a full 48px.
        Item {
            id: islandReach
            objectName: "islandReach"
            readonly property bool wanted: island.active
                && !island.expanded && island.inputHeight < Design.touchTarget
            x: Math.round(island.x + (island.width - island.inputWidth) / 2 + island.inputRadius)
            y: island.y + island.inputHeight
            width: wanted ? Math.max(0, island.inputWidth - 2 * island.inputRadius) : 0
            height: wanted ? Design.touchTarget - island.inputHeight : 0
            TapHandler { id: reachPress; onTapped: island.expand() }
        }
        // Explicit local IPC diagnostics. The frame clock is idle unless
        // a probe is armed AND the visible island is actually morphing.
        Item {
            id: islandProbe
            width: 0; height: 0
            property bool armed: false
            property bool invalidated: false
            property bool skipFrame: true
            property real targetHz: 60
            property int widthChanges: 0
            property int heightChanges: 0
            property int morphRuns: 0
            property int finishVisibleSamples: 0
            property int finishHeldSamples: 0
            property int finishRasterChanges: 0
            property int finishComparedPairs: 0
            property int finishPainted: 0
            property string previousHeldRaster: ""
            property var intervals: []
            property var captureDisplay: null
            property string captureGraphicsQuality: ""
            readonly property string graphicsQuality: scene.theme.effectiveGraphicsQuality || scene.theme.graphicsQuality
            readonly property var display: Motion.frameDisplayContext(Screen.width, Screen.height,
                Screen.devicePixelRatio, GraphicsInfo.api === GraphicsInfo.Software ? "software"
                : GraphicsInfo.api === GraphicsInfo.OpenGL ? "opengl"
                : GraphicsInfo.api === GraphicsInfo.Vulkan ? "vulkan" : "unknown")
            readonly property string geometryKey: JSON.stringify([display, graphicsQuality, scene.targetScreen.width, scene.targetScreen.height,
                islandWindow.implicitWidth, islandWindow.implicitHeight, islandWindow.margins.top])
            onGeometryKeyChanged: if (armed) { invalidated = true; armed = false; deadline.stop(); }
            function begin(refresh) {
                if (armed) return "already-armed";
                // Rejected attempts must not let end() return a stale successful report.
                intervals = []; captureDisplay = null; captureGraphicsQuality = ""; invalidated = false;
                if (!islandWindow.visible || island.morphing || !display) return "start-with-visible-resting-island";
                if (!Number.isFinite(refresh) || refresh < 30 || refresh > 360) return "invalid-refresh";
                if (!["simple","balanced","precise"].includes(graphicsQuality)) return "invalid-graphics-quality";
                targetHz = refresh;
                intervals = []; widthChanges = 0; heightChanges = 0; morphRuns = 0;
                finishVisibleSamples = 0; finishHeldSamples = 0;
                finishRasterChanges = 0; finishComparedPairs = 0;
                finishPainted = 0; previousHeldRaster = "";
                captureDisplay = display; captureGraphicsQuality = graphicsQuality;
                invalidated = false; armed = true;
                deadline.restart();
                return "armed";
            }
            function end() {
                armed = false; deadline.stop();
                const captured = captureDisplay;
                const samples = intervals;
                const quality = captureGraphicsQuality;
                // A successful result belongs to one capture, not every end() call.
                captureDisplay = null; intervals = []; captureGraphicsQuality = "";
                if (invalidated) return JSON.stringify({error: "geometry-or-visibility-changed"});
                if (!captured) return JSON.stringify({error: "no-frame-samples"});
                const report = Motion.frameReportJSON(samples, targetHz, {channel: "island",
                    source: "live", scenario: "morph", display: captured, captureTargetHz: targetHz,
                    graphicsQuality: quality});
                if (!report) return JSON.stringify({error: "no-frame-samples"});
                const result = JSON.parse(report);
                result.ownerGeometry = {widthChanges: widthChanges, heightChanges: heightChanges, morphRuns: morphRuns};
                result.finishRaster = {visibleSamples: finishVisibleSamples, heldSamples: finishHeldSamples,
                    comparedPairs: finishComparedPairs, rasterChanges: finishRasterChanges,
                    paintedDuringMorph: finishPainted};
                return JSON.stringify(result);
            }
            Timer { id: deadline; interval: 30000; onTriggered: islandProbe.armed = false }
            Connections {
                target: islandWindow
                function onWidthChanged() { if (islandProbe.armed) ++islandProbe.widthChanges; }
                function onHeightChanged() { if (islandProbe.armed) ++islandProbe.heightChanges; }
                function onVisibleChanged() {
                    if (islandProbe.armed && !islandWindow.visible) {
                        islandProbe.invalidated = true; islandProbe.armed = false; deadline.stop();
                    }
                }
            }
            Connections {
                target: island.body ? island.body.finishRaster : null
                enabled: islandProbe.armed
                function onPainted() {
                    const raster = island.body ? island.body.finishRaster : null;
                    if (island.morphing && raster && raster.visible)
                        ++islandProbe.finishPainted;
                }
            }
            function sampleFinish() {
                const raster = island.body ? island.body.finishRaster : null;
                if (!raster || !raster.visible || !raster.available) {
                    previousHeldRaster = "";
                    return;
                }
                ++finishVisibleSamples;
                if (!raster.holdRaster || raster.rasterSize.width <= 0 || raster.rasterSize.height <= 0) {
                    previousHeldRaster = "";
                    return;
                }
                ++finishHeldSamples;
                const key = JSON.stringify([raster.rasterSize.width, raster.rasterSize.height, raster.rasterRadius]);
                if (previousHeldRaster !== "") {
                    ++finishComparedPairs;
                    if (key !== previousHeldRaster) ++finishRasterChanges;
                }
                previousHeldRaster = key;
            }
            FrameAnimation {
                running: islandProbe.armed && islandWindow.visible && island.morphing
                onRunningChanged: if (running) {
                    islandProbe.skipFrame = true; ++islandProbe.morphRuns;
                    islandProbe.previousHeldRaster = "";
                }
                onTriggered: {
                    if (islandProbe.skipFrame) { islandProbe.skipFrame = false; return; }
                    const ms = frameTime * 1000;
                    if (Number.isFinite(ms) && ms > 0 && ms <= 10000 && islandProbe.intervals.length < 240) {
                        islandProbe.intervals.push(ms);
                        islandProbe.sampleFinish();
                    }
                    if (islandProbe.intervals.length >= 240) { islandProbe.armed = false; deadline.stop(); }
                }
            }
        }
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        // Passive notices never take keys. An explicitly opened island accepts
        // compositor-granted focus and releases it as soon as it closes or hides.
        WlrLayershell.keyboardFocus: island.expanded && island.presentationVisible
            ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None
        WlrLayershell.layer: WlrLayer.Overlay
        Island {
            id: island
            TapHandler { id: islandPress; gesturePolicy: TapHandler.DragThreshold }
            x: Math.round((parent.width - width) / 2)
            y: 0
            theme: scene.theme
            availableWidth: islandWindow.separateRow
                ? Math.max(1, scene.targetScreen.width - 2 * islandWindow.islandShadowPad - 16)
                : islandWindow.compactSafeWidth
            availableHeight: islandWindow.islandOverlayHeight
            compactHeight: Math.round((scene.flatClock && !islandWindow.separateRow ? 26 : 34) * island.layoutScale)
            presentationActive: islandWindow.visible
            gesturesEnabled: scene.gesturesEnabled
            timer: scene.shellTimer
            media: scene.shellMedia
            sharedSpectrum: scene.sharedSpectrum
            level: scene.shownLevel
            levelMuted: audioState ? audioState.muted === true : false
            notice: scene.islandNotice
            noticeAction: scene.islandNoticeAction ? scene.islandNoticeAction.label : ""
            noticeActionName: scene.islandNoticeAction ? scene.islandNoticeAction.name || "" : ""
            noticeActionToken: scene.islandNoticeAction
            onNoticeActionTriggered: scene.runNoticeAction()
            onExpandedChanged: if (expanded) island.requestControlsFocus()
        }
    }
    Loader {
        id: screenIdleAdapter
        active: scene.standaloneMode && !!scene.idleInhibit && scene.idleInhibit.screenAvailable
        source: Qt.resolvedUrl("standalone/ScreenIdleAdapter.qml")
        Binding { target: screenIdleAdapter.item; property: "window"; value: top; when: screenIdleAdapter.item !== null }
        Binding { target: screenIdleAdapter.item; property: "enabled"; value: !!scene.idleInhibit && scene.idleInhibit.screenRequested && top.visible; when: screenIdleAdapter.item !== null }
    }
    PanelWindow {
        id: top
        screen: scene.targetScreen
        anchors.top: true
        anchors.right: true
        margins.top: 0
        margins.right: 0
        readonly property var floatingGeometry: scene.floatingChipGeometry(false, status.implicitWidth, statusShadow.padding)
        implicitWidth: scene.flatClock ? status.implicitWidth + 2 * statusShadow.padding : floatingGeometry.windowWidth
        // The flat bar is drawn inside the reserved 32px. Only the chip's own touch
        // target reaches 16px further, over the app's title bar under the chip.
        implicitHeight: scene.flatClock ? Design.touchTarget : statusBody.y + statusBody.height + statusShadow.padding
        color: "transparent"
        mask: Region {
            Region {
                x: statusBody.x; y: statusBody.y
                width: statusBody.width; height: statusBody.height
                radius: statusBody.radius
            }
            // Join both screen edges to the body, including the outer corner.
            Region {
                x: statusBody.x
                y: 0
                width: status.width
                height: statusBody.y
            }
            Region {
                x: statusBody.x + statusBody.width
                y: statusBody.y
                width: scene.flatClock ? 0 : scene.floatingChipInset
                height: statusBody.height
            }
            // Extend the middle of the target below the chip. Its rounded
            // cutouts and the rest of its shadow still pass through to other apps.
            Region {
                id: statusReach
                x: statusBody.x + statusBody.radius
                y: statusBody.y + statusBody.height
                width: statusBody.width - 2 * statusBody.radius
                height: Math.max(0, status.y + status.height - y)
            }
        }
        property Region materialRegion: Region { item: statusBody; radius: statusBody.radius }
        BackgroundEffect.blurRegion: scene.dockBlurAvailable && !scene.flatClock ? materialRegion : null
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        // Let a press finish opening Controls before keyboard focus leaves the app.
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        WlrLayershell.layer: WlrLayer.Overlay
        MaterialSurface {
            id: statusBody
            visible: !(content.item && content.item.chipMorph && scene.sheetOrigin === "status")
            opacity: scene.startupReveal ? scene.startupReveal.bar : 1
            scale: scene.startupReveal ? scene.startupReveal.barScale : 1
            transformOrigin: Item.Top
            transform: Translate { y: scene.startupReveal ? scene.startupReveal.barY : 0 }
            theme: scene.theme
            surfaceRole: "dock"
            decorative: false
            preserveContentColor: scene.flatClock
            // On the flat bar the chip keeps its place and only loses its own surface and shadow.
            x: scene.flatClock ? parent.width - width - 8 : top.floatingGeometry.x
            y: scene.flatClock ? 0 : top.floatingGeometry.y
            width: scene.flatClock ? parent.width - 2 * statusShadow.padding : status.implicitWidth
            height: 32
            radius: Math.min(scene.theme.radius, width / 2, height / 2)
            antialiasing: radius > 0
            color: status.visualFocus || status.down || statusSwipe.active ? scene.theme.pressed
                   : status.hovered ? scene.theme.hover : scene.flatClock ? "transparent"
                   : scene.dockColor
            border.width: scene.flatClock ? 0 : 1
            border.color: scene.theme.highContrast === true ? scene.theme.ink : Qt.rgba(1, 1, 1, 0.10)
            Rectangle {
                anchors.top: parent.top
                anchors.topMargin: 1
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: statusBody.radius
                anchors.rightMargin: statusBody.radius
                height: 1
                color: Qt.rgba(1, 1, 1, scene.theme.isDark ? 0.16 : 0.64)
                visible: !scene.flatClock && scene.theme.highContrast !== true && scene.theme.reduceTransparency !== true
                Accessible.ignored: true
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                width: (parent.width - 2 * parent.radius) * statusSwipe.progress
                height: 3
                radius: 1.5
                visible: statusSwipe.active
                color: scene.theme.berry
            }
            SurfaceShadow {
                id: statusShadow
                theme: scene.theme
                dark: scene.theme.isDark
                visible: !scene.flatClock
                cornerRadius: statusBody.radius
                depth: status.down ? 0.25 : 0.55
                strength: (typeof scene.theme.shadowStrength === "number" ? scene.theme.shadowStrength / 100 : 1) * 0.55
            }
            RowLayout {
                id: statusRow
                x: (parent.width - width) / 2
                anchors.verticalCenter: parent.verticalCenter
                spacing: 12
                // The chip and its input area stay put; its contents lean after the finger.
                transform: Translate { x: statusPull.offset.x; y: statusPull.offset.y }
                Text {
                    // On a narrow screen the date gives way so the island keeps the centre.
                    visible: scene.targetScreen.width >= 720 && !(scene.recordingTool && scene.recordingTool.busy)
                    text: Qt.locale("ko_KR").toString(scene.clock.date, "M월 d일 ddd")
                    font.family: scene.theme.fontFamily
                    font.pixelSize: 14
                    font.variableAxes: scene.theme.fontAxes(Font.Normal)
                    color: scene.theme.secondary
                }
                Text {
                    visible: !!scene.recordingTool && scene.recordingTool.busy
                    text: visible ? scene.recordingTool.statusLabel : ""
                    font.family: scene.theme.fontFamily
                    font.pixelSize: 13
                    font.weight: Font.Bold
                    font.variableAxes: scene.theme.fontAxes(Font.Bold)
                    color: scene.theme.berry
                    Accessible.ignored: true
                }
                ShellGlyph {
                    visible: !!scene.device && !!scene.device.wifi && scene.device.wifi.enabled === true && scene.device.wifi.name !== ""
                    theme: scene.theme
                    source: Fluent.urlFor("wifi")
                    Layout.preferredWidth: 17
                    Layout.preferredHeight: 17
                }
                RowLayout {
                    id: bellSegment
                    visible: !!scene.notify && scene.notify.count > 0
                    spacing: 3
                    ShellGlyph {
                        theme: scene.theme
                        tone: scene.unreadNoteCount > 0 ? scene.theme.berry : scene.theme.secondary
                        source: Fluent.urlFor("notifications")
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                    }
                    Text {
                        visible: scene.unreadNoteCount > 0
                        text: scene.unreadNoteCount
                        // Digits keep one width each, so a changing number never shifts the chip.
                        font.features: ({"tnum": 1})
                        font.family: scene.theme.fontFamily
                        font.pixelSize: 13
                        font.weight: Font.Bold
                        font.variableAxes: scene.theme.fontAxes(Font.Bold)
                        color: scene.theme.berry
                    }
                }
                ShellGlyph {
                    visible: scene.quiet
                    theme: scene.theme
                    source: Fluent.urlFor("moon")
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
                ShellGlyph {
                    objectName: "audioInputIndicator"
                    visible: scene.audioInputActive
                    theme: scene.theme
                    tone: scene.theme.berry
                    source: Fluent.urlFor("audio-input-microphone")
                    Layout.preferredWidth: 18
                    Layout.preferredHeight: 18
                    Accessible.ignored: true
                }
                // Only while muted: why there is no sound, without opening Controls.
                ShellGlyph {
                    visible: scene.soundMuted
                    opacity: 0.55
                    theme: scene.theme
                    source: Fluent.urlFor("speaker")
                    Layout.preferredWidth: 16
                    Layout.preferredHeight: 16
                }
                RowLayout {
                    id: batterySegment
                    visible: batteryGlyph.indicatorState !== null
                    spacing: 4
                    Accessible.ignored: true
                    BatteryIndicator {
                        id: batteryGlyph
                        objectName: "statusBatteryIndicator"
                        theme: scene.theme
                        reading: scene.batteryState?.reading ?? null
                        Layout.preferredWidth: implicitWidth
                        Layout.preferredHeight: implicitHeight
                    }
                    Text {
                        text: batteryGlyph.indicatorState ? batteryGlyph.reading.percent + "%" : ""
                        Accessible.ignored: true
                        font.features: ({"tnum": 1})
                        font.family: scene.theme.fontFamily
                        font.pixelSize: 14
                        font.weight: batteryGlyph.warning ? Font.Bold : Font.Normal
                        font.variableAxes: scene.theme.fontAxes(font.weight)
                        color: batteryGlyph.tone
                    }
                }
                Text {
                    text: status.text
                    font.features: ({"tnum": 1})
                    font.family: scene.theme.fontFamily
                    font.pixelSize: 15
                    font.weight: Font.Bold
                    font.variableAxes: scene.theme.fontAxes(Font.Bold)
                    color: scene.theme.ink
                }
            }
        }
        QQC.AbstractButton {
            id: status
            x: statusBody.x
            y: 0
            implicitWidth: Math.max(Design.touchTarget + 32, statusRow.implicitWidth + 28)
            width: implicitWidth + (scene.flatClock ? 0 : scene.floatingChipInset)
            height: Design.touchTarget
            text: Qt.formatTime(scene.clock.date, "HH:mm")
            Accessible.name: "제어 센터 열기, " + text
                + (bellSegment.visible ? (scene.unreadNoteCount > 0 ? ", 새 알림 " + scene.unreadNoteCount + "개" : ", 새 알림 없음") : "")
                + (scene.recordingTool && scene.recordingTool.busy ? ", " + scene.recordingTool.statusLabel : "")
                + (scene.audioInputActive ? ", 오디오 입력 연결 중" : "")
                + (scene.soundMuted ? ", 음소거" : "")
                + (batterySegment.visible ? ", " + scene.batteryState.detailSummary : "")
            focusPolicy: Qt.StrongFocus
            hoverEnabled: true
            contentItem: null
            background: null
            // Pointer presses can select a shortcut within the existing chip.
            // Keyboard activation opens the Control Center at its default position.
            property string pointerDestination: ""
            function overBattery(x) {
                if (!batterySegment.visible) return false;
                const left = batterySegment.mapToItem(status, 0, 0).x;
                return x >= left && x <= left + batterySegment.width;
            }
            function overBell(x) {
                if (!bellSegment.visible || !scene.notify) return false;
                const left = bellSegment.mapToItem(status, 0, 0).x;
                return x >= left - 8 && x <= left + bellSegment.width + 8;
            }
            function activateFromKey(event) {
                event.accepted = true;
                if (!event.isAutoRepeat) scene.openPage("controls", "status");
            }
            Keys.onReturnPressed: event => activateFromKey(event)
            Keys.onEnterPressed: event => activateFromKey(event)
            TapHandler {
                id: statusPointer
                gesturePolicy: TapHandler.DragThreshold
                onPressedChanged: {
                    if (pressed) {
                        const x = point.position.x;
                        status.pointerDestination = status.overBell(x) ? "notifications"
                            : status.overBattery(x) ? "battery" : "";
                    } else {
                        // The button consumes the captured intent before the next event.
                        Qt.callLater(() => { if (!statusPointer.pressed) status.pointerDestination = ""; });
                    }
                }
            }
            onClicked: {
                const destination = pointerDestination;
                pointerDestination = "";
                const page = destination === "notifications" ? "notifications" : "controls";
                if (scene.openPage(page, "status") && destination === "battery" && batterySegment.visible)
                    scene.focusSetting("batteryInfoStatus");
            }
            // The wheel over the chip changes the volume, one step per notch.
            // Trackpads send many small deltas; they add up to whole steps.
            WheelHandler {
                id: statusWheel
                target: null
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                orientation: Qt.Vertical
                property real pending: 0
                onWheel: event => {
                    const delta = event.angleDelta.y !== 0 ? event.angleDelta.y
                                : event.pixelDelta.y * 120 / 48;
                    // A change of direction starts counting again.
                    if (delta * pending < 0) pending = 0;
                    pending += delta;
                    wheelRest.restart();
                    let steps = 0;
                    while (Math.abs(pending) >= 120 && Math.abs(steps) < 3) {
                        steps += pending > 0 ? 1 : -1;
                        pending -= pending > 0 ? 120 : -120;
                    }
                    if (Math.abs(pending) >= 120) pending = 0;
                    for (let i = 0; i < Math.abs(steps); ++i)
                        scene.runAction("sound", steps > 0 ? "up" : "down");
                }
            }
            Timer { id: wheelRest; interval: 400; onTriggered: statusWheel.pending = 0 }
            PointerPull { id: statusPull; objectName: "statusPointerPull"; control: status; theme: scene.theme; pressed: status.down }
            SwipeGesture {
                id: statusSwipe
                visualSmoothing: panelMotion.resolved.gestureVelocitySmoothing
                distanceSensitivity: panelMotion.resolved.gestureDistanceSensitivity
                flickSensitivity: panelMotion.resolved.gestureFlickSensitivity
                deviceFactors: panelMotion.resolved.gestureDeviceFactors
                holdDuration: panelMotion.resolved.gestureHoldDuration
                anchors.fill: parent
                z: 1
                enabled: scene.gesturesEnabled && scene.page === ""
                axis: Qt.Vertical
                direction: 1
                commitDistance: 48
                minimumFlickDistance: 24
                onActiveChanged: {
                    if (active) scene.beginPull("controls", "status");
                    else scene.endPull();
                }
                onTranslationChanged: scene.trackPull(statusSwipe)
                onVisualVelocityChanged: scene.trackPull(statusSwipe)
                onCommitted: scene.commitPull("controls", "status")
            }
        }
    }
    PanelWindow {
        id: dock
        property bool snappingMotion: false
        MotionStyle {
            id: dockMotion
            objectName: "dockMotion"
            theme: scene.theme
            channel: "dock"
            onSignatureChanged: {
                if (!bubble) return;
                dock.snappingMotion = true;
                if (dockSwipe) dockSwipe.cancel();
                if (edgeSwipe) edgeSwipe.cancel();
                if (edgeDwell) edgeDwell.stop();
                dockReboundMotion.stop();
                dock.settleIconOrder();
                dock.restingSwipeOffset = 0;
                dock.swipeStartOffset = 0;
                dock.snappingMotion = false;
            }
        }
        readonly property int contentInset: 8
        readonly property int buttonSize: scene.targetScreen.width < 600 ? 48 : 56
        readonly property int baseHeight: dockRow.implicitHeight + 2 * (contentInset + dockShadow.padding)
        // A small label above a dock icon. A long press turns it into a menu for that app.
        property string bubbleText: ""
        property var bubbleRow: null
        property Item bubbleItem: null
        property bool bubbleMenu: false
        property bool bubbleByKey: false
        property bool bubbleAuto: false
        // Opened by a long press or a right click: it stays while it is used.
        property bool bubbleHeld: false
        // The menu choice that had the keyboard, kept across a rebuilt menu.
        property string bubbleFocusKind: ""
        // Ten icons fit; running apps beyond them are counted on "+N".
        readonly property int iconCap: 10
        property int overflowCount: 0
        function menuHasFocus() {
            const window = bubble.Window.window;
            for (let node = window ? window.activeFocusItem : null; node; node = node.parent)
                if (node === bubble) return true;
            return false;
        }
        // A keyboard-opened menu closes once the keyboard leaves it and its icon.
        function followMenuFocus() {
            if (!bubbleMenu || bubbleAuto || !bubbleByKey || menuHasFocus()) return;
            const window = bubble.Window.window;
            const focused = window ? window.activeFocusItem : null;
            if (focused && focused === bubbleItem) return;
            hideBubble();
        }
        // Left and Right walk every dock button in order, wrapping at the ends.
        function dockStops() {
            const stops = [dockApps];
            for (let i = 0; i < pinnedRepeater.count; ++i) {
                const item = pinnedRepeater.itemAt(i);
                if (item) stops.push(item);
            }
            for (const item of [dockOverflow, dockHome, dockWindows, dockControls]) if (item.visible) stops.push(item);
            return stops;
        }
        function moveDockFocus(step) {
            const stops = dockStops();
            const at = stops.findIndex(item => item.activeFocus);
            if (at < 0) return false;
            stops[(at + step + stops.length) % stops.length].forceActiveFocus(Qt.TabFocusReason);
            return true;
        }
        function reopenMenu(source, kind, byKey) {
            if (!source || !source.row || !source.row.entry || !source.visible) return;
            bubbleFocusKind = kind;
            showBubble(source.row.entry.name, source, source.row, byKey ? "key" : true);
        }
        readonly property bool previewAvailable: !!scene.taskMonitor
            && typeof scene.taskMonitor.windowCards === "function"
            && typeof scene.taskMonitor.requestWindow === "function"
        readonly property var previewRows: {
            if (!bubbleMenu || !previewAvailable || !bubbleRow || !bubbleRow.running) return [];
            const revision = scene.taskMonitor.windowRevision;
            return scene.taskMonitor.windowCards(bubbleRow.running, scene.outputRect);
        }
        ListModel { id: windowCardRows }
        function syncPreview() {
            const keys = [];
            const values = Object.create(null);
            for (const row of previewRows) {
                keys.push(row.key);
                values[row.key] = {windowTitle: row.title, minimized: row.minimized, captureAllowed: row.captureAllowed === true};
            }
            ListSync.syncKeyed(windowCardRows, "windowKey", keys, values);
        }
        onPreviewRowsChanged: syncPreview()
        readonly property bool bubbleShown: bubbleText !== "" && scene.dockShown
        // The bubble's visual lifetime is independent of its logical content:
        // hideBubble clears window identities immediately, including capture.
        MotionTransition {
            id: bubblePose
            objectName: "dockBubbleTransition"
            visible: false
            style: dockMotion
            presentationActive: dock.bubbleShown
            animateOnCompleted: false
            entryX: 0
            entryY: dockMotion.spatial ? Math.min(10, dockMotion.travel) : 0
            entryScale: dockMotion.spatial ? Math.max(0.9, Math.min(0.97, dockMotion.entryScale)) : 1
            onPresentationActiveChanged: if (presentationActive && initialized) replayContinuous()
        }
        onBubbleMenuChanged: if (bubbleShown && bubblePose && bubblePose.initialized) bubblePose.replayContinuous()
        function showBubble(text, item, row, menu) {
            bubbleRest.stop();
            previewDwell.stop();
            previewLeave.stop();
            bubbleText = text;
            bubbleItem = item;
            bubbleRow = row;
            bubbleByKey = menu === "key";
            bubbleHeld = menu === true;
            bubbleAuto = false;
            bubbleMenu = (menu === true || menu === "key") && row !== null;
            if (bubbleMenu) bubbleRest.restart();
            else if (previewAvailable && row && row.running && item.hovered
                     && Number(scene.runningCounts[row.running]) >= 2)
                previewDwell.restart();
        }
        function hideBubble() {
            bubbleRest.stop();
            previewDwell.stop();
            previewLeave.stop();
            bubbleText = "";
            bubbleRow = null;
            bubbleItem = null;
            bubbleMenu = false;
            bubbleByKey = false;
            bubbleHeld = false;
            bubbleAuto = false;
            bubbleFocusKind = "";
        }
        function leaveBubble(item) {
            if (bubbleItem !== item) return;
            previewDwell.stop();
            if (bubbleAuto) previewLeave.restart();
            else if (!bubbleMenu) hideBubble();
        }
        function restoreBubbleFocus() {
            const from = bubbleItem;
            hideBubble();
            if (from) from.forceActiveFocus(Qt.BacktabFocusReason);
        }
        function windowAction(key, close) {
            const row = bubbleRow;
            if (!row || !row.running || !previewAvailable
                    || !scene.taskMonitor.requestWindow(row.running, key, close)) {
                scene.showNotice("해당 창이 이미 닫혔거나 사용할 수 없습니다.");
                return;
            }
            if (!close) {
                hideBubble();
                scene.dismissDock();
            }
        }
        Timer {
            id: previewDwell
            interval: 360
            onTriggered: {
                if (!dock.bubbleItem || !dock.bubbleItem.hovered || !dock.bubbleRow
                        || !dock.previewAvailable || Number(scene.runningCounts[dock.bubbleRow.running]) < 2)
                    return;
                dock.bubbleAuto = true;
                dock.bubbleMenu = true;
                if (!dock.previewRows.length) dock.hideBubble();
            }
        }
        Timer {
            id: previewLeave
            interval: 160
            onTriggered: if (dock.bubbleAuto && !bubbleHover.hovered
                && (!dock.bubbleItem || !dock.bubbleItem.hovered)) dock.hideBubble()
        }
        // Dock icons are rows keyed by app. A window opening or closing, or a
        // settings save, updates only the rows it changes, so the other icons
        // keep their press, keyboard focus and long-press menu.
        ListModel { id: pinnedRows }
        readonly property var entryByKey: Object.create(null)
        property int entryVersion: 0
        property bool pinnedReady: false
        readonly property bool canPresentIconOrder: scene.dockShown && dockMotion.spatial
            && !!pinnedScroll && !pinnedScroll.moving
        readonly property bool canReorderIcons: canPresentIconOrder && pinnedScroll.interactionLocks === 0
        onCanPresentIconOrderChanged: if (!canPresentIconOrder) settleIconOrder()
        onCanReorderIconsChanged: {
            if (!canPresentIconOrder || !pinnedRepeater) return;
            // A press must not move its own hit target. Hold the real
            // delegate at its current pose until the pointer releases it.
            for (let i = 0; i < pinnedRepeater.count; ++i) {
                const icon = pinnedRepeater.itemAt(i);
                if (!icon) continue;
                if (!canReorderIcons) icon.freezeOrder();
                else icon.resumeOrder();
            }
        }
        function settleIconOrder() {
            if (!pinnedRepeater) return;
            for (let i = 0; i < pinnedRepeater.count; ++i) {
                const icon = pinnedRepeater.itemAt(i);
                if (icon) icon.settleOrder();
            }
        }
        function snapshotIconOrder() {
            const poses = Object.create(null);
            if (!pinnedRepeater || !canReorderIcons || !pinnedReady) return poses;
            for (let i = 0; i < pinnedRepeater.count; ++i) {
                const icon = pinnedRepeater.itemAt(i);
                if (icon) poses[icon.appKey] = {paintX: icon.x + icon.orderOffset,
                    targetX: icon.x, velocity: icon.orderVelocity()};
            }
            return poses;
        }
        function rowFor(key, running, pinnedApp, version) {
            return {entry: entryByKey[key] || null, pinned: pinnedApp === true, running: running || ""};
        }
        function syncPinned() {
            const keys = [];
            const accepted = new Set();
            const values = Object.create(null);
            const oldKeys = [];
            const versions = new Map();
            for (let i = 0; i < pinnedRows.count; ++i) {
                const row = pinnedRows.get(i);
                oldKeys.push(row.appKey);
                versions.set(row.appKey, row.entryVersion);
            }
            let overflow = 0;
            for (const row of scene.pinnedEntries) {
                const key = String(row.entry.id);
                if (accepted.has(key)) continue;
                if (row.pinned !== true && keys.length >= iconCap) {
                    overflow += 1;
                    continue;
                }
                // A changed entry (an app lab override) gets a new version, so
                // its row re-reads it without being rebuilt.
                if (entryByKey[key] !== row.entry) {
                    entryByKey[key] = row.entry;
                    entryVersion += 1;
                    values[key] = {entryVersion: entryVersion};
                }
                keys.push(key);
                accepted.add(key);
                values[key] = Object.assign({entryVersion: versions.get(key) || 0}, values[key] || {},
                                            {running: row.running || "", isPinned: row.pinned === true});
            }
            const changed = oldKeys.length !== keys.length || oldKeys.some((key, i) => key !== keys[i]);
            const poses = changed ? snapshotIconOrder() : null;
            ListSync.syncKeyed(pinnedRows, "appKey", keys, values);
            if (poses && canReorderIcons) {
                for (let i = 0; i < pinnedRepeater.count; ++i) {
                    const icon = pinnedRepeater.itemAt(i);
                    if (icon && poses[icon.appKey]) icon.retargetOrder(poses[icon.appKey]);
                }
            } else if (changed) settleIconOrder();
            pinnedReady = true;
            overflowCount = overflow;
            for (const key of Object.keys(entryByKey)) if (!accepted.has(key)) delete entryByKey[key];
            if (bubbleRow && bubbleRow.entry) {
                const key = String(bubbleRow.entry.id);
                if (values[key]) bubbleRow = rowFor(key, values[key].running, values[key].isPinned);
                else hideBubble();
            }
        }
        Connections {
            target: scene
            function onPinnedEntriesChanged() { dock.syncPinned(); }
        }
        Component.onCompleted: { syncPinned(); syncPreview(); }
        // A label rests after a moment. A menu opened by the keyboard, or one
        // holding the keyboard, stays until Esc or the focus leaves it; a long
        // press keeps it for a generous while, since a tap elsewhere goes to the app.
        Timer {
            id: bubbleRest
            objectName: "dockBubbleRest"
            interval: dock.bubbleHeld ? 30000 : 5000
            onTriggered: {
                if (bubbleHover.hovered || (dock.bubbleMenu && !dock.bubbleAuto && (dock.bubbleByKey || dock.menuHasFocus())))
                    return;
                dock.hideBubble();
            }
        }
        Connections {
            target: dockBody.Window.window
            ignoreUnknownSignals: true
            function onActiveFocusItemChanged() { Qt.callLater(dock.followMenuFocus); }
        }
        Connections {
            target: scene
            function onDockShownChanged() { if (!scene.dockShown) dock.hideBubble(); }
        }
        MotionTransition {
            id: dockTransition
            objectName: "dockMotionTransition"
            style: dockMotion
            entryX: 0
            exitX: 0
            entryY: dockMotion.spatial ? dock.baseHeight : 0
            exitY: dockMotion.spatial ? dock.baseHeight : 0
            entryScale: dockMotion.spatial ? Math.max(0.94, Math.min(0.96, dockMotion.entryScale)) : 1
            exitScale: dockMotion.spatial ? Math.max(0.94, Math.min(0.96, dockMotion.exitScale)) : 1
            shown: scene.dockShown
            tracking: edgeSwipe.active
            // The dock rises with the finger: one dock height of travel is a full reveal.
            readonly property real pullTravel: Math.max(64, dock.baseHeight)
            readonly property var pullResponse: Motion.pullResponse(dockMotion, -edgeSwipe.translation, pullTravel, 24)
            function follow() { Motion.followEdgePull(dockTransition); }
            trackProgress: pullResponse.offset / pullTravel
            trackVelocity: -edgeSwipe.visualVelocity * pullResponse.gain / pullTravel
            measurePaintVelocity: dockShadow.gpuTrailAvailable
        }
        readonly property real reveal: dockTransition.reveal
        readonly property real fadeAmount: dockTransition.fadeAmount
        property real restingSwipeOffset: 0
        property real swipeStartOffset: 0
        readonly property var swipeResponse: dockMotion.boundedDragResponse(dockSwipe.translation,
            dockSwipe.effectiveCommitDistance, swipeStartOffset, Math.min(-88, swipeStartOffset), Math.max(64, swipeStartOffset))
        function liveSwipeOffset() { return swipeResponse.offset; }
        readonly property real targetSwipeOffset: dockMotion.spatial && scene.dockShown && dockSwipe.active ? liveSwipeOffset() : 0
        readonly property real swipeOffset: !dockMotion.spatial ? 0 : dockSwipe.active ? liveSwipeOffset() : restingSwipeOffset
        function returnDockDrag(velocity) {
            if (dockReboundMotion.running) return;
            if (!dockMotion.spatial) restingSwipeOffset = 0;
            else {
                const v = velocity || 0;
                dockReboundMotion.start([dockMotion.boundedGesturePlan(restingSwipeOffset, 0, v, "settle",
                    Math.min(-88, restingSwipeOffset), Math.max(64, restingSwipeOffset))]);
            }
        }
        KineticDriver {
            id: dockReboundMotion
            onSampled: values => dock.restingSwipeOffset = values[0]
        }
        screen: scene.targetScreen
        anchors.bottom: true
        implicitWidth: Math.min(scene.targetScreen.width, dockRow.implicitWidth + 2 * (contentInset + dockShadow.padding))
        // Reserve drag headroom before the press, keeping native scene coordinates
        // stable while the dock follows a finger. Transparent space passes through.
        implicitHeight: baseHeight + Math.max(96, bubbleShown ? bubble.height + 12 : 0)
        color: "transparent"
        mask: Region {
            Region {
                // The bubble scales around its lower centre. The native
                // input region follows the same bounded paint pose.
                x: Math.round(bubble.x + bubble.width * (1 - bubble.scale) / 2)
                y: Math.round(bubble.y + bubble.height * (1 - bubble.scale) + bubble.paintLift)
                width: dock.bubbleShown && dock.bubbleMenu ? Math.round(bubble.width * bubble.scale) : 0
                height: dock.bubbleShown && dock.bubbleMenu ? Math.round(bubble.height * bubble.scale) : 0
                radius: Math.round(bubble.radius * bubble.scale)
            }
            Region {
                id: dockHit
                // Bottom-centred visual transform; keep the native hit and
                // blur region aligned with the scaled surface.
                x: Math.round(dockBody.x + dockBody.width * (1 - dockBody.scale) / 2)
                y: Math.round(dockBody.y + dockBody.height * (1 - dockBody.scale))
                width: scene.dockShown ? Math.round(dockBody.width * dockBody.scale) : 0
                height: scene.dockShown ? Math.round(dockBody.height * dockBody.scale) : 0
                radius: Math.round(dockBody.radius * dockBody.scale)
            }
            Region { item: edgeArea }
        }
        BackgroundEffect.blurRegion: scene.dockBlurAvailable && scene.dockShown ? dockHit : null
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        WlrLayershell.keyboardFocus: scene.dockKeyboardGrant ? WlrKeyboardFocus.Exclusive
                                     : scene.dockKeyboard && scene.dockShown ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None
        WlrLayershell.layer: WlrLayer.Overlay
        MaterialSurface {
            id: dockBody
            theme: scene.theme
            surfaceRole: "dock"
            x: dockShadow.padding + dockTransition.poseX
            y: parent.height - dock.baseHeight + dockShadow.padding + dockTransition.poseY + dock.swipeOffset
                + (scene.startupReveal ? scene.startupReveal.dockY : 0)
            width: parent.width - 2 * dockShadow.padding
            height: dock.baseHeight - 2 * dockShadow.padding
            radius: Math.min(typeof scene.theme.surfaceRoundness === "number" ? scene.theme.surfaceRoundness + 8 : height / 2, width / 2, height / 2)
            antialiasing: radius > 0
            color: scene.dockColor
            glassEdge: scene.dockBlurAvailable
            border.width: scene.theme.highContrast === true ? 2 : 1
            border.color: scene.theme.highContrast === true ? scene.theme.ink : Qt.rgba(1, 1, 1, 0.10)
            glassStrength: dockMotion.resolved.surfaceGlass
            nativeBackdropBlur: scene.dockBlurAvailable
            visible: scene.dockShown || edgeSwipe.active || dockTransition.running
            enabled: scene.dockShown
            opacity: (dockMotion.spatial ? 1 : dockMotion.fade ? Math.max(0, Math.min(1, dock.fadeAmount)) : 1) * (scene.startupReveal ? scene.startupReveal.dock : 1)
            transformOrigin: Item.Bottom
            scale: (dockMotion.spatial ? Math.min(1.04, dockTransition.poseScale) : 1)
                * (scene.startupReveal ? scene.startupReveal.dockScale : 1)
            Rectangle {
                anchors.top: parent.top
                anchors.topMargin: 1
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.leftMargin: dockBody.radius
                anchors.rightMargin: dockBody.radius
                height: 1
                color: Qt.rgba(1, 1, 1, scene.theme.isDark ? 0.16 : 0.64)
                visible: scene.theme.highContrast !== true && scene.theme.reduceTransparency !== true
                Accessible.ignored: true
            }
            // Brief reflected light at the moving edge. Use the existing bounded
            // reveal; no new animation, raster, input region or layout geometry.
            Rectangle {
                objectName: "dockArrivalRim"
                anchors.fill: parent
                anchors.margins: 1
                radius: Math.max(0, dockBody.radius - 1)
                color: "transparent"
                border.width: 1
                border.color: scene.theme.isDark ? scene.theme.ink : scene.theme.paper
                antialiasing: true
                enabled: false
                Accessible.ignored: true
                readonly property real progress: Math.max(0, Math.min(1, dock.reveal))
                readonly property real gloss: typeof scene.theme.glossStrength === "number"
                    ? Math.max(0, Math.min(100, scene.theme.glossStrength)) / 100 : 0.6
                opacity: 0.48 * gloss * 4 * progress * (1 - progress) * dockBody.color.a
                visible: dockMotion.spatial && dockBody.width >= 4 && dockBody.height >= 4
                    && scene.theme.highContrast !== true
                    && (scene.theme.effectiveGraphicsQuality || scene.theme.graphicsQuality) !== "simple"
                    && opacity > 0.005
            }
            HoverHandler {
                id: dockHover
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                onHoveredChanged: if (hovered) {
                    scene.dockTouch = false;
                    if (!scene.dockKeyboardGrant) scene.dockKeyboard = false;
                }
            }
            PointHandler {
                id: dockPress
                onActiveChanged: if (active) {
                    scene.dockKeyboard = false;
                    scene.dockKeyboardGrant = false;
                    scene.dockTouch = point.device.type === PointerDevice.TouchScreen;
                }
            }
            Keys.onEscapePressed: {
                if (dock.bubbleMenu && !dock.bubbleAuto) dock.restoreBubbleFocus();
                else scene.dismissDock();
            }
            Keys.onPressed: event => {
                if ((event.key === Qt.Key_Left || event.key === Qt.Key_Right)
                        && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier
                        && dock.moveDockFocus(event.key === Qt.Key_Right ? 1 : -1))
                    event.accepted = true;
            }
            // Commit on release; pulling back or losing the grab cancels safely.
            SwipeGesture {
                id: dockSwipe
                visualSmoothing: dockMotion.resolved.gestureVelocitySmoothing
                distanceSensitivity: dockMotion.resolved.gestureDistanceSensitivity
                flickSensitivity: dockMotion.resolved.gestureFlickSensitivity
                deviceFactors: dockMotion.resolved.gestureDeviceFactors
                holdDuration: dockMotion.resolved.gestureHoldDuration
                anchors.fill: parent
                z: 1
                enabled: scene.gesturesEnabled && scene.dockShown && !dock.bubbleMenu
                axis: Qt.Vertical
                direction: scene.dockAutomatic ? 0 : -1
                // A downward pull must finish before the finger leaves the display.
                commitDistance: 64
                positiveCommitDistance: 40
                minimumFlickDistance: 28
                onPressedChanged: {
                    if (pressed) {
                        dockReboundMotion.stop();
                        dock.swipeStartOffset = dock.restingSwipeOffset;
                    } else Qt.callLater(() => {
                        if (!dockSwipe.pressed && !dockSwipe.active) dock.returnDockDrag(0);
                    });
                }
                onActiveChanged: if (!active) dock.restingSwipeOffset = dock.liveSwipeOffset()
                onCanceled: dock.returnDockDrag(dockMotion.boundaryVelocity(dock.swipeResponse, visualVelocity))
                onCommitted: direction => {
                    dock.returnDockDrag(dockMotion.boundaryVelocity(dock.swipeResponse, visualVelocity));
                    const action = Motion.dockSwipeAction(dockMotion.resolved, direction);
                    if (action === "dismiss") scene.dismissDock();
                    else if (Motion.workspaceShortcut(action)) {
                        if (!scene.switchWorkspace(action))
                            scene.showNotice("현재 작업 공간 전환을 사용할 수 없습니다.");
                    } else if (action !== "none") scene.openPage(action);
                }
            }
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                y: 2
                readonly property real feedback: dockSwipe.active ? dockSwipe.progress
                    : dockMotion.spatial ? Math.min(1, Math.abs(dock.restingSwipeOffset) / 64) : 0
                width: dockMotion.spatial ? 36 + 28 * feedback : 36
                height: 3
                radius: 1.5
                color: scene.theme.berry
                opacity: dockSwipe.active ? 1 : feedback
                visible: dockSwipe.active || feedback > 0.01
            }
            SurfaceShadow {
                id: dockShadow
                objectName: "dockGestureShadow"
                theme: scene.theme
                dark: scene.theme.isDark
                cornerRadius: dockBody.radius
                strength: (typeof scene.theme.shadowStrength === "number" ? scene.theme.shadowStrength / 100 : 1) * 0.55
                paddingDepth: dockMotion.spatial && dockMotion.resolved.gestureElevation > 0 ? 1.35 : 1
                depth: Motion.gestureShadowDepth(dock.swipeOffset, 64, dockMotion.resolved.gestureElevation, dockMotion.spatial)
                motionBlurStrength: dockMotion.resolved.surfaceMotionBlur
                velocityX: gpuTrailAvailable ? dockTransition.paintVelocity[0] : 0
                velocityY: gpuTrailAvailable ? dockTransition.paintVelocity[1] + (dockSwipe.active
                    ? dockMotion.boundaryVelocity(dock.swipeResponse,dockSwipe.visualVelocity)
                    : dockReboundMotion.running ? dockReboundMotion.velocities[0] || 0 : 0) : 0
            }
            RowLayout {
                id: dockRow
                anchors.fill: parent
                anchors.margins: dock.contentInset
                spacing: 4
                TouchButton {
                    id: dockApps
                    theme: scene.theme
                    onHoveredChanged: hovered ? dock.showBubble(label, dockApps, null, false) : dock.leaveBubble(dockApps)
                    onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockApps, null, false) : dock.leaveBubble(dockApps)
                    Layout.preferredWidth: dock.buttonSize
                    Layout.preferredHeight: dock.buttonSize
                    curve: dock.buttonSize / 2
                    iconSize: 24
                    symbol: "view-grid"
                    label: "앱 보관함"
                    plain: true
                    onClicked: scene.openPage("apps", "dock-apps")
                }
                Rectangle {
                    visible: scene.pinnedEntries.length > 0
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: 28
                    Layout.leftMargin: 8
                    Layout.rightMargin: 8
                    color: scene.theme.tint
                }
                Flickable {
                    id: pinnedScroll
                    visible: scene.pinnedEntries.length > 0
                    Layout.fillWidth: true
                    Layout.minimumWidth: visible ? dock.buttonSize : 0
                    Layout.preferredWidth: pinnedRow.implicitWidth
                    Layout.preferredHeight: dock.buttonSize
                    contentWidth: pinnedRow.implicitWidth
                    contentHeight: height
                    clip: true
                    // A finger resting on an icon keeps the row still, so the icon
                    // can follow it (see PointerPull). The row is all icons, so a
                    // drag that starts at once still scrolls it.
                    readonly property int interactionLocks: pinnedHold.count
                    readonly property bool holdLocked: pinnedHold.locked
                    function acquireScrollLock(immediate) { return pinnedHold.acquire(immediate); }
                    function releaseScrollLock(token) { pinnedHold.release(token); }
                    ScrollContactLock {
                        id: pinnedHold
                        presentationActive: pinnedScroll.visible && pinnedScroll.enabled && !!pinnedScroll.Window.window
                            && pinnedScroll.Window.visibility !== Window.Hidden && pinnedScroll.Window.visibility !== Window.Minimized
                        dragging: pinnedScroll.dragging
                        onLockStarted: pinnedScroll.cancelFlick()
                    }
                    interactive: contentWidth > width && !holdLocked
                    flickableDirection: Flickable.HorizontalFlick
                    boundsBehavior: Flickable.StopAtBounds
                    onMovementStarted: dock.hideBubble()
                    QQC.ScrollIndicator.horizontal: QQC.ScrollIndicator {}
                    Item {
                        id: pinnedRow
                        height: pinnedScroll.height
                        width: implicitWidth
                        readonly property int spacing: 4
                        implicitWidth: pinnedRows.count > 0
                            ? pinnedRows.count * dock.buttonSize + (pinnedRows.count - 1) * spacing : 0
                        onWidthChanged: if (!dock.canReorderIcons) dock.settleIconOrder()
                        Connections {
                            target: dock
                            function onButtonSizeChanged() { dock.settleIconOrder(); }
                        }
                        Repeater {
                            id: pinnedRepeater
                            model: pinnedRows
                            QQC.Button {
                                id: pinned
                                required property string appKey
                                required property string running
                                required property bool isPinned
                                required property int entryVersion
                                required property int index
                                readonly property var row: dock.rowFor(appKey, running, isPinned, entryVersion)
                                // Open windows: none, one (a capsule) or several (two beads).
                                readonly property int windowCount: row.running === "" ? 0
                                    : Math.max(1, Number(scene.runningCounts[row.running]) || 1)
                                // The app in front wears a tinted plate and a longer bar.
                                readonly property bool frontApp: row.running !== "" && scene.rowIsApp(row, scene.activeAppId)
                                // Another app's window is asking to be looked at.
                                readonly property bool wantsAttention: !frontApp && row.running !== ""
                                    && scene.attentionIds.some(id => scene.rowIsApp(row, id))
                                readonly property bool launchPending: !!scene.pendingLaunchAnchor
                                    && scene.pendingLaunchAnchor.desktopId === row.entry.id
                                // Feedback belongs to the launch request, not its optional motion anchor.
                                readonly property bool requestPending: !!scene.pendingLaunch
                                    && scene.pendingLaunch.desktopId === String(row.entry.id)
                                readonly property var markerPose: DockCandy.marker(windowCount, frontApp, requestPending)
                                readonly property real indicatorWidth: markerPose.width
                                readonly property bool entering: iconArrival.running
                                MotionTransition {
                                    id: iconArrival
                                    objectName: "dockIconEntry-" + pinned.appKey
                                    visible: false
                                    style: dockMotion
                                    presentationActive: scene.dockShown
                                    animateOnCompleted: dock.pinnedReady && scene.dockShown
                                    entryX: 0
                                    entryY: dockMotion.spatial ? Math.min(6, dockMotion.travel) : 0
                                    entryScale: dockMotion.spatial ? 0.94 : 1
                                }
                                x: index * (dock.buttonSize + pinnedRow.spacing)
                                width: dock.buttonSize
                                height: dock.buttonSize
                                property real orderOffset: 0
                                readonly property bool reordering: orderDriver.running
                                // The real button moves, so focus, hit testing and
                                // window launch anchors follow the same paint.
                                transform: Translate { x: pinned.orderOffset }
                                z: activeFocus || down ? 2 : reordering ? 1 : 0
                                function orderVelocity() { return orderDriver.currentVelocities()[0] || 0; }
                                function freezeOrder() { if (orderDriver) orderDriver.stop(); }
                                function resumeOrder() {
                                    if (orderDriver && !orderDriver.running && Math.abs(orderOffset) >= 0.01)
                                        retargetOrder({paintX: x + orderOffset, targetX: NaN, velocity: 0});
                                }
                                function settleOrder() {
                                    freezeOrder();
                                    orderOffset = 0;
                                }
                                function retargetOrder(old) {
                                    const lower = -x;
                                    const upper = Math.max(0, pinnedRow.width - width) - x;
                                    if (Math.abs(old.targetX - x) < 0.01
                                            && old.paintX >= 0 && old.paintX + width <= pinnedRow.width + 0.01) return;
                                    const delta = Math.max(lower, Math.min(upper, old.paintX - x));
                                    if (!dock.canReorderIcons || Math.abs(delta) < 0.01) { settleOrder(); return; }
                                    const velocity = Math.abs(delta - (old.paintX - x)) < 0.01
                                        ? Motion.boundedPoseVelocity(delta, old.velocity, lower, upper) : 0;
                                    const time = dockMotion.duration("settle");
                                    if (time <= 0) { settleOrder(); return; }
                                    const recipe = Object.assign({}, dockMotion.resolved, {gestureMomentum: 1});
                                    orderDriver.start([Motion.limitKineticPlan(
                                        Motion.kineticPlan(Motion.axisRecipe(recipe, "x"), delta, 0, velocity, time, "settle"),
                                        lower, upper, 1)]);
                                }
                                KineticDriver {
                                    id: orderDriver
                                    onSampled: values => pinned.orderOffset = values[0]
                                }
                                padding: 0
                                focusPolicy: Qt.StrongFocus
                                hoverEnabled: true
                                Accessible.name: row.entry.name + (windowCount >= 2 ? ", 창 " + windowCount + "개 열림"
                                                                   : row.running ? ", 실행 중" : requestPending ? ", 실행 요청 중" : "")
                                                 + (frontApp ? ", 사용 중" : wantsAttention ? ", 확인 필요" : "")
                                function activateFromKey(event) {
                                    event.accepted = true;
                                    if (event.isAutoRepeat) return;
                                    dock.hideBubble();
                                    scene.launchPinned(row, pinned);
                                }
                                Keys.onReturnPressed: event => activateFromKey(event)
                                Keys.onEnterPressed: event => activateFromKey(event)
                                Keys.onMenuPressed: dock.showBubble(row.entry.name, pinned, row, "key")
                                // Shift+F10 is the menu key on keyboards without one.
                                Keys.onPressed: event => {
                                    if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
                                        dock.showBubble(row.entry.name, pinned, row, "key");
                                        event.accepted = true;
                                    }
                                }
                                onClicked: {
                                    if (dock.bubbleMenu && !dock.bubbleAuto) dock.hideBubble();
                                    else { dock.hideBubble(); scene.launchPinned(row, pinned); }
                                }
                                onPressAndHold: dock.showBubble(row.entry.name, pinned, row, true)
                                // A mouse's right button opens the same menu as a long
                                // press; its middle button always starts a new window.
                                TapHandler {
                                    acceptedButtons: Qt.RightButton | Qt.MiddleButton
                                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                                    onTapped: (point, button) => {
                                        if (button === Qt.MiddleButton) {
                                            dock.hideBubble();
                                            scene.launchNewWindow(pinned.row.entry);
                                        } else dock.showBubble(pinned.row.entry.name, pinned, pinned.row, true);
                                    }
                                }
                                onHoveredChanged: hovered ? dock.showBubble(row.entry.name, pinned, row, false) : dock.leaveBubble(pinned)
                                onVisualFocusChanged: {
                                    if (visualFocus) {
                                        pinnedScroll.contentX = Math.max(0, Math.min(pinnedScroll.contentWidth - pinnedScroll.width,
                                            Math.max(x + orderOffset + width - pinnedScroll.width, Math.min(pinnedScroll.contentX, x + orderOffset))));
                                        dock.showBubble(row.entry.name, pinned, row, false);
                                    } else dock.leaveBubble(pinned);
                                }
                                background: PressSurface {
                                    id: pinnedFace
                                    theme: scene.theme
                                    pressed: pinned.down
                                    hovered: pinned.hovered
                                    selected: pinned.frontApp
                                    keyboardFocus: pinned.visualFocus
                                    baseColor: "transparent"
                                    curve: 18
                                }
                                contentItem: Item {
                                    // Entry affects only paint; the 48/56px
                                    // button and its launch anchor stay fixed.
                                    scale: dockMotion.spatial ? Math.min(1, Math.max(0.9, iconArrival.poseScale)) : 1
                                    opacity: dockMotion.fade ? iconArrival.fadeAmount : 1
                                    transform: Translate {
                                        x: pinnedFace.contentOffsetX
                                        y: pinnedFace.contentOffset + (dockMotion.spatial
                                            ? Math.max(0, Math.min(3, iconArrival.poseY)) : 0)
                                    }
                                    Image {
                                        id: pinnedImage
                                        objectName: "pinnedImage-" + pinned.row.entry.id
                                        property bool snappingMotion: false
                                        property real pressScale: pinned.down ? dockMotion.pressedScale : 1
                                        anchors.centerIn: parent
                                        width: 44
                                        height: 44
                                        sourceSize: Qt.size(64, 64)
                                        fillMode: Image.PreserveAspectFit
                                        source: Artwork.AppIcons.source(pinned.row.entry, "", "application-x-executable")
                                        // The existing surface hover channel gently lifts the original app icon.
                                        // No extra timer, pointer handler, or moving hit area.
                                        readonly property var hoverPose: DockCandy.hoverPose(
                                            dockMotion.spatial && scene.dockShown && !pinned.down && !pinnedFace.pullActive
                                                && pinnedFace.responseMode !== "lift" ? pinnedFace.responseHover : 0,
                                            pinned.width, pinned.height, width)
                                        scale: pressScale * hoverPose.scale
                                        transform: Translate { y: -pinnedImage.hoverPose.lift }
                                        Behavior on pressScale {
                                            id: pinnedPressBehavior
                                            enabled: dockMotion.spatial && !pinnedImage.snappingMotion
                                            NumberAnimation {
                                                id: pinnedPressMotion
                                                duration: dockMotion.duration(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                                easing.type: dockMotion.easing(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                                easing.bezierCurve: dockMotion.bezierCurve(pinnedPressBehavior.targetValue < 1 ? "press" : "release")
                                                easing.overshoot: dockMotion.overshoot
                                            }
                                        }
                                        Connections {
                                            target: dockMotion
                                            function onSignatureChanged() {
                                                pinnedImage.snappingMotion = true;
                                                pinnedImage.pressScale = Qt.binding(() => pinned.down ? dockMotion.pressedScale : 1);
                                                pinnedImage.snappingMotion = false;
                                            }
                                        }
                                    }
                                    Rectangle {
                                        id: runningIndicator
                                        property bool snappingMotion: false
                                        objectName: "runningIndicator-" + pinned.row.entry.id
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        anchors.horizontalCenterOffset: splitPose.primary
                                        anchors.alignWhenCentered: false
                                        // Separate the bead spatially; paint geometry never changes the hit target.
                                        property real splitProgress: pinned.markerPose.multi ? 1 : 0
                                        readonly property var splitPose: DockCandy.splitPose(width, splitProgress)
                                        Behavior on splitProgress {
                                            enabled: dockMotion.spatial && scene.dockShown && !runningIndicator.snappingMotion
                                            NumberAnimation {
                                                duration: dockMotion.duration("settle")
                                                easing.type: Easing.OutCubic
                                            }
                                        }
                                        anchors.bottom: parent.bottom
                                        anchors.bottomMargin: 1
                                        opacity: pinned.markerPose.opacity
                                        width: pinned.indicatorWidth
                                        Behavior on width {
                                            enabled: dockMotion.spatial && !runningIndicator.snappingMotion
                                            NumberAnimation { duration: dockMotion.duration("settle"); easing.type: dockMotion.easing("settle"); easing.bezierCurve: dockMotion.bezierCurve("settle"); easing.overshoot: dockMotion.overshoot }
                                        }
                                        Behavior on opacity {
                                            enabled: dockMotion.fade && !runningIndicator.snappingMotion
                                            NumberAnimation { duration: dockMotion.duration("fade") }
                                        }
                                        height: 4
                                        radius: 2
                                        color: pinned.markerPose.outline ? "transparent" : scene.theme.berry
                                        border.width: pinned.markerPose.outline ? 1 : 0
                                        border.color: scene.theme.berry
                                        antialiasing: true
                                        Connections {
                                            target: dockMotion
                                            function onSignatureChanged() {
                                                runningIndicator.snappingMotion = true;
                                                runningIndicator.width = Qt.binding(() => pinned.indicatorWidth);
                                                runningIndicator.splitProgress = Qt.binding(() => pinned.markerPose.multi ? 1 : 0);
                                                runningIndicator.opacity = Qt.binding(() => pinned.markerPose.opacity);
                                                runningIndicator.snappingMotion = false;
                                            }
                                        }
                                        Connections {
                                            target: scene
                                            function onDockShownChanged() {
                                                if (!scene.dockShown) {
                                                    runningIndicator.snappingMotion = true;
                                                    runningIndicator.splitProgress = Qt.binding(() => pinned.markerPose.multi ? 1 : 0);
                                                    runningIndicator.snappingMotion = false;
                                                }
                                            }
                                        }
                                    }
                                    Rectangle {
                                        objectName: "attentionDot-" + pinned.row.entry.id
                                        anchors.right: pinnedImage.right
                                        anchors.top: pinnedImage.top
                                        anchors.margins: -2
                                        width: 14
                                        height: 14
                                        radius: 7
                                        color: scene.theme.berry
                                        border.width: 2
                                        border.color: scene.theme.paper
                                        visible: pinned.wantsAttention
                                    }
                                    Rectangle {
                                        id: secondWindowDot
                                        objectName: "secondWindowDot-" + pinned.row.entry.id
                                        property bool snappingMotion: false
                                        anchors.horizontalCenter: parent.horizontalCenter
                                        anchors.horizontalCenterOffset: dockMotion.spatial
                                            ? runningIndicator.splitPose.secondary : DockCandy.secondaryOffset(runningIndicator.width)
                                        anchors.alignWhenCentered: false
                                        anchors.bottom: parent.bottom
                                        anchors.bottomMargin: 1
                                        width: dockMotion.spatial ? runningIndicator.splitPose.dotWidth : 6
                                        height: 4
                                        radius: Math.min(width, height) / 2
                                        color: scene.theme.berry
                                        visible: opacity > 0 && width > 0
                                        function targetOpacity() {
                                            if (!dockMotion.spatial) return pinned.markerPose.multi ? 1 : 0;
                                            const p = runningIndicator.splitPose.progress;
                                            return p > 0 ? runningIndicator.opacity * (dockMotion.fade ? p : 1) : 0;
                                        }
                                        opacity: targetOpacity()
                                        Behavior on opacity {
                                            enabled: !dockMotion.spatial && dockMotion.fade && !secondWindowDot.snappingMotion
                                            NumberAnimation { duration: dockMotion.duration("fade") }
                                        }
                                        Connections {
                                            target: dockMotion
                                            function onSignatureChanged() {
                                                secondWindowDot.snappingMotion = true;
                                                secondWindowDot.opacity = Qt.binding(() => secondWindowDot.targetOpacity());
                                                secondWindowDot.snappingMotion = false;
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                // More running apps than icons: the rest are one tap away in 열린 창.
                TouchButton {
                    id: dockOverflow
                    objectName: "dockOverflow"
                    theme: scene.theme
                    visible: dock.overflowCount > 0
                    onHoveredChanged: hovered ? dock.showBubble(label, dockOverflow, null, false) : dock.leaveBubble(dockOverflow)
                    onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockOverflow, null, false) : dock.leaveBubble(dockOverflow)
                    Layout.preferredWidth: dock.buttonSize
                    Layout.preferredHeight: dock.buttonSize
                    curve: dock.buttonSize / 2
                    plain: true
                    text: "+" + dock.overflowCount
                    label: "열린 앱 " + dock.overflowCount + "개 더 보기"
                    Accessible.description: "앱 바에 다 들어가지 않은 앱을 열린 창에서 봅니다."
                    onClicked: scene.openPage("windows", "dock-windows")
                }
                Rectangle {
                    Layout.preferredWidth: 1
                    Layout.preferredHeight: 28
                    Layout.leftMargin: 8
                    Layout.rightMargin: 8
                    color: scene.theme.tint
                }
                TouchButton {
                    id: dockHome
                    theme: scene.theme
                    onHoveredChanged: hovered ? dock.showBubble(label, dockHome, null, false) : dock.leaveBubble(dockHome)
                    onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockHome, null, false) : dock.leaveBubble(dockHome)
                    Layout.preferredWidth: dock.buttonSize
                    Layout.preferredHeight: dock.buttonSize
                    curve: dock.buttonSize / 2
                    iconSize: 24
                    label: scene.homeAction === "Overview" ? "한눈에 보기" : "바탕 화면 보기"
                    symbol: "user-home"
                    visible: !!scene.homeAction
                    plain: true
                    onClicked: scene.showHome()
                }
                TouchButton {
                    id: dockWindows
                    theme: scene.theme
                    onHoveredChanged: hovered ? dock.showBubble(label, dockWindows, null, false) : dock.leaveBubble(dockWindows)
                    onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockWindows, null, false) : dock.leaveBubble(dockWindows)
                    Layout.preferredWidth: dock.buttonSize
                    Layout.preferredHeight: dock.buttonSize
                    curve: dock.buttonSize / 2
                    iconSize: 24
                    symbol: "preferences-system-windows"
                    label: "열린 창"
                    plain: true
                    onClicked: scene.openPage("windows", "dock-windows")
                }
                TouchButton {
                    id: dockControls
                    objectName: "dockReachControls"
                    theme: scene.theme
                    // On extremely narrow outputs preserve existing dock targets.
                    // The top status chip remains a direct button alternative.
                    visible: scene.reachHand !== "off" && scene.targetScreen.width >= 480
                    Layout.preferredWidth: dock.buttonSize
                    Layout.preferredHeight: dock.buttonSize
                    curve: dock.buttonSize / 2
                    iconSize: 24
                    symbol: "preferences-system"
                    label: "제어 센터"
                    plain: true
                    onHoveredChanged: hovered ? dock.showBubble(label, dockControls, null, false) : dock.leaveBubble(dockControls)
                    onVisualFocusChanged: visualFocus ? dock.showBubble(label, dockControls, null, false) : dock.leaveBubble(dockControls)
                    onClicked: scene.openPage("controls")
                }
            }
        }
        MaterialSurface {
            id: bubble
            theme: scene.theme
            surfaceRole: "dock"
            decorative: false
            readonly property bool pinnedApp: !!dock.bubbleRow && dock.bubbleRow.pinned === true
            // Where the app sits among the saved pins, for moving it a place.
            readonly property int pinIndex: !pinnedApp || !dock.bubbleRow.entry ? -1
                : DockEntries.pinIndex(scene.dockPinOrder,dock.bubbleRow.entry,Artwork.AppIcons.entries,Artwork.AppIcons.exactEntries)
            readonly property real anchorX: dock.bubbleItem ? dock.bubbleItem.mapToItem(dockBody.parent, dock.bubbleItem.width / 2, 0).x : parent.width / 2
            readonly property color text: scene.theme.isDark ? scene.theme.ink : scene.theme.paper
            visible: dock.bubbleShown
            x: Math.max(4, Math.min(parent.width - width - 4, anchorX - width / 2))
            y: dockBody.y - height - 10
            width: Math.min(parent.width - 8, Math.max(bubbleTitle.implicitWidth, bubbleActions.visible ? bubbleActions.width : 0, previewStrip.implicitWidth) + 24)
            height: bubbleColumn.implicitHeight + (dock.bubbleMenu ? 20 : 14)
            radius: dock.bubbleMenu ? 18 : height / 2
            color: scene.theme.isDark ? scene.theme.card : scene.theme.ink
            // The label or menu pops up out of its icon: it grows from its
            // lower edge and rises into place, on the dock's own motion recipe.
            readonly property real pop: dockMotion.spatial ? Math.max(0, Math.min(1, bubblePose.reveal)) : 1
            readonly property real paintLift: dockMotion.spatial ? Math.max(0, Math.min(10, bubblePose.poseY)) : 0
            scale: dockMotion.spatial ? Math.max(0.9, Math.min(1, bubblePose.poseScale)) : 1
            opacity: dockMotion.fade ? bubblePose.fadeAmount : 1
            transformOrigin: Item.Bottom
            transform: Translate { y: bubble.paintLift }
            HoverHandler {
                id: bubbleHover
                acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                enabled: dock.bubbleMenu
                onHoveredChanged: {
                    if (hovered) {
                        previewLeave.stop();
                        bubbleRest.stop();
                    } else if (dock.bubbleAuto) previewLeave.restart();
                    else if (dock.bubbleMenu) bubbleRest.restart();
                }
            }
            Column {
                id: bubbleColumn
                anchors.centerIn: parent
                width: parent.width - 24
                spacing: 8
                Text {
                    id: bubbleTitle
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    text: dock.bubbleText
                    textFormat: Text.PlainText
                    color: bubble.text
                    font.family: scene.theme.fontFamily
                    font.variableAxes: scene.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: 14
                }
                Flickable {
                    id: previewStrip
                    objectName: "dockWindowCards"
                    visible: dock.bubbleMenu && dock.previewRows.length > 0
                    width: parent.width
                    implicitWidth: visible ? Math.min(360, dock.previewRows.length * 168 + Math.max(0, dock.previewRows.length - 1) * 6) : 0
                    height: visible ? (scene.sessionExtras && scene.sessionExtras.liveThumbnails ? 186 : 108) : 0
                    contentWidth: previewCards.implicitWidth
                    contentHeight: height
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    flickableDirection: Flickable.HorizontalFlick
                    // As in the icon row: a resting finger holds the cards still.
                    readonly property int interactionLocks: previewHold.count
                    readonly property bool holdLocked: previewHold.locked
                    function acquireScrollLock(immediate) { return previewHold.acquire(immediate); }
                    function releaseScrollLock(token) { previewHold.release(token); }
                    ScrollContactLock {
                        id: previewHold
                        presentationActive: previewStrip.visible && previewStrip.enabled && !!previewStrip.Window.window
                            && previewStrip.Window.visibility !== Window.Hidden && previewStrip.Window.visibility !== Window.Minimized
                        dragging: previewStrip.dragging
                        onLockStarted: previewStrip.cancelFlick()
                    }
                    interactive: !holdLocked
                    Row {
                        id: previewCards
                        spacing: 6
                        Repeater {
                            model: windowCardRows
                            SquircleSurface {
                                id: windowCard
                                required property string windowKey
                                required property string windowTitle
                                required property bool minimized
                                required property bool captureAllowed
                                width: Math.min(168, previewStrip.width)
                                height: previewStrip.height
                                radius: 14
                                color: scene.theme.card
                                objectName: "dockWindowCard-" + windowKey
                                readonly property bool entering: previewArrival.running
                                // The preview's descriptive header moves, but
                                // the open/close buttons keep their full hit slots.
                                opacity: dockMotion.fade ? previewArrival.fadeAmount : 1
                                MotionTransition {
                                    id: previewArrival
                                    objectName: "dockWindowEntry-" + windowCard.windowKey
                                    visible: false
                                    style: dockMotion
                                    presentationActive: dock.bubbleShown && dock.bubbleMenu
                                    animateOnCompleted: presentationActive
                                    entryX: 0
                                    entryY: dockMotion.spatial ? Math.min(8, dockMotion.travel) : 0
                                    entryScale: dockMotion.spatial ? 0.94 : 1
                                }
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    spacing: 4
                                    Loader {
                                        id: livePreview
                                        Layout.fillWidth: true
                                        Layout.preferredHeight: visible ? 74 : 0
                                        visible: !!scene.sessionExtras && scene.sessionExtras.liveThumbnails
                                        asynchronous: true
                                        objectName: "dockLivePreview-" + windowCard.windowKey
                                        active: DockCandy.previewAllowed(dock.bubbleShown && dock.bubbleMenu && previewStrip.visible,
                                            visible, windowCard.captureAllowed, windowCard.minimized, windowCard.windowKey,
                                            windowCard.x, windowCard.width, previewStrip.contentX, previewStrip.width)
                                        source: active ? Qt.resolvedUrl("DockLiveThumbnail.qml") : ""
                                        // A retained delegate can receive a new model key. Keep the
                                        // capture target bound, rather than retaining onLoaded's snapshot.
                                        onLoaded: if (item) item.windowId = Qt.binding(() => windowCard.windowKey)
                                    }
                                    RowLayout {
                                        id: previewHeader
                                        objectName: "dockWindowHeader-" + windowCard.windowKey
                                        Layout.fillWidth: true
                                        scale: dockMotion.spatial ? Math.max(0.94, Math.min(1, previewArrival.poseScale)) : 1
                                        transform: Translate {
                                            y: dockMotion.spatial ? Math.max(0, Math.min(previewHeader.height * (1 - previewHeader.scale) / 2,
                                                previewArrival.poseY)) : 0
                                        }
                                        Image {
                                            Layout.preferredWidth: 24
                                            Layout.preferredHeight: 24
                                            sourceSize: Qt.size(48, 48)
                                            fillMode: Image.PreserveAspectFit
                                            source: dock.bubbleRow ? Artwork.AppIcons.source(dock.bubbleRow.entry, "", "application-x-executable") : ""
                                        }
                                        Text {
                                            Layout.fillWidth: true
                                            Layout.fillHeight: true
                                            text: windowCard.windowTitle + (windowCard.minimized ? " · 최소화" : "")
                                            color: scene.theme.ink
                                            textFormat: Text.PlainText
                                            font.family: scene.theme.fontFamily
                                            font.pixelSize: 13
                                            elide: Text.ElideRight
                                            wrapMode: Text.Wrap
                                            maximumLineCount: 2
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 2
                                        TouchButton {
                                            objectName: "dockWindowOpen-" + windowCard.windowKey
                                            theme: scene.theme
                                            Layout.fillWidth: true
                                            Layout.preferredWidth: 1
                                            text: "열기"
                                            label: windowCard.windowTitle + " 열기"
                                            Keys.onEscapePressed: dock.restoreBubbleFocus()
                                            onClicked: dock.windowAction(windowCard.windowKey, false)
                                        }
                                        TouchButton {
                                            objectName: "dockWindowClose-" + windowCard.windowKey
                                            theme: scene.theme
                                            Layout.preferredWidth: 48
                                            symbol: "window-close"
                                            label: windowCard.windowTitle + " 닫기"
                                            Keys.onEscapePressed: dock.restoreBubbleFocus()
                                            onClicked: dock.windowAction(windowCard.windowKey, true)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                // A short menu is one row; a longer one wraps instead of leaving the screen.
                Flow {
                    id: bubbleActions
                    visible: dock.bubbleMenu
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 6
                    property real naturalWidth: 0
                    function measure() {
                        let total = 0;
                        for (let i = 0; i < bubbleChoices.count; ++i) {
                            const item = bubbleChoices.itemAt(i);
                            if (item) total += item.implicitWidth;
                        }
                        naturalWidth = total + Math.max(0, bubbleChoices.count - 1) * spacing;
                    }
                    width: Math.min(naturalWidth, Math.max(48, bubble.parent.width - 32))
                    Repeater {
                        id: bubbleChoices
                        model: !dock.bubbleMenu ? [] : [["new", "새 창"]].concat(
                            !!dock.bubbleRow && dock.bubbleRow.running && scene.canCloseApps ? [["close", dock.previewRows.length ? "모두 닫기" : "창 닫기"]] : [],
                            [["pin", bubble.pinnedApp ? "앱 바에서 빼기" : "앱 바에 고정"]],
                            bubble.pinIndex > 0 ? [["forward", "앞으로 옮기기"]] : [],
                            bubble.pinIndex >= 0 && bubble.pinIndex < scene.dockPinOrder.length - 1 ? [["backward", "뒤로 옮기기"]] : [])
                        onItemAdded: bubbleActions.measure()
                        onItemRemoved: bubbleActions.measure()
                        QQC.Button {
                            id: choice
                            required property var modelData
                            implicitHeight: 48
                            leftPadding: 14
                            rightPadding: 14
                            required property int index
                            // Reachable with Tab and the arrow keys once the menu key has opened the menu.
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData[1]
                            Keys.onEscapePressed: dock.restoreBubbleFocus()
                            function activateFromKey(event) {
                                event.accepted = true;
                                if (!event.isAutoRepeat) click();
                            }
                            Keys.onReturnPressed: event => activateFromKey(event)
                            Keys.onEnterPressed: event => activateFromKey(event)
                            Keys.onLeftPressed: nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
                            Keys.onRightPressed: nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
                            onImplicitWidthChanged: bubbleActions.measure()
                            onActiveFocusChanged: if (activeFocus) dock.bubbleFocusKind = modelData[0]
                            // The keyboard lands on the first choice, or on the one it
                            // had before the menu was rebuilt (a move keeps "옮기기").
                            Component.onCompleted: {
                                if (!dock.bubbleByKey) return;
                                const kinds = (bubbleChoices.model || []).map(choice => choice[0]);
                                const wanted = dock.bubbleFocusKind;
                                const target = kinds.includes(wanted) ? wanted
                                    : wanted === "forward" && kinds.includes("backward") ? "backward"
                                    : wanted === "backward" && kinds.includes("forward") ? "forward" : kinds[0];
                                if (modelData[0] === target) forceActiveFocus(Qt.TabFocusReason);
                            }
                            onClicked: {
                                // Hiding the menu destroys this button, and its context
                                // with it: take what the action needs first.
                                const row = dock.bubbleRow;
                                const kind = modelData[0];
                                const source = dock.bubbleItem;
                                const byKey = dock.bubbleByKey;
                                const panel = dock;
                                const shell = scene;
                                panel.hideBubble();
                                if (!row) return;
                                if (kind === "new") shell.launchNewWindow(row.entry);
                                else if (kind === "close") shell.closeAppWindows(row,source);
                                else if (kind === "forward" || kind === "backward") {
                                    // The menu comes back on the moved icon for another step.
                                    if (shell.movePinned(row.entry, kind === "forward" ? -1 : 1))
                                        Qt.callLater(panel.reopenMenu, source, kind, byKey);
                                } else shell.togglePinned(row.entry);
                            }
                            // The choice's input area stays put; its face follows the finger.
                            PointerPull { id: choicePull; objectName: "dockMenuChoicePull"; control: choice; theme: scene.theme; pressed: choice.down }
                            background: Rectangle {
                                radius: height / 2
                                color: Qt.rgba(bubble.text.r, bubble.text.g, bubble.text.b, choice.down || choice.visualFocus ? 0.34 : 0.16)
                                transform: Translate { x: choicePull.offset.x; y: choicePull.offset.y }
                            }
                            contentItem: Text {
                                transform: Translate { x: choicePull.offset.x; y: choicePull.offset.y }
                                text: choice.modelData[1]
                                verticalAlignment: Text.AlignVCenter
                                color: bubble.text
                                font.family: scene.theme.fontFamily
                                font.variableAxes: scene.theme.fontAxes(Font.Normal)
                                font.pixelSize: 14
                            }
                        }
                    }
                }
            }
        }
        Item {
            id: edgeArea
            // Only the centre grip captures input. The sides still reach the app.
            width: scene.dockAutomatic && scene.page === "" && !scene.dockShown ? Math.min(144, parent.width) : 0
            // With touch gestures on, the dock only answers an upward swipe, so
            // the grip stays a thin strip: a tap on an app's bottom controls
            // reaches the app instead of popping the dock up.
            height: width > 0 ? (scene.gesturesEnabled ? 20 : 48) : 0
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            Rectangle {
                objectName: "dockEdgePill"
                // A hidden app bar still says that a window is waiting.
                readonly property bool attention: scene.attentionIds.length > 0
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                anchors.bottomMargin: scene.gesturesEnabled ? 5 : Math.round((parent.height - height) / 2)
                width: Math.min(attention ? 64 : 40, parent.width)
                height: 5
                radius: height / 2
                visible: !scene.dockShown && edgeArea.width > 0
                color: attention ? scene.theme.berry : scene.theme.secondary
                opacity: attention ? 1 : 0.75
            }
            // A mouse reveals the dock only from the last few pixels of the
            // screen, and only after resting there: passing over the bottom of a
            // video, a chat box or a terminal does not pop it up. With touch
            // gestures off, a tap on the 48px grip reveals it at once; with
            // them on, touch must swipe it up.
            Item {
                id: edgeHoverStrip
                objectName: "edgeHoverStrip"
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: Math.min(8, parent.height)
                HoverHandler {
                    id: edgeHover
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    onHoveredChanged: {
                        if (hovered && !edgeSwipe.pressed && !edgePress.pressed) edgeDwell.restart();
                        else edgeDwell.stop();
                    }
                }
            }
            Timer {
                id: edgeDwell
                objectName: "edgeDwell"
                interval: scene.fullscreenWindow ? 360 : 180
                // Touch can synthesize hover before its press has been delivered.
                onTriggered: if (edgeHover.hovered && !edgeSwipe.pressed && !edgePress.pressed)
                    scene.revealDock(false, false)
            }
            TapHandler {
                id: edgePress
                objectName: "dockEdgePress"
                // A touch tap never reveals the dock while gestures are on.
                acceptedDevices: scene.gesturesEnabled ? (PointerDevice.Mouse | PointerDevice.TouchPad) : PointerDevice.AllDevices
                gesturePolicy: TapHandler.DragThreshold
                onPressedChanged: if (pressed) edgeDwell.stop()
                onTapped: (point) => {
                    const touch = point.device.type === PointerDevice.TouchScreen;
                    if (touch && scene.gesturesEnabled) return;
                    scene.revealDock(false, touch);
                }
            }
            SwipeGesture {
                id: edgeSwipe
                visualSmoothing: dockMotion.resolved.gestureVelocitySmoothing
                distanceSensitivity: dockMotion.resolved.gestureDistanceSensitivity
                flickSensitivity: dockMotion.resolved.gestureFlickSensitivity
                deviceFactors: dockMotion.resolved.gestureDeviceFactors
                holdDuration: dockMotion.resolved.gestureHoldDuration
                anchors.fill: parent
                z: 1
                enabled: scene.gesturesEnabled
                axis: Qt.Vertical
                direction: -1
                dragThreshold: 8
                commitDistance: 32
                minimumFlickDistance: 16
                onPressedChanged: if (pressed) edgeDwell.stop()
                onCommitted: scene.revealDock(false, true)
            }
        }
    }
    PanelWindow {
        id: overlay
        screen: scene.targetScreen
        anchors { left: true; right: true; top: true; bottom: true }
        visible: scene.page !== "" || (scene.theme.motionEnabled && content.reveal > 0)
                 || (panelMotion.fade && content.fadeAmount > panelMotion.exitOpacity)
                 || surfaceAnimating || scene.pullDriven
        // Mirrors the loaded sheet's own transition. Read through a handler, not a
        // binding: unloading the sheet when the window hides must not re-enter
        // this visibility binding.
        property bool surfaceAnimating: false
        onVisibleChanged: if (!visible) {
            if (scene.notificationPhase === "closing") Qt.callLater(scene.beginNotificationAction);
            if (scene.dockPending) Qt.callLater(scene.finishDockReveal);
        }
        color: "transparent"
        // Keep the dismissible backdrop while passing the sheet's soft shadow
        // and rounded cutouts through to the window underneath.
        mask: Region {
            width: scene.page !== "" ? overlay.width : 0
            height: scene.page !== "" ? overlay.height : 0
            radius: scene.theme.roundedEdges ? scene.theme.edgeRadius : 0
            readonly property var sheet: scene.page !== "" && content.item && !content.item.full ? content.item : null
            readonly property int pad: sheet ? sheet.shadowPadding : 0
            id: overlayMask
            Region {
                intersection: Intersection.Subtract
                x: overlayMask.sheet ? Math.floor(overlayMask.sheet.panelBounds.x) - overlayMask.pad : 0
                y: overlayMask.sheet ? Math.floor(overlayMask.sheet.panelBounds.y) - overlayMask.pad : 0
                width: overlayMask.sheet ? Math.ceil(overlayMask.sheet.panelBounds.width) + 2 * overlayMask.pad : 0
                height: overlayMask.sheet ? Math.ceil(overlayMask.sheet.panelBounds.height) + 2 * overlayMask.pad : 0
                radius: overlayMask.sheet ? overlayMask.sheet.panelRadius + overlayMask.pad : 0
            }
            Region {
                id: sheetHit
                x: overlayMask.sheet ? Math.round(overlayMask.sheet.panelBounds.x) : 0
                y: overlayMask.sheet ? Math.round(overlayMask.sheet.panelBounds.y) : 0
                width: overlayMask.sheet ? overlayMask.sheet.panelBounds.width : 0
                height: overlayMask.sheet ? overlayMask.sheet.panelBounds.height : 0
                radius: overlayMask.sheet ? overlayMask.sheet.panelRadius : 0
            }
        }
        BackgroundEffect.blurRegion: scene.panelBlurAvailable && overlayMask.sheet ? sheetHit : null
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: scene.page !== "" ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None
        Loader {
            id: content
            anchors.fill: parent
            active: overlay.visible
            focus: true
            property bool snappingMotion: false
            property real reveal: scene.page === "" ? 0 : 1
            property real fadeAmount: scene.page === "" ? panelMotion.exitOpacity : 1
            Behavior on reveal {
                id: panelRevealBehavior
                enabled: !content.snappingMotion
                NumberAnimation {
                    id: panelRevealMotion
                    duration: panelMotion.duration(panelRevealBehavior.targetValue > 0 ? "enter" : "exit")
                    easing.type: panelMotion.easing(panelRevealBehavior.targetValue > 0 ? "enter" : "exit")
                    easing.bezierCurve: panelMotion.bezierCurve(panelRevealBehavior.targetValue > 0 ? "enter" : "exit")
                    easing.overshoot: panelMotion.overshoot
                }
            }
            Behavior on fadeAmount {
                id: panelFadeBehavior
                enabled: !content.snappingMotion
                NumberAnimation { id: panelOpacityMotion; duration: panelMotion.duration("fade"); easing.type: panelMotion.easing("fade"); easing.bezierCurve: panelMotion.fadeCurve(panelFadeBehavior.targetValue > panelMotion.exitOpacity) }
            }
            Connections {
                target: panelMotion
                function onSignatureChanged() {
                    content.snappingMotion = true;
                    content.reveal = Qt.binding(() => scene.page === "" ? 0 : 1);
                    content.fadeAmount = Qt.binding(() => scene.page === "" ? panelMotion.exitOpacity : 1);
                    content.snappingMotion = false;
                }
            }
            // A pulled sheet keeps its own tracked fade until its release settles.
            opacity: item && item.chipMorph ? 1 : panelMotion.fade ? Math.max(0, Math.min(1, scene.pullDriven && item ? item.transitionFade : fadeAmount)) : 1
            enabled: scene.page !== ""
            sourceComponent: Surface {
                stateModel: scene
                reveal: content.reveal
                sheetOrigin: scene.sheetOrigin
                sharedSourceRect: scene.sheetSourceRect
                sharedSourceRadius: scene.sheetSourceRadius
            }
            onItemChanged: {
                overlay.surfaceAnimating = !!item && item.presentationAnimating;
                if (!item) scene.settlePull();
            }
            Connections {
                target: content.item
                function onPresentationAnimatingChanged() {
                    const animating = !!content.item && content.item.presentationAnimating === true;
                    overlay.surfaceAnimating = animating;
                    if (!animating) scene.settlePull();
                }
            }
        }
    }
    // A passive, short-lived output-local label. An empty region and no
    // keyboard focus keep every click/key with the existing window.
    PanelWindow {
        id: displayIdentityWindow
        objectName: "displayIdentityWindow"
        screen: scene.targetScreen
        readonly property var identity: scene.displayIdentification && scene.standaloneMode
            ? scene.displayIdentification.rowFor(scene.targetScreen.name) : null
        visible: identity !== null
        anchors { left: true; bottom: true }
        margins.left: Math.min(16, Math.max(0, Math.floor(scene.targetScreen.width / 4)))
        margins.bottom: Math.min(24, Math.max(0, Math.floor(scene.targetScreen.height / 4)))
        implicitWidth: Math.max(1, Math.min(300, scene.targetScreen.width - 2 * margins.left))
        implicitHeight: Math.max(1, Math.min(140, scene.targetScreen.height - 2 * margins.bottom))
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        mask: Region {}
        WlrLayershell.namespace: "dock"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        Rectangle {
            anchors.fill: parent
            radius: Math.min(scene.theme.radius, width / 2, height / 2)
            color: scene.theme.paper
            border.color: scene.theme.ink
            border.width: 2
            clip: true
            Accessible.role: Accessible.StaticText
            Accessible.name: displayIdentityWindow.identity
                ? qsTr("화면 %1 · %2").arg(displayIdentityWindow.identity.number).arg(displayIdentityWindow.identity.name) : ""
            Text {
                id: identityNumber
                anchors.top: parent.top
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: Math.min(12, parent.width / 8, parent.height / 8)
                height: Math.max(1, parent.height * 0.53)
                text: displayIdentityWindow.identity ? String(displayIdentityWindow.identity.number) : ""
                color: scene.theme.ink
                font.family: scene.theme.fontFamily
                font.pixelSize: Math.max(12, Math.min(68, height))
                fontSizeMode: Text.Fit
                minimumPixelSize: 10
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                Accessible.ignored: true
            }
            Text {
                anchors.top: identityNumber.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                anchors.margins: Math.min(8, parent.width / 10, parent.height / 10)
                text: displayIdentityWindow.identity ? displayIdentityWindow.identity.name : ""
                textFormat: Text.PlainText
                color: scene.theme.ink
                font.family: scene.theme.fontFamily
                font.pixelSize: scene.theme.typeScale.control
                minimumPixelSize: 10
                fontSizeMode: Text.HorizontalFit
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                Accessible.ignored: true
            }
        }
    }
}
