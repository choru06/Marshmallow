// SPDX-License-Identifier: MIT
// One production drawer tile launches the service. The real pin then has to
// focus the SAME live window after a second exposed client has displaced it.
import QtQuick
import Quickshell
import "." as Shell
import "app-icons" as Artwork
import "app-launch" as Launch
import "standalone" as Standalone
import "DockEntries.js" as DockEntries

ShellRoot {
    id: root
    readonly property string appId: "org.example.MallowDock"
    readonly property string decoyId: "org.example.MallowDecoy"
    property string phase: "cold"
    property int epoch: 0
    property string target: ""
    property string decoy: ""
    property bool accepted: false
    property bool acknowledged: false

    Shell.Config { id: config }
    Standalone.StandaloneWindowMonitor {
        id: monitor
        onSnapshotChanged: {
            if (root.epoch && (!snapshot || snapshot.sessionEpoch !== root.epoch))
                root.fail()
        }
        onActionFinished: (owner, verb, ok) => {
            const expected = root.phase === "refocus" ? "activate"
                : ["close-decoy", "close-target"].includes(root.phase) ? "close" : ""
            if (!ok || owner !== model || verb !== expected || root.acknowledged)
                return root.fail()
            root.acknowledged = true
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
        page: "apps"
        initialQuery: "Mallow Dock Target"
        sheetVisible: page !== ""
        sheetItem: drawer.item
        actionRunning: false
        sharedAppLauncher: Launch.AppLauncher {
            visibleAppIds: monitor.appIds
            exactAppIds: monitor.exactAppIds
            dark: config.isDark
        }
        activeAppId: monitor.activeAppId
        readonly property var pinnedEntries: DockEntries.pinnedRows(theme.pinnedApps, runningIds,
            Artwork.AppIcons.entries, Artwork.AppIcons.exactEntries, exactAppIds)
        readonly property bool dockBlurAvailable: false
        readonly property color dockColor: theme.backdropColor(dockBlurAvailable, "dock")
        readonly property string homeAction: ""
        readonly property var sessionExtras: null
        function showNotice(message, action) { islandNotice = message }
    }
    Shell.DockScene { id: panel; scene: model }
    Window {
        visible: drawer.active
        width: 800; height: 800
        Loader {
            id: drawer
            anchors.fill: parent
            sourceComponent: Shell.Launcher { stateModel: model }
        }
    }
    Connections {
        target: model.appLauncher
        function onLaunchFailed() { root.fail() }
        function onLaunchOutcomeUnknown() { root.fail() }
        function onProfileLaunchAccepted(appId) {
            if (appId !== root.appId || root.phase !== "target" || root.accepted || drawer.item)
                return root.fail()
            root.accepted = true
        }
    }
    function fail() {
        if (phase === "failed" || phase === "done") return
        phase = "failed"
        console.error("MM_CANDIDATE_FAIL")
        Qt.quit()
    }
    function findTile(item, name) {
        if (item.objectName === name) return item
        for (const child of item.children) {
            const found = findTile(child, name)
            if (found) return found
        }
        return null
    }
    function launch(pin) {
        if (!drawer.item) return
        const index = drawer.item.entries.findIndex(entry => entry.id === appId)
        if (index < 0) return
        const tile = findTile(drawer.item, "appTile-" + index)
        if (!tile || !tile.visible || !tile.enabled) return
        if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
            || Quickshell.env("WAYLAND_DISPLAY") !== "wayland-dock"
            || !Quickshell.env("DBUS_SESSION_BUS_ADDRESS").startsWith("unix:")
            || !model.dockPinned || config.recentAppsRecording || pin.row.running
            || monitor.snapshot.backend !== "marshmallow" || !monitor.snapshot.sessionEpoch
            || !monitor.exactAppIds || !monitor.canActivate || !monitor.canClose
            || monitor.windows.some(w => w.appId === appId || w.appId === decoyId))
            return fail()
        epoch = monitor.snapshot.sessionEpoch
        phase = "target"
        tile.click()
        const request = model.sharedAppLauncher.activeProfile
        if (model.page !== "" || !request || request.payload.dbus !== true
            || request.payload.op !== "launch-desktop" || request.payload.appId !== appId)
            return fail()
        drawer.active = false
        console.log("MM_CANDIDATE_MENU")
    }
    function closeClient(id, next) {
        phase = next
        acknowledged = false
        if (!monitor.windowAction("close", id, model)) fail()
    }
    function step() {
        if (!config.settingsLoaded || !monitor.ready || !panel.visible || !panel.bodyVisible) return
        const pin = panel.dockStops().find(item => item.objectName === "pinned-" + appId)
        if (!pin || !pin.visible || !pin.enabled || !pin.row.pinned) return
        if (phase === "cold") return launch(pin)
        const targets = monitor.windows.filter(w => w.appId === appId)
        const decoys = monitor.windows.filter(w => w.appId === decoyId)
        const first = targets[0], second = decoys[0]
        if (model.sharedAppLauncher.launchToken !== 1 || targets.length > 1 || decoys.length > 1
            || (target && first && first.id !== target) || (decoy && second && second.id !== decoy))
            return fail()
        if (phase === "close-target") {
            if (!acknowledged || first || second) return
            phase = "done"
            console.log("MM_CANDIDATE_CLOSED")
            Qt.quit()
            return
        }
        if (!first || first.title !== "Mallow Dock Target" || first.output !== model.targetScreen.name
            || first.minimized || pin.row.running !== appId || pin.windowCount !== 1) return
        if (phase === "close-decoy") {
            if (acknowledged && !second) closeClient(target, "close-target")
            return
        }
        if (phase === "target") {
            if (!accepted || !first.active || !pin.frontApp || model.pendingLaunch) return
            target = first.id
            phase = "decoy"
            Quickshell.execDetached(["/usr/bin/python3", "-B",
                Quickshell.env("HOME") + "/dock_activation_client.py", "--decoy"])
            return
        }
        if (!second || second.title !== "Mallow Dock Decoy" || second.output !== first.output
            || second.minimized) return
        if (phase === "decoy") {
            if (first.active || pin.frontApp || !second.active) return
            decoy = second.id
            phase = "refocus"
            pin.click()
            if (!monitor.pending || monitor.pendingOwner !== model || monitor.pendingVerb !== "activate")
                return fail()
            console.log("MM_CANDIDATE_DECOY")
        } else if (phase === "refocus" && acknowledged && first.active && pin.frontApp && !second.active) {
            console.log("MM_CANDIDATE_REFOCUSED")
            closeClient(decoy, "close-decoy")
        }
    }
    Timer { interval: 25; repeat: true; running: root.phase !== "failed" && root.phase !== "done"; onTriggered: root.step() }
    Timer { interval: 18000; running: true; onTriggered: root.fail() }
}
