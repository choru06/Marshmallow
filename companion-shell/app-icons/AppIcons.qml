// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: icons
    property var originals: ({})
    property var overrides: ({})
    property var profiles: ({})
    property bool overrideRefreshPending: false
    property bool refreshPending: false
    readonly property var exactEntries: {
        const lookup = Object.create(null);
        for (const entry of DesktopEntries.applications.values) lookup[entry.id] = entry;
        return lookup;
    }
    readonly property var entries: {
        const lookup = Object.create(null);
        const identifiers = Object.create(null);
        const apps = DesktopEntries.applications.values;
        for (const entry of apps) {
            const key = entry.id.toLowerCase();
            lookup[key] = Object.prototype.hasOwnProperty.call(lookup, key) ? null : entry;
            identifiers[key] = true;
        }
        for (const entry of apps) {
            for (const alias of [entry.startupClass, entry.icon]) {
                if (!alias || alias.includes("/")) continue;
                const key = alias.toLowerCase();
                if (identifiers[key]) continue;
                if (!Object.prototype.hasOwnProperty.call(lookup, key)) lookup[key] = entry;
                else if (lookup[key] !== entry) lookup[key] = null;
            }
        }
        return lookup;
    }

    function source(entry: var, fallbackIcon: string, generic: string): string {
        const name = (entry && entry.icon) || fallbackIcon || generic;
        const appId = (entry && entry.id) || fallbackIcon || "";
        if (Object.prototype.hasOwnProperty.call(icons.overrides, appId)) return icons.overrides[appId];
        if (name.startsWith("/") || name.startsWith("file:///")) {
            if (Object.prototype.hasOwnProperty.call(icons.originals, name)) return icons.originals[name];
            return Quickshell.iconPath(generic, generic);
        }
        const key = name.replace(/\.(?:svgz?|png|xpm)$/i, "");
        if (!appId.toLowerCase().startsWith("org.kde.") && !appId.toLowerCase().startsWith("org.marshmallow.")
                && !name.startsWith("org.kde.")) {
            if (Object.prototype.hasOwnProperty.call(icons.originals, key))
                return icons.originals[key];
        }
        return Quickshell.iconPath(name, generic);
    }

    function windowSource(row: var): string {
        const identity = (row.appId || row.icon || "").replace(/\.desktop$/, "");
        if (Object.prototype.hasOwnProperty.call(icons.overrides, identity)) return icons.overrides[identity];
        return source(icons.exactEntries[identity] || icons.entries[identity.toLowerCase()],
                      row.icon || row.appId || "", "preferences-system-windows");
    }

    function refreshOverrides() {
        if (labScan.running) { overrideRefreshPending = true; return; }
        overrideRefreshPending = false;
        labScan.running = true;
    }
    Process {
        id: labScan
        command: ["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request", '{"op":"overrides"}']
        running: true
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const result = JSON.parse(text);
                    if (result.ok && result.icons && result.profiles) {
                        icons.overrides = result.icons;
                        icons.profiles = result.profiles;
                    }
                } catch (_) {}
            }
        }
        onExited: if (icons.overrideRefreshPending) Qt.callLater(icons.refreshOverrides)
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
            icons.refreshOverrides();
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
