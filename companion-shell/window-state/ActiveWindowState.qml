// SPDX-License-Identifier: Apache-2.0
import QtQml
import Quickshell
import "WindowStateLogic.js" as Logic

QtObject {
    required property ShellScreen screen
    readonly property var appIds: ActiveWindowMonitor.appIds
    readonly property string activeAppId: ActiveWindowMonitor.activeAppId
    function activateApp(id) { return ActiveWindowMonitor.activateApp(id) }
    // Fallback only: the active task, when it fills exactly this screen.
    readonly property bool activeExpanded: {
        if (!screen || !ActiveWindowMonitor.expanded)
            return false
        const rect = ActiveWindowMonitor.activeScreen
        return rect.width > 0 && rect.x === screen.x && rect.y === screen.y
            && rect.width === screen.width && rect.height === screen.height
    }
    // KWin's per-output report: any visible window on this screen's current desktop.
    readonly property var report: Logic.screenState(
        {ready: KWinWindowFeed.ready, showingDesktop: KWinWindowFeed.showingDesktop, screens: KWinWindowFeed.screens},
        screen ? screen.name : "", {expanded: activeExpanded, fullscreen: ActiveWindowMonitor.fullscreen})
    readonly property bool expanded: report.expanded
    readonly property bool fullscreen: report.fullscreen
    // True when the state does not depend on which surface holds keyboard focus.
    readonly property bool focusIndependent: report.steady
    readonly property string source: report.source
}
