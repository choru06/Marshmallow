// SPDX-License-Identifier: Apache-2.0
import QtQml
import Quickshell

QtObject {
    required property ShellScreen screen
    readonly property bool fullscreen: expanded && ActiveWindowMonitor.fullscreen
    readonly property bool expanded: {
        if (!screen || !ActiveWindowMonitor.expanded)
            return false
        const rect = ActiveWindowMonitor.activeScreen
        return rect.width > 0 && rect.x === screen.x && rect.y === screen.y
            && rect.width === screen.width && rect.height === screen.height
    }
}
