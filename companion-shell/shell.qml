pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "app-icons" as Artwork
import "weather" as Weather
import "window-state/WindowStateLogic.js" as WindowLogic

ShellRoot {
    id: root
    // UPower is optional: unknown power state leaves the chosen quality alone.
    Loader { id: powerSource; source: Quickshell.shellPath("BatteryState.qml") }
    Config {
        id: palette
        onBatteryPower: powerSource.item !== null && powerSource.item.onBatteryPower === true
    }
    StartupReveal { id: startupSequence; theme: palette }
    DeviceState { id: devices }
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
        running: true
    }
    BlurMonitor { id: blurMonitor; wanted: palette.usesBackdropBlur }
    QtObject { id: focusHold; property int count: 0 }
    // The output whose sheet is open; opening a sheet elsewhere closes it.
    QtObject { id: openSheet; property var owner: null }
    // One countdown for the whole shell, shown in every screen's island.
    TimerState {
        id: countdown
        theme: palette
        onCompleted: wasFocus => {
            Quickshell.execDetached(["notify-send", "-a", "마시멜로 터치", "-i", "org.marshmallow.launcher",
                                     wasFocus ? "집중 시간이 끝났습니다" : "타이머가 끝났습니다"]);
        }
    }
    NotifierState {
        id: notifier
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
    CaptureState { id: sharedCapture }
    RemoteState { id: sharedRemote }
    // One player choice for every output. A missing MPRIS service only hides media.
    Loader { id: playerChoice; source: Quickshell.shellPath("MediaState.qml") }
    // Plasma's task model for the dock (window cycling, counts, closing) and
    // for which output is in use. Created at run time so that a session
    // without org.kde.taskmanager still starts, only without these.
    property var taskMonitor: null
    function loadTaskMonitor() {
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
    IpcHandler {
        target: "marshmallow"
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
            appLab: appLaboratory
            weather: currentWeather
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
            captureTool: sharedCapture
            remoteTool: sharedRemote
            sharedMedia: playerChoice.item
            sharedBattery: powerSource.item
            sheetOwner: openSheet
            taskMonitor: root.taskMonitor
            activeOutput: root.activeOutput
            imeOutput: root.imeOutput
        }
    }
}
