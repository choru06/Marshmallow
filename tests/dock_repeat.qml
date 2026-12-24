// SPDX-License-Identifier: MIT
// Use the installed pin and menu delegates. The direct Exec client cannot map
// until every gesture has fired; a fast or slow login cannot change the race.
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
    readonly property string scenario: Quickshell.env("MM_DOCK_CASE")
    readonly property int expected: scenario === "explicit" || scenario === "retry" ? 2 : 1
    readonly property int intervalMs: Qt.styleHints.mouseDoubleClickInterval
    property string phase: "cold"
    property int epoch: 0
    property double firstAt: 0
    property double settledAt: 0
    property var clickedPin: null
    property int clicks: 0

    Shell.Config {
        id: config
        onRecentAppsChanged: if (root.epoch) root.fail("recents")
    }
    Standalone.StandaloneWindowMonitor {
        id: monitor
        onSnapshotChanged: {
            if (!root.epoch) return
            if (!snapshot || snapshot.sessionEpoch !== root.epoch) return root.fail("connection")
            // Do not miss a transient extra window between polling ticks.
            const count = snapshot.windows.filter(w => w.appId === root.appId).length
            if (count > root.expected) root.fail("duplicate")
            else if (count && root.phase !== "windows") root.fail("early")
        }
        onActionFinished: root.fail("unexpected-action")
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
        target: root.clickedPin
        function onClicked() { ++root.clicks }
    }
    Connections {
        target: model.appLauncher
        function onLaunchFailed() { root.fail("launch") }
        function onLaunchOutcomeUnknown() { root.fail("launch") }
        function onProfileLaunchAccepted() { root.fail("profile") }
    }

    function fail(reason) {
        if (phase === "failed" || phase === "done") return
        phase = "failed"
        // All callers supply only fixed fixture labels.
        console.error("MM_DOCK_REPEAT_FAIL", reason)
        Qt.quit()
    }
    function fire(pin) {
        if (phase === "failed") return
        const ordinary = scenario === "rapid" || scenario === "retry" ? 2 : 1
        if (clicks !== ordinary || pin.row.running || !pin.requestPending
            || model.sharedAppLauncher.launchToken || model.sharedAppLauncher.hasPendingProfile(appId))
            return fail("dispatch")
        phase = "windows"
        console.log("MM_DOCK_REPEAT_FIRED")
        Quickshell.execDetached(["/usr/bin/touch", Quickshell.env("HOME") + "/fired"])
    }
    function coldClick(pin) {
        const bus = Quickshell.env("DBUS_SESSION_BUS_ADDRESS")
        if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
            || Quickshell.env("WAYLAND_DISPLAY") !== Quickshell.env("MM_DOCK_DISPLAY")
            || !bus || !bus.startsWith("unix:") || Quickshell.env("MARSHMALLOW_STARTUP_APPS"))
            return fail("session")
        if (!["first", "rapid", "explicit", "retry"].includes(scenario) || intervalMs <= 0
            || monitor.snapshot.backend !== "marshmallow" || !monitor.snapshot.sessionEpoch
            || !monitor.exactAppIds || pin.row.running || monitor.windows.some(w => w.appId === appId))
            return fail("cold")
        epoch = monitor.snapshot.sessionEpoch
        phase = "repeat"
        clickedPin = pin
        firstAt = Date.now()
        pin.click()
        if (clicks !== 1 || !pin.requestPending) return fail("first")
        if (scenario === "first") return fire(pin)
        if (scenario === "retry") firstAt = Date.now()
    }
    function newWindowChoice(item) {
        if (item.objectName.startsWith("dockMenuChoice-") && item.modelData[0] === "new")
            return item
        for (const child of item.children) {
            const found = newWindowChoice(child)
            if (found) return found
        }
        return null
    }
    function repeatClick(pin) {
        if (pin.row.running || monitor.windows.some(w => w.appId === appId)) return fail("early")
        const elapsed = Date.now() - firstAt
        if (elapsed < intervalMs * (scenario === "retry" ? 1.25 : 0.25)) return
        // Never silently turn a rapid gesture into the after-expiry case.
        if (scenario !== "retry" && elapsed >= intervalMs) return fail("interval")
        if (scenario === "explicit") {
            if (phase === "repeat") {
                phase = "menu"
                pin.pressAndHold()
            }
            const choice = newWindowChoice(panel.bubbleItemForMask)
            if (!choice || !choice.visible || !choice.enabled) return
            choice.click()
            if (panel.bubbleMenu) return fail("menu")
        } else {
            clickedPin = pin
            pin.click()
        }
        fire(pin)
    }
    function step() {
        if (!config.settingsLoaded || !monitor.ready || !panel.visible || !panel.bodyVisible) return
        if (!model.dockPinned || !config.recentAppsRecording || config.recentApps.length !== 1
            || config.recentApps[0] !== "org.example.Before")
            return fail("settings")
        const pin = panel.dockStops().find(item => item.objectName === "pinned-" + appId)
        if (!pin || !pin.visible || !pin.enabled || !pin.row.pinned) return
        if (phase === "cold") return coldClick(pin)
        if (phase === "repeat" || phase === "menu") return repeatClick(pin)

        const targets = monitor.windows.filter(w => w.appId === appId)
        if (targets.length > expected || model.sharedAppLauncher.launchToken) return fail("duplicate")
        if (targets.length !== expected || pin.windowCount !== expected || pin.row.running !== appId
            || model.pendingLaunch || !pin.frontApp || targets.some(w => w.title !== "Mallow Dock Target"
                || w.output !== model.targetScreen.name || w.minimized)) {
            if (settledAt) fail("unstable")
            return
        }
        // Give slow clients two gesture intervals to finish mapping; the
        // outer test independently counts Exec calls even without a window.
        if (!settledAt) settledAt = Date.now()
        if (Date.now() - settledAt < 2 * intervalMs) return
        phase = "done"
        console.log("MM_DOCK_REPEAT_MAPPED")
        Qt.quit()
    }
    Timer { interval: 25; repeat: true; running: root.phase !== "failed" && root.phase !== "done"; onTriggered: root.step() }
    Timer { interval: 16000; running: true; onTriggered: root.fail("timeout") }
}
