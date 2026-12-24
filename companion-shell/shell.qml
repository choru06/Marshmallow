pragma ComponentBehavior: Bound
import QtQuick
import QtCore
import Quickshell
import Quickshell.Io
import "app-icons" as Artwork
import "app-launch" as AppLaunch
import "weather" as Weather
import "window-state/WindowStateLogic.js" as WindowLogic
import "standalone/StandaloneLogic.js" as Standalone
import "standalone/TouchKeyboardPolicy.js" as TouchKeyboardPolicy
import "standalone" as StandaloneUi
import "OutputTestLogic.js" as OutputTest

ShellRoot {
    id: root
    // One battery source and warning latch across outputs. The daemon already
    // publishes validated UPower records in standalone sessions.
    BatteryStatus {
        id: powerSource
        daemonReading: root.standaloneMode && root.taskMonitor
            && root.taskMonitor.standalone === true ? root.taskMonitor.deviceFields.battery : undefined
        onNotice: (kind, message) => {
            const scene = root.sceneFor("");
            if (scene) scene.showNotice(message);
            // The independent session has no Plasma power warning provider.
            // A critical system notification also reaches fullscreen users.
            if (root.standaloneMode && kind === "critical")
                Quickshell.execDetached(["notify-send", "-u", "critical", "-a", "마시멜로",
                    "-i", "battery-caution", "배터리 부족", message]);
        }
    }
    Config {
        id: palette
        onBatteryPower: powerSource.onBatteryPower
        iconThemeChoices: Artwork.AppIcons.installedThemes
        iconPackState: Artwork.AppIcons.packState
        onRefreshIconThemes: Artwork.AppIcons.queueCatalogRefresh()
    }
    Binding { target: Artwork.AppIcons; property: "iconMode"; value: palette.appIconMode }
    Binding { target: Artwork.AppIcons; property: "selectedPack"; value: palette.appIconTheme }
    Binding { target: Artwork.AppIcons; property: "overlayCustom"; value: palette.appIconOverlay }
    // One profile execution queue survives the lifetime of any one output.
    AppLaunch.AppLauncher {
        id: rootAppLauncher
        dark: palette.isDark === true
        exactAppIds: !!root.taskMonitor && root.taskMonitor.standalone === true
            && root.taskMonitor.exactAppIds === true
        visibleAppIds: {
            // Both native and Plasma monitors expose session-wide identities.
            // The legacy per-output fallback remains usable without a monitor.
            if (root.taskMonitor) return root.taskMonitor.appIds || [];
            const ids = [];
            for (let i = 0; i < outputs.instances.length; ++i)
                for (const appId of outputs.instances[i].runningIds || [])
                    if (!ids.includes(appId)) ids.push(appId);
            return ids;
        }
    }
    StartupReveal { id: startupSequence; theme: palette }
    DeviceState {
        id: devices
        standaloneMode: root.standaloneMode
        eventFields: {
            if (!root.standaloneMode) return {};
            const fields = Object.assign({}, root.taskMonitor && root.taskMonitor.standalone === true ? root.taskMonitor.deviceFields : {});
            if (volumeChoice.item && volumeChoice.item.sinkReady)
                fields.sound = {value:volumeChoice.item.percent,muted:volumeChoice.item.muted === true};
            return fields;
        }
    }
    // One source-transition policy, using the same native device mutation
    // lease and result path as the manual power profile controls.
    PowerPolicyState {
        id: autoPower
        enabled: root.standaloneMode && palette.settingsLoaded && palette.settingsWritable && palette.autoPowerMode
        monitor: root.standaloneMode && root.taskMonitor && root.taskMonitor.standalone === true ? root.taskMonitor : null
        deviceState: devices
        onNotice: message => {
            const scene = root.sceneFor("");
            if (scene) scene.showNotice(message);
        }
    }
    Loader {
        id: volumeChoice
        active: root.standaloneMode
        source: Quickshell.shellPath("VolumeState.qml")
        Binding { target: volumeChoice.item; property: "snapshot"; value: devices.value; when: volumeChoice.item !== null }
    }
    // One optional PipeWire capture observer for both session types and all outputs.
    Loader { id: audioPrivacy; source: Quickshell.shellPath("AudioPrivacyState.qml") }
    // Microphone, camera and screen sharing in use, for every output's top-bar chip.
    MediaPrivacyState {
        id: mediaPrivacy
        audio: audioPrivacy.item
        allowed: !["pending","secure"].includes(lockRouter.lockState)
    }
    SessionExtras {
        id: sharedSessionExtras
        recordingAllowed: Standalone.clipboardSessionAllowed(root.standaloneMode,
            root.taskMonitor ? root.taskMonitor.sessionLifecycle : null,
            Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== "", lockRouter.lockState, lockRouter.pending)
    }
    AppLabState {
        id: appLaboratory
        theme: palette
        preloadApps: false
        onConfigurationChanged: Artwork.AppIcons.refreshOverrides()
    }
    Weather.WeatherProvider {
        id: currentWeather
        enabled: palette.weatherEnabled
        latitude: palette.weatherLatitude
        longitude: palette.weatherLongitude
        locationName: palette.weatherLocationName
        units: palette.weatherUnits
        cache: palette.weatherCache
    }
    Process {
        id: prepareNotifications
        command: ["python3", Quickshell.shellPath("bridge.py"), "prepare-notifications"]
        running: !root.standaloneMode
    }
    // One attempt per supervised login, not per output or shell restart.
    BridgeProcess {
        id: startupApps
        timeoutMs: 60000
        onFinished: result => {
            if (!result.ok || (result.value && result.value.failed && result.value.failed.length))
                console.warn("Marshmallow: some startup apps could not be launched; check the startup app settings.")
        }
    }
    Timer {
        interval: 1500
        running: root.standaloneMode && Quickshell.env("MARSHMALLOW_STARTUP_APPS") === "1"
        repeat: false
        onTriggered: startupApps.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "startup-apps-run"])
    }
    // Super+E is one session-wide request. Only the daemon chooses a
    // fallback, before hand-off. A lost reply must never open a second window.
    BridgeProcess {
        id: homeFolder
        objectName: "homeFolderRequest"
        timeoutMs: 15000
        onFinished: result => {
            if (result.ok && result.value && result.value.requested === true) return;
            const scene = root.sceneFor("");
            if (!scene) return;
            if (!result.ok && result.error === "folder-invalid")
                scene.showNotice("홈 폴더의 위치와 접근 권한을 확인해 주세요.");
            else if (!result.ok && ["file-manager-unavailable", "file-manager-open-failed"].includes(result.error))
                scene.showNotice("홈 폴더를 열지 못했습니다. 기본 파일 관리자를 확인해 주세요.");
            else
                scene.showNotice("홈 폴더 열기 결과를 확인하지 못했습니다. 열린 창을 먼저 확인해 주세요.");
        }
    }
    BlurMonitor { id: blurMonitor; wanted: palette.usesBackdropBlur }
    QtObject { id: focusHold; property int count: 0 }
    // The output whose sheet is open; opening a sheet elsewhere closes it.
    QtObject { id: openSheet; property var owner: null }
    // One optional sound per session, never one per monitor. Keep the
    // same live hardware-serial contract as the speaker test.
    QtObject {
        id: timerEarcon
        readonly property var volume: volumeChoice.item
        readonly property var targetSink: volume ? volume.sink : null
        readonly property string targetSerial: root.standaloneMode && volume && volume.percent > 0
            ? OutputTest.target(volume.sinkReady, volume.outputNodes, targetSink, volume.sinkSelectionBusy) : ""
        readonly property bool allowed: palette.timerCompletionSound === true
            && palette.editingOptions.timerCompletionSound === true && targetSerial !== ""
            && palette.editingOptions.doNotDisturb !== true
        property string playingSerial: ""
        property var playingSink: null
        property bool cancelRequested: false
        function play(kind) {
            if (!allowed || player.running || !["timer", "focus", "break"].includes(kind)) return;
            playingSerial = targetSerial;
            playingSink = targetSink;
            cancelRequested = false;
            player.command = ["python3", "-B", Quickshell.shellPath("speaker_test.py"),
                playingSerial, "earcon", kind];
            player.running = true;
        }
        function cancelIfInvalid() {
            if (player && player.running && !cancelRequested && (!allowed
                    || !OutputTest.playbackTargetMatches(playingSink, playingSerial, targetSink, targetSerial))) {
                cancelRequested = true;
                try { player.write("STOP\n"); } catch (_) {}
                player.signal(15);
            }
        }
        onAllowedChanged: cancelIfInvalid()
        onTargetSerialChanged: cancelIfInvalid()
        onTargetSinkChanged: cancelIfInvalid()
        property Process player: Process {
            objectName: "timerEarconPlayer"
            stdinEnabled: true
            onExited: {
                timerEarcon.playingSerial = "";
                timerEarcon.playingSink = null;
                timerEarcon.cancelRequested = false;
            }
        }
    }
    // One countdown for the whole shell, shown in every screen's island.
    TimerState {
        id: countdown
        theme: palette
        standaloneMode: root.standaloneMode
        onAudibleCompleted: kind => timerEarcon.play(kind)
        onCompleted: wasFocus => {
            Quickshell.execDetached(["notify-send", "-a", "마시멜로 터치", "-i", "org.marshmallow.launcher",
                                     wasFocus ? "집중 시간이 끝났습니다" : "타이머가 끝났습니다"]);
        }
    }
    Loader {
        id: idleChoice
        active: root.standaloneMode
        source: Quickshell.shellPath("standalone/IdleInhibitState.qml")
        Binding {
            target: idleChoice.item
            property: "screenAvailable"
            value: !!root.taskMonitor && root.taskMonitor.idleInhibitAvailable === true && Quickshell.screens.length > 0
            when: idleChoice.item !== null
        }
        Binding {
            target: idleChoice.item
            property: "sessionAllowed"
            value: Standalone.idleSessionAllowed(root.taskMonitor ? root.taskMonitor.sessionLifecycle : null,
                Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== "", lockRouter.lockState, lockRouter.pending)
            when: idleChoice.item !== null
        }
    }
    // One idle policy per login, not one timer per screen.
    Loader {
        id: automaticLock
        active: root.standaloneMode && Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== ""
        source: Quickshell.shellPath("standalone/AutoLockState.qml")
        Binding { target: automaticLock.item; property: "minutes"; value: palette.settingsLoaded && palette.settingsWritable ? palette.autoLockMinutes : 0; when: automaticLock.item !== null }
        Binding { target: automaticLock.item; property: "protocolAvailable"; value: !!root.taskMonitor && root.taskMonitor.idleNotifyAvailable === true && Quickshell.screens.length > 0; when: automaticLock.item !== null }
        Binding { target: automaticLock.item; property: "lifecycle"; value: root.taskMonitor ? root.taskMonitor.sessionLifecycle : null; when: automaticLock.item !== null }
        Binding { target: automaticLock.item; property: "inhibited"; value: !!idleChoice.item && idleChoice.item.busy; when: automaticLock.item !== null }
    }
    // Standalone only: the session's polkit authentication agent (password
    // prompts for privileged actions). Plasma keeps polkit-kde-agent.
    StandaloneUi.PolkitAgentGate {
        id: polkitAgent
        standaloneMode: root.standaloneMode
        theme: palette
        outputName: root.activeOutput
    }
    // Marshmallow compositor only: its own animations follow the motion settings.
    StandaloneUi.ReducedMotionSync { theme: palette }
    // Night light lives in the standalone session only: Plasma and KWin keep
    // their own night colour, so nothing here touches the display there.
    Loader {
        id: nightLightChoice
        active: root.standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") !== "kwin"
        source: Quickshell.shellPath("standalone/NightLightState.qml")
        Binding { target: nightLightChoice.item; property: "theme"; value: palette; when: nightLightChoice.item !== null }
    }
    // Rotation lock for a tablet's own panel, standalone managed sessions only.
    // The daemon helper reads the accelerometer and turns the panel; the
    // tile appears only on a device that reports one.
    Loader {
        id: autoRotateChoice
        active: root.standaloneMode && Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== ""
        source: Quickshell.shellPath("standalone/AutoRotateState.qml")
        Binding { target: autoRotateChoice.item; property: "theme"; value: palette; when: autoRotateChoice.item !== null }
    }
    NotifierState {
        id: notifier
        standaloneMode: root.standaloneMode
        theme: palette
        deviceState: devices
        preparing: prepareNotifications.running
        serviceLoaded: notifyCenter.item !== null
        serviceReady: notifyCenter.status === Loader.Ready
        serviceFailed: notifyCenter.status === Loader.Error
    }
    Loader {
        id: notifyCenter
        active: notifier.shellEnabled
        source: Quickshell.shellPath("NotifyCenter.qml")
        Binding {
            target: notifyCenter.item
            property: "quiet"
            value: palette.doNotDisturb
            when: notifyCenter.item !== null
        }
        // Per-app popup choices are kept in the shell settings file.
        Binding {
            target: notifyCenter.item
            property: "settings"
            value: palette
            when: notifyCenter.item !== null
        }
    }
    SystemClock { id: minuteClock; precision: SystemClock.Minutes }
    // ---- Marshmallow lock screen (standalone only, opt-in) ------------------
    // LockScreen.qml needs Quickshell.Wayland's session lock and
    // Quickshell.Services.Pam. If either is missing the load fails, the router
    // sees no native lock and every request keeps the swaylock path.
    Loader {
        id: nativeLockChoice
        active: false
        Component.onCompleted: {
            if (!root.standaloneMode) return;
            setSource(Quickshell.shellPath("standalone/LockScreen.qml"), {theme: palette, weather: currentWeather});
            active = true;
        }
        onStatusChanged: if (status === Loader.Error)
            console.info("Marshmallow: native lock screen unavailable; swaylock stays the lock provider.")
    }
    StandaloneUi.LockRouter {
        id: lockRouter
        theme: palette
        nativeLock: root.standaloneMode && nativeLockChoice.status === Loader.Ready ? nativeLockChoice.item : null
        onNotice: text => {
            const scene = root.sceneFor("");
            if (scene) scene.showNotice(text);
        }
    }
    Connections {
        target: root.standaloneMode ? root.taskMonitor : null
        ignoreUnknownSignals: true
        function onSessionRequested(request) {
            if (request === "lock" && idleChoice.item) idleChoice.item.revoke();
            lockRouter.sessionRequest(request);
        }
    }
    // "미리 보기": the lock design in an ordinary window. Nothing is locked
    // and nothing typed there is checked or kept.
    Loader {
        id: lockPreview
        active: lockRouter.previewOpen
        sourceComponent: FloatingWindow {
            implicitWidth: 960
            implicitHeight: 600
            title: "마시멜로 잠금 화면 미리 보기"
            color: palette.paper
            visible: true
            onVisibleChanged: if (!visible) lockRouter.previewOpen = false
            StandaloneUi.LockSurface {
                anchors.fill: parent
                theme: palette
                weather: currentWeather
                preview: true
                userName: Quickshell.env("USER") || ""
            }
            TouchButton {
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: 16
                theme: palette
                text: "미리 보기 닫기"
                symbol: "dismiss"
                onClicked: lockRouter.previewOpen = false
            }
        }
    }
    CapabilityMonitor {
        id: sharedCapabilities
        standaloneMode: root.standaloneMode
    }
    CaptureState {
        id: sharedCapture
        available: sharedCapabilities.state.capture
        sessionAllowed: !root.standaloneMode || Standalone.idleSessionAllowed(
            root.taskMonitor ? root.taskMonitor.sessionLifecycle : null,
            Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== "", lockRouter.lockState, lockRouter.pending)
        standaloneMode: root.standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") !== "kwin"
        portalMode: root.standaloneMode && Quickshell.env("MARSHMALLOW_CAPTURE_BACKEND") === "portal"
        outputName: root.activeOutput
        outputScreens: Array.from(Quickshell.screens)
    }
    RecordingState {
        id: sharedRecording
        nativeMode: Quickshell.env("MARSHMALLOW_NATIVE_RECORDING") === "1"
        allowed: root.standaloneMode && Standalone.idleSessionAllowed(
            root.taskMonitor ? root.taskMonitor.sessionLifecycle : null,
            Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== "", lockRouter.lockState, lockRouter.pending)
    }
    RemoteState { id: sharedRemote; preloadProbe: false }
    SpectrumState { id: spectrumMonitor }
    // One player choice for every output. A missing MPRIS service only hides media.
    Loader { id: playerChoice; source: Quickshell.shellPath("MediaState.qml") }
    // Plasma's task model for the dock (window cycling, counts, closing) and
    // for which output is in use. Created at run time so that a session
    // without org.kde.taskmanager still starts, only without these.
    readonly property bool standaloneMode: Quickshell.env("MARSHMALLOW_STANDALONE") === "1"
    property var taskMonitor: null
    function loadTaskMonitor() {
        if (standaloneMode) {
            const component = Qt.createComponent(Qt.resolvedUrl("standalone/StandaloneWindowMonitor.qml"));
            if (component.status === Component.Ready)
                taskMonitor = component.createObject(root);
            else
                console.warn("Marshmallow: standalone window monitor unavailable: " + component.errorString());
            return; // Never load the Plasma task model in explicit standalone mode.
        }
        try {
            const access = Qt.createQmlObject('import QtQml\nimport "window-state" as WindowState\n'
                + 'QtObject { readonly property QtObject monitor: WindowState.ActiveWindowMonitor }',
                root, Qt.resolvedUrl("TaskMonitorAccess.qml"));
            taskMonitor = access.monitor;
        } catch (error) {
            console.info("Marshmallow: Plasma task model unavailable; the dock uses its basic behaviour.");
            taskMonitor = null;
        }
    }
    Component.onCompleted: loadTaskMonitor()
    // The output with the active window. Shell surfaces take focus without a
    // task, so the last known output stays until another window is activated.
    property string lastActiveOutput: ""
    readonly property rect activeWindowScreen: taskMonitor ? taskMonitor.activeScreen : Qt.rect(0, 0, 0, 0)
    // Track geometry and output-list changes as well as new active windows.
    readonly property string currentActiveOutput: outputAt(activeWindowScreen)
    onCurrentActiveOutputChanged: if (currentActiveOutput) lastActiveOutput = currentActiveOutput
    function outputAt(rect) {
        return WindowLogic.outputAt(rect, Quickshell.screens);
    }
    readonly property string imeOutput: {
        const state = sharedSessionExtras.ime.state;
        if (state && (state.rect[0] || state.rect[1] || state.rect[2] || state.rect[3])) {
            const rect = state.rect;
            const output = outputAt(Qt.rect(rect[0], rect[1], Math.max(1, rect[2]), Math.max(1, rect[3])));
            if (output) return output;
        }
        return activeOutput;
    }
    readonly property string activeOutput: {
        const screens = Quickshell.screens;
        for (let i = 0; i < screens.length; ++i) if (screens[i].name === lastActiveOutput) return lastActiveOutput;
        return screens.length > 0 ? screens[0].name : "";
    }
    // Global requests (keyboard shortcuts, scripts) go to the output in use.
    // A request for the page already open closes it where it is open.
    function sceneFor(page) {
        const scenes = [];
        for (let i = 0; i < outputs.instances.length; ++i) scenes.push(outputs.instances[i]);
        const owner = openSheet.owner;
        if (page && owner && owner.page === page && scenes.indexOf(owner) >= 0) return owner;
        return scenes.find(scene => scene.targetScreen && scene.targetScreen.name === activeOutput)
            || scenes.find(scene => scene.firstScreen) || scenes[0] || null;
    }
    function togglePage(page) {
        const scene = sceneFor(page);
        if (scene) scene.togglePage(page, "");
    }
    // Compositor-owned gestures send only completed semantic actions. No raw
    // input-device access and no interception of another app\'s touches.
    function gestureAction(action, output) {
        if (!standaloneMode || !palette.touchGesturesEnabled) return "disabled";
        const plan = Standalone.gesturePlan(action);
        if (!plan) return "invalid-action";
        const scenes = Array.from(outputs.instances);
        const scene = output ? scenes.find(s => s.targetScreen && s.targetScreen.name === output) : sceneFor("");
        if (!scene) return "no-output";
        const owner = openSheet.owner;
        if (scene.sheetOperationBusy || (owner && owner !== scene && owner.sheetOperationBusy)) return "busy";
        if (plan.kind === "close") return scene.closeSheet() ? "accepted" : "busy";
        if (plan.kind === "dock") {
            scene.showDockFromControls(false);
            return "accepted";
        }
        if (scene.page === plan.page) return "accepted";
        return scene.openPage(plan.page) ? "accepted" : "busy";
    }
    // The native window switcher (standalone/NativeSwitcher.qml) on the output
    // in use. A strip already open elsewhere keeps the cycle where it started.
    function switcherAction(direction) {
        // Plasma sessions have KWin's own tabbox; a direct call still helps.
        if (!standaloneMode) {
            if (!["next", "previous", "prev"].includes(String(direction || "next").toLowerCase())) return "unavailable";
            togglePage("windows");
            return "windows";
        }
        const scenes = Array.from(outputs.instances);
        const scene = scenes.find(s => s.switcherShown) || sceneFor("");
        return scene ? scene.switcherCommand(direction) : "no-output";
    }
    // Each output's island answers only its own dock-<output> IPC handler
    // (ScreenShell keeps the island private, and Quickshell's Scope children
    // cannot be listed from JS), so ask that handler for the output in use.
    function toggleIsland() {
        const scene = sceneFor("");
        if (!scene || !scene.targetScreen) return;
        Quickshell.execDetached(["qs", "ipc", "--path", Quickshell.shellPath("shell.qml"),
                                 "call", "dock-" + scene.targetScreen.name, "toggleIsland"]);
    }
    // ---- Motion mirror for KWin's Alt+Tab ----------------------------------
    // KWin runs org.marshmallow.switcher in its own process and cannot read
    // the settings file (Qt forbids local XMLHttpRequest), so the resolved
    // "sheet" recipe, the same one NativeSwitcher and the sheets use, is
    // written to a small INI file that the switcher reads with QtCore Settings
    // each time it opens. Only resolved values are stored, never settings.
    MotionStyle { id: switcherMotion; theme: palette; channel: "sheet" }
    readonly property string motionMirrorPath: {
        const xdg = Quickshell.env("XDG_CACHE_HOME") || "";
        return (xdg.startsWith("/") ? xdg : Quickshell.env("HOME") + "/.cache") + "/marshmallow-touch-motion.ini";
    }
    // Keys are read by data/kwin/tabbox/.../switcher-motion.js profile().
    readonly property string motionMirrorText: {
        const style = switcherMotion;
        const resolved = style.resolved;
        const round = value => String(Math.round(Number(value) * 10000) / 10000);
        const list = points => points.map(round).join(" ");
        return ["[Motion]", "version=1",
                "enabled=" + (resolved.enabled === true), "reduced=" + (resolved.reduced === true),
                "spatial=" + (resolved.spatial === true), "fade=" + (resolved.fade === true),
                "enter=" + style.duration("enter"), "fadeDuration=" + style.duration("fade"),
                "select=" + style.duration("press"),
                "entryScale=" + round(style.entryScale), "entryX=" + round(style.entryX), "entryY=" + round(style.entryY),
                "entryOpacity=" + round(style.entryOpacity),
                "scaleCurve=" + list(style.transitionCurve("enter", "scale")),
                "xCurve=" + list(style.transitionCurve("enter", "x")),
                "yCurve=" + list(style.transitionCurve("enter", "y")),
                "fadeCurve=" + list(style.fadeCurve(true)),
                "selectCurve=" + list(style.bezierCurve("settle")), ""].join("\n");
    }
    onMotionMirrorTextChanged: motionMirrorWrite.restart()
    FileView {
        id: motionMirror
        path: root.motionMirrorPath
        blockLoading: true
        atomicWrites: true
        printErrors: false
    }
    // Settle slider drags into one write.
    Timer {
        id: motionMirrorWrite
        interval: 400
        running: true
        onTriggered: if (motionMirror.text() !== root.motionMirrorText) motionMirror.setText(root.motionMirrorText)
    }
    StandaloneUi.LogoutShortcut {
        id: logoutShortcut
        display: Quickshell.env("WAYLAND_DISPLAY") || ""
        endpoint: Quickshell.env("MARSHMALLOW_SESSION_CONTROL") || ""
        allowed: root.standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") === "marshmallow"
            && sharedCapabilities.state.session.includes("logout")
            && Standalone.idleSessionAllowed(root.taskMonitor?.sessionLifecycle, true, lockRouter.lockState, lockRouter.pending)
    }
    IpcHandler {
        target: "marshmallow"
        function requestLogout(display: string, tag: string, serial: string): bool {
            return logoutShortcut.request(root.sceneFor("controls"), display, tag, serial);
        }
        function cancelLogout(display: string, tag: string, serial: string): bool {
            return logoutShortcut.cancel(display, tag, serial);
        }
        // Focus diagnosis only, with no session or request identifiers.
        function logoutPrompt(): string { return logoutShortcut.status; }
        function gesture(action: string, output: string): string { return root.gestureAction(action, output); }
        function toggleApps(): void { root.togglePage("apps"); }
        function toggleControls(): void { root.togglePage("controls"); }
        function toggleWindows(): void { root.togglePage("windows"); }
        function openSessionExtras(): void {
            const scene = root.sceneFor("controls");
            if (scene) scene.openSessionExtras();
        }
        // Open existing clipboard controls; recording remains an explicit choice.
        function openClipboard(): bool {
            const scene = root.sceneFor("controls");
            return !!scene && scene.openSessionExtras(true);
        }
        // The IPC reply acknowledges starting the request, not a visible window.
        function openFileManager(): bool {
            if (root.standaloneMode) {
                if (homeFolder.running) {
                    const scene = root.sceneFor("");
                    if (scene) scene.showNotice("홈 폴더 열기 요청을 처리 중입니다.");
                    return false;
                }
                if (homeFolder.start([homeFolder.daemon || "marshmallow-daemon", "--helper", "open-folder", "~"]))
                    return true;
            } else {
                const home = StandardPaths.writableLocation(StandardPaths.HomeLocation);
                if (home.toString().startsWith("file:///") && Qt.openUrlExternally(home)) return true;
            }
            const scene = root.sceneFor("");
            if (scene) scene.showNotice("파일 관리자를 열지 못했습니다. 앱 보관함에서 찾아 주세요.");
            return false;
        }
        function toggleNotifications(): void { root.togglePage(notifyCenter.item ? "notifications" : "controls"); }
        // Super+I: the island ("진행 중인 일") on the output in use.
        function toggleIsland(): void { root.toggleIsland(); }
        // Super+L: the same session lock the control center's 잠금 uses.
        function lockScreen(): void {
            if (idleChoice.item) idleChoice.item.revoke();
            const scene = root.sceneFor("");
            if (scene) scene.runAction("session", "lock");
        }
        // For the bridge's suspend recheck and the sleep guards. "secure" is
        // only ever the compositor's confirmation of the Marshmallow lock.
        // There is deliberately no unlock request here.
        function lockState(): string { return lockRouter.lockState; }
        // Revalidate only the currently dispatched idle observation. A
        // missing policy, reload or retired token never authorizes a lock.
        function autoLockAuthorized(token: string): string {
            return automaticLock.item ? automaticLock.item.authorizeLock(token) : "retired";
        }
        function lockForSleep(): string {
            if (idleChoice.item) idleChoice.item.revoke();
            return lockRouter.lockForSleep();
        }
        function toggleDock(): void {
            const scene = root.sceneFor("");
            if (scene) scene.toggleDock();
        }
        function capture(mode: string): bool { return sharedCapture.start(mode, 0, false); }
        // Alt+Tab / Super+Tab: next, previous, commit or cancel. The standalone
        // session's switcher.sh falls back to toggleWindows when this fails.
        function switcher(direction: string): string { return root.switcherAction(direction); }
        function openCapture(): void {
            const scene = root.sceneFor("capture");
            if (scene) scene.openPage("capture");
        }
        // For checks: the output that global requests go to.
        function activeOutput(): string { return root.activeOutput; }
    }
    // 화면 자판 for ordinary apps: standalone only. Loaded unless the setting is
    // "끄기"; the host itself decides whether the keyboard is on ("자동" needs a
    // touch screen). Without the daemon's virtual-keyboard helper it stays hidden.
    Loader {
        id: touchKeyboardChoice
        active: root.standaloneMode && palette.settingsLoaded && palette.touchKeyboardMode !== "off"
        source: Quickshell.shellPath("standalone/TouchKeyboardHost.qml")
        Binding { target: touchKeyboardChoice.item; property: "theme"; value: palette; when: touchKeyboardChoice.item !== null }
        Binding { target: touchKeyboardChoice.item; property: "outputName"; value: root.activeOutput; when: touchKeyboardChoice.item !== null }
        Binding {
            target: touchKeyboardChoice.item
            property: "focusContext"
            value: (root.taskMonitor && root.taskMonitor.activeAppId) || ""
            when: touchKeyboardChoice.item !== null
        }
        Binding {
            target: touchKeyboardChoice.item
            property: "sessionAllowed"
            value: Standalone.idleSessionAllowed(root.taskMonitor ? root.taskMonitor.sessionLifecycle : null,
                Quickshell.env("MARSHMALLOW_SESSION_CONTROL") !== "", lockRouter.lockState, lockRouter.pending)
            when: touchKeyboardChoice.item !== null
        }
    }
    // For a key or gesture binding: qs ipc call touchKeyboard toggle|show|hide.
    // Answers shown, hidden, unavailable (no helper), locked or disabled (the
    // setting is off, or automatic on a device without a touch screen).
    IpcHandler {
        target: "touchKeyboard"
        function toggle(): string { return touchKeyboardChoice.item ? touchKeyboardChoice.item.request("toggle") : "disabled"; }
        function show(): string { return touchKeyboardChoice.item ? touchKeyboardChoice.item.request("show") : "disabled"; }
        function hide(): string { return touchKeyboardChoice.item ? touchKeyboardChoice.item.request("hide") : "disabled"; }
    }
    // 고정 키 표시: which modifiers sticky keys is holding, and which button
    // mouse keys keep down or click, in the Marshmallow compositor's native
    // session only. The reading comes over the compositor's
    // one `msg subscribe` stream. 화면 자판 already keeps that stream while it
    // follows touch use, and then its reader is the one read here; this reader
    // runs only while that one does not, so there is one client either way.
    readonly property bool keyboardReadsInput: touchKeyboardChoice.status !== Loader.Error
        && TouchKeyboardPolicy.needsInput(palette.touchKeyboardMode, palette.touchKeyboardAutoShow === true)
    StandaloneUi.CompositorInputState {
        id: stickyKeysReader
        wanted: root.standaloneMode && palette.settingsLoaded && !root.keyboardReadsInput
    }
    Loader {
        id: stickyKeysChoice
        active: root.standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") === "marshmallow"
        source: Quickshell.shellPath("standalone/StickyKeysHost.qml")
        Binding { target: stickyKeysChoice.item; property: "theme"; value: palette; when: stickyKeysChoice.item !== null }
        Binding { target: stickyKeysChoice.item; property: "outputName"; value: root.activeOutput; when: stickyKeysChoice.item !== null }
        Binding {
            target: stickyKeysChoice.item
            property: "sticky"
            value: root.keyboardReadsInput && touchKeyboardChoice.item ? touchKeyboardChoice.item.input.sticky : stickyKeysReader.sticky
            when: stickyKeysChoice.item !== null
        }
        Binding {
            target: stickyKeysChoice.item
            property: "mouse"
            value: root.keyboardReadsInput && touchKeyboardChoice.item ? touchKeyboardChoice.item.input.mouse : stickyKeysReader.mouse
            when: stickyKeysChoice.item !== null
        }
    }
    DisplayIdentifyState {
        id: displayIdentifyState
        allowed: root.standaloneMode && !["pending","secure"].includes(lockRouter.lockState)
            && lockRouter.pending === ""
        screens: root.standaloneMode ? Array.from(Quickshell.screens) : []
    }
    Variants {
        id: outputs
        model: Quickshell.screens
        ScreenShell {
            required property var modelData
            targetScreen: modelData
            theme: palette
            capabilityMonitor: sharedCapabilities
            startupReveal: startupSequence
            blurAvailable: palette.usesBackdropBlur && blurMonitor.available
            clock: minuteClock
            shellFocus: focusHold
            shellTimer: countdown
            deviceState: devices
            sessionExtras: sharedSessionExtras
            notificationState: notifier
            idleInhibit: idleChoice.item
            powerPolicy: root.standaloneMode ? autoPower : null
            autoLockState: automaticLock.item
            nightLight: nightLightChoice.item
            autoRotate: autoRotateChoice.item
            appLab: appLaboratory
            sharedAppLauncher: rootAppLauncher
            weather: currentWeather
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
            captureTool: sharedCapture
            recordingTool: sharedRecording
            remoteTool: sharedRemote
            sharedMedia: playerChoice.item
            sharedSpectrum: spectrumMonitor
            sharedBattery: powerSource
            sharedVolume: volumeChoice.item
            privacyState: audioPrivacy.item
            mediaPrivacy: mediaPrivacy
            sheetOwner: openSheet
            standaloneMode: root.standaloneMode
            taskMonitor: root.taskMonitor
            activeOutput: root.activeOutput
            imeOutput: root.imeOutput
            lockRouter: lockRouter
            displayIdentification: displayIdentifyState
        }
    }
}
