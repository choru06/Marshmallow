pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "app-icons" as Artwork
import "weather" as Weather
import "window-state/WindowStateLogic.js" as WindowLogic
import "standalone/StandaloneLogic.js" as Standalone

ShellRoot {
    id: root
    // UPower is optional: unknown power state leaves the chosen quality alone.
    Loader { id: powerSource; source: Quickshell.shellPath("BatteryState.qml") }
    Config {
        id: palette
        onBatteryPower: powerSource.item !== null && powerSource.item.onBatteryPower === true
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
    Loader {
        id: volumeChoice
        active: root.standaloneMode
        source: Quickshell.shellPath("VolumeState.qml")
        Binding { target: volumeChoice.item; property: "snapshot"; value: devices.value; when: volumeChoice.item !== null }
    }
    SessionExtras { id: sharedSessionExtras }
    AppLabState {
        id: appLaboratory
        theme: palette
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
    BlurMonitor { id: blurMonitor; wanted: palette.usesBackdropBlur }
    QtObject { id: focusHold; property int count: 0 }
    // The output whose sheet is open; opening a sheet elsewhere closes it.
    QtObject { id: openSheet; property var owner: null }
    // One countdown for the whole shell, shown in every screen's island.
    TimerState {
        id: countdown
        theme: palette
        standaloneMode: root.standaloneMode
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
    }
    SystemClock { id: minuteClock; precision: SystemClock.Minutes }
    CaptureState { id: sharedCapture; standaloneMode: root.standaloneMode && Quickshell.env("MARSHMALLOW_COMPOSITOR") !== "kwin"; outputName: root.activeOutput }
    RemoteState { id: sharedRemote }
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
    IpcHandler {
        target: "marshmallow"
        function gesture(action: string, output: string): string { return root.gestureAction(action, output); }
        function toggleApps(): void { root.togglePage("apps"); }
        function toggleControls(): void { root.togglePage("controls"); }
        function toggleWindows(): void { root.togglePage("windows"); }
        function openSessionExtras(): void {
            const scene = root.sceneFor("controls");
            if (scene) scene.openSessionExtras();
        }
        function toggleNotifications(): void { root.togglePage(notifyCenter.item ? "notifications" : "controls"); }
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
    Variants {
        id: outputs
        model: Quickshell.screens
        ScreenShell {
            required property var modelData
            targetScreen: modelData
            theme: palette
            startupReveal: startupSequence
            blurAvailable: palette.usesBackdropBlur && blurMonitor.available
            clock: minuteClock
            shellFocus: focusHold
            shellTimer: countdown
            deviceState: devices
            sessionExtras: sharedSessionExtras
            notificationState: notifier
            idleInhibit: idleChoice.item
            appLab: appLaboratory
            weather: currentWeather
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
            captureTool: sharedCapture
            remoteTool: sharedRemote
            sharedMedia: playerChoice.item
            sharedBattery: powerSource.item
            sharedVolume: volumeChoice.item
            sheetOwner: openSheet
            standaloneMode: root.standaloneMode
            taskMonitor: root.taskMonitor
            activeOutput: root.activeOutput
            imeOutput: root.imeOutput
        }
    }
}
