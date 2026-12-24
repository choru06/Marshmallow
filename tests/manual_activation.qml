// SPDX-License-Identifier: MIT
// Started by a generated login; none of the display or bus variables are set here.
import QtQuick
import Quickshell
import "." as Shell
import "app-launch" as Launch

ShellRoot {
    id: root
    readonly property string appId: Quickshell.env("MM_MANUAL_APP_ID")
    property bool dispatched: false

    Shell.Config { id: config }
    Shell.DockState {
        id: scene
        host: scene
        targetScreen: Quickshell.screens[0]
        theme: config
        dockPanel: null
        legacyWindowState: null
        startHintTimer: Timer {}
        sheetVisible: page !== ""
        sheetItem: drawer.item
        actionRunning: false
        sharedAppLauncher: Launch.AppLauncher {}
        page: "apps"
        function showNotice(message, action) { scene.islandNotice = message }
    }
    Window {
        visible: true
        width: 800; height: 800
        Loader {
            id: drawer
            anchors.fill: parent
            sourceComponent: Shell.Launcher { stateModel: scene }
        }
    }

    function fail(reason) {
        console.error("MM_MANUAL_FAIL", reason)
        Qt.quit()
    }
    function findTile(item, name) {
        if (item.objectName === name) return item
        for (const child of item.children) {
            const tile = findTile(child, name)
            if (tile) return tile
        }
        return null
    }
    Timer {
        interval: 25
        repeat: true
        running: !root.dispatched
        onTriggered: {
            if (!drawer.item || !config.settingsLoaded) return
            const index = drawer.item.entries.findIndex(app => app.id === root.appId)
            if (index < 0) return
            const tile = root.findTile(drawer.item, "appTile-" + index)
            if (!tile || !tile.visible || !tile.enabled) return
            const bus = Quickshell.env("DBUS_SESSION_BUS_ADDRESS")
            if (Qt.platform.pluginName !== "wayland" || Quickshell.env("DISPLAY")
                || Quickshell.env("WAYLAND_DISPLAY") !== Quickshell.env("MM_MANUAL_DISPLAY")
                || !bus || !bus.startsWith("unix:") || Quickshell.env("MARSHMALLOW_STARTUP_APPS"))
                return root.fail("unexpected session or startup mode")

            // Use the same production button action as keyboard activation.
            root.dispatched = true
            tile.click()
            const request = scene.sharedAppLauncher.activeProfile
            if (scene.page !== "" || !request || request.payload.dbus !== true
                || request.payload.op !== "launch-desktop" || request.payload.appId !== root.appId)
                return root.fail("tile did not dispatch the selected D-Bus request")
            drawer.active = false
            console.log("MM_MANUAL_DISPATCH")
        }
    }
    Connections {
        target: scene.appLauncher
        function onLaunchFailed(appId, name, message) { root.fail(message) }
        function onLaunchOutcomeUnknown(appId, name) { root.fail("unknown helper outcome") }
        function onProfileLaunchAccepted(appId) {
            if (!root.dispatched || appId !== root.appId || drawer.item
                || scene.sharedAppLauncher.launchToken !== 1)
                return root.fail("unexpected helper acknowledgement")
            console.log("MM_MANUAL_ACCEPTED")
            Qt.quit()
        }
    }
    Timer {
        interval: 10000
        running: true
        onTriggered: root.fail(root.dispatched ? "no helper reply" : "no menu tile")
    }
}
