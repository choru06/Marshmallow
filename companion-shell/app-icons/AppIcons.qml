// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: icons
    property var originals: ({})
    property bool refreshPending: false
    readonly property var entries: {
        const lookup = Object.create(null);
        const apps = DesktopEntries.applications.values;
        for (const entry of apps) lookup[entry.id.toLowerCase()] = entry;
        for (const entry of apps) {
            for (const alias of [entry.startupClass, entry.icon]) {
                if (alias && !alias.includes("/") && !lookup[alias.toLowerCase()])
                    lookup[alias.toLowerCase()] = entry;
            }
        }
        return lookup;
    }

    function source(entry: var, fallbackIcon: string, generic: string): string {
        const name = (entry && entry.icon) || fallbackIcon || generic;
        const appId = ((entry && entry.id) || fallbackIcon || "").toLowerCase();
        if (name.startsWith("/") || name.startsWith("file:///")) {
            if (Object.prototype.hasOwnProperty.call(icons.originals, name)) return icons.originals[name];
            return Quickshell.iconPath(generic, generic);
        }
        const key = name.replace(/\.(?:svgz?|png|xpm)$/i, "");
        if (!appId.startsWith("org.kde.") && !appId.startsWith("org.marshmallow.")
                && !name.startsWith("org.kde.")) {
            if (Object.prototype.hasOwnProperty.call(icons.originals, key))
                return icons.originals[key];
        }
        return Quickshell.iconPath(name, generic);
    }

    function windowSource(row: var): string {
        const identity = (row.appId || row.icon || "").replace(/\.desktop$/, "").toLowerCase();
        return source(icons.entries[identity], row.icon || row.appId || "", "preferences-system-windows");
    }

    Process {
        id: scan
        command: ["python3", Quickshell.shellPath("app-icons/originals.py")]
        running: true
        stdout: StdioCollector {
            onStreamFinished: {
                try { icons.originals = JSON.parse(text); }
                catch (_) { icons.originals = ({}); }
            }
        }
        onExited: if (icons.refreshPending) Qt.callLater(() => reload.restart())
    }
    Connections {
        target: DesktopEntries
        function onApplicationsChanged() {
            icons.refreshPending = true;
            reload.restart();
        }
    }
    Timer {
        id: reload
        interval: 180
        onTriggered: {
            if (scan.running) return;
            icons.refreshPending = false;
            scan.running = true;
        }
    }
}
