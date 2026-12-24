// SPDX-License-Identifier: MIT
// Generated standalone login. Drive the production pinned button, not an
// activation helper or keyboard overlay that could take focus from a client.
import QtQuick
import Quickshell
import "." as Shell
import "app-icons" as Artwork
import "app-launch" as Launch
import "standalone" as Standalone
import "DockEntries.js" as DockEntries

ShellRoot {
    id: root
    readonly property string appId: Quickshell.env("MM_DOCK_APP_ID")
    readonly property string decoyId: "org.example.MallowDecoy"
    property string phase: "cold"
    property int epoch: 0
    property string targetWindow: ""
    property string decoyWindow: ""
    property bool accepted: false
    property bool activated: false

    Shell.Config {
        id: config
        onRecentAppsChanged: if (root.epoch) root.fail("recents")
    }
    Standalone.StandaloneWindowMonitor {
        id: monitor
        onSnapshotChanged: {
            if (root.epoch && (!snapshot || snapshot.sessionEpoch !== root.epoch))
                root.fail("connection")
        }
        onActionFinished: (owner, verb, ok) => {
            if (!ok || owner !== model || verb !== "activate" || root.phase !== "refocus" || root.activated)
                return root.fail("action")
            root.activated = true
        }
    }
    Shell.DockState {
        id: model
        host: model
        targetScreen: Quickshell.screens[0]
        theme: config
        dockPanel: panel
        taskMonitor: monitor
        legacyWindowState: null
        startHintTimer: Timer {}
        sheetVisible: false
        sheetItem: null
        actionRunning: false
        sharedAppLauncher: Launch.AppLauncher { visibleAppIds: monitor.appIds; dark: config.isDark }
        activeAppId: monitor.activeAppId
        // ScreenShell's live catalog binding; never inject a synthetic running row.
        readonly property var pinnedEntries: DockEntries.pinnedRows(theme.pinnedApps, runningIds,
            Artwork.AppIcons.entries, Artwork.AppIcons.exactEntries, exactAppIds)
        readonly property bool dockBlurAvailable: false
        readonly property color dockColor: theme.backdropColor(dockBlurAvailable, "dock")
        readonly property string homeAction: ""
        readonly property var sessionExtras: null
        function showNotice(message, action) { islandNotice = message }
    }
    Shell.DockScene {
        id: panel
        scene: model
        onKeyboardRequestedChanged: if (keyboardRequested) root.fail("keyboard")
        onKeyboardGrantedChanged: if (keyboardGranted) root.fail("keyboard")
    }
    Connections {
        target: model.appLauncher
        function onLaunchFailed() { root.fail("launch") }
        function onLaunchOutcomeUnknown() { root.fail("launch") }
        function onProfileLaunchAccepted(appId) {
            if (appId !== root.appId || root.phase !== "target" || root.accepted)
                return root.fail("acknowledgement")
            root.accepted = true
        }
    }

    function fail(reason) {
        if (phase === "failed" || phase === "done") return
        phase = "failed"
        // Only fixture-owned reason codes; never include a monitor or helper payload.
        console.error("MM_DOCK_FAIL", reason)
        Qt.quit()
    }
    function coldClick(pin) {
        const bus = Quickshell.env("DBUS_SESSION_BUS_ADDRESS")
        if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
            || Quickshell.env("WAYLAND_DISPLAY") !== Quickshell.env("MM_DOCK_DISPLAY")
            || !bus || !bus.startsWith("unix:") || Quickshell.env("MARSHMALLOW_STARTUP_APPS"))
            return fail("session")
        if (monitor.snapshot.backend !== "marshmallow" || !monitor.snapshot.sessionEpoch
            || !monitor.exactAppIds || !monitor.canActivate || pin.row.running
            || monitor.windows.some(w => w.appId === appId || w.appId === decoyId))
            return fail("cold")
        epoch = monitor.snapshot.sessionEpoch
        phase = "target"
        pin.click()
        const request = model.sharedAppLauncher.activeProfile
        if (!request || request.payload.dbus !== true || request.payload.op !== "launch-desktop"
            || request.payload.appId !== appId)
            return fail("dispatch")
        console.log("MM_DOCK_COLD")
    }
    function step() {
        if (!config.settingsLoaded || !monitor.ready || !panel.visible || !panel.bodyVisible) return
        if (!model.dockPinned || !config.recentAppsRecording || config.recentApps.length !== 1
            || config.recentApps[0] !== "org.example.Before")
            return fail("settings")
        const pin = panel.dockStops().find(item => item.objectName === "pinned-" + appId)
        if (!pin || !pin.visible || !pin.enabled || !pin.row.pinned) return
        if (phase === "cold") return coldClick(pin)

        const targets = monitor.windows.filter(w => w.appId === appId)
        const decoys = monitor.windows.filter(w => w.appId === decoyId)
        const target = targets[0], decoy = decoys[0]
        if (model.sharedAppLauncher.launchToken !== 1 || targets.length > 1 || decoys.length > 1
            || (targetWindow && (!target || target.id !== targetWindow))
            || (decoyWindow && (!decoy || decoy.id !== decoyWindow)))
            return fail("window")
        if (!target || target.title !== "Mallow Dock Target" || target.output !== model.targetScreen.name
            || target.minimized || pin.row.running !== appId || pin.windowCount !== 1) return
        if (phase === "target") {
            if (!accepted || !target.active || !pin.frontApp || model.pendingLaunch) return
            targetWindow = target.id
            phase = "decoy"
            Quickshell.execDetached(["/usr/bin/python3", "-B",
                Quickshell.env("HOME") + "/dock_activation_client.py", "--decoy"])
            return
        }
        if (!decoy || decoy.title !== "Mallow Dock Decoy" || decoy.output !== target.output || decoy.minimized) return
        if (phase === "decoy") {
            // Clicking a sole, already-active window may legitimately minimize it.
            if (target.active || pin.frontApp || !decoy.active) return
            decoyWindow = decoy.id
            phase = "refocus"
            pin.click()
            if (!monitor.pending || monitor.pendingOwner !== model || monitor.pendingVerb !== "activate")
                return fail("focus-request")
            console.log("MM_DOCK_SECOND")
            return
        }
        if (phase === "refocus" && activated && target.active && pin.frontApp && !decoy.active) {
            phase = "done"
            console.log("MM_DOCK_REFOCUSED")
            Qt.quit()
        }
    }
    Timer { interval: 25; repeat: true; running: root.phase !== "failed" && root.phase !== "done"; onTriggered: root.step() }
    Timer { interval: 16000; running: true; onTriggered: root.fail("timeout") }
}
