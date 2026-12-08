// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick
import Quickshell
import ".." as Shell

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
        // An explicit lab mutation should be reflected immediately. It also
        // covers any catalogue change already waiting for the debounce.
        overrideReload.stop();
        if (labScan.running) { overrideRefreshPending = true; return; }
        overrideRefreshPending = false;
        labScan.start(["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request", '{"op":"overrides"}']);
    }
    function queueCatalogRefresh() {
        refreshPending = true;
        reload.restart();
        overrideReload.restart();
    }
    function flushOriginals() {
        if (!refreshPending || scan.running) return;
        refreshPending = false;
        startOriginals();
    }
    function resumeOriginals() {
        if (refreshPending && !scan.running && !reload.running) reload.start();
    }
    function resumeOverrides() {
        if (overrideRefreshPending && !labScan.running) refreshOverrides();
    }
    function startOriginals() {
        scan.start(["python3", Quickshell.shellPath("app-icons/originals.py"), "--bridge-reply"]);
    }
    function mapValue(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }
    function acceptOriginals(result) {
        if (result.ok === true && mapValue(result.value)) originals = result.value;
    }
    function acceptOverrides(result) {
        if (result.ok === true && mapValue(result.icons) && mapValue(result.profiles)) {
            overrides = result.icons;
            profiles = result.profiles;
        }
    }
    // Share the existing EOF/exit/deadline transaction. A failed scan must
    // not publish partial output or erase the last confirmed catalogue.
    Shell.BridgeProcess {
        id: labScan
        objectName: "appIconOverrideScan"
        onFinished: result => {
            icons.acceptOverrides(result);
            if (icons.overrideRefreshPending) Qt.callLater(icons.resumeOverrides);
        }
    }
    Shell.BridgeProcess {
        id: scan
        objectName: "appIconOriginalScan"
        onFinished: result => {
            icons.acceptOriginals(result);
            if (icons.refreshPending) Qt.callLater(icons.resumeOriginals);
        }
    }
    Component.onCompleted: {
        startOriginals();
        refreshOverrides();
    }
    Connections {
        target: DesktopEntries
        function onApplicationsChanged() { icons.queueCatalogRefresh(); }
    }
    Timer {
        id: reload
        objectName: "appIconOriginalReload"
        interval: 180
        onTriggered: icons.flushOriginals()
    }
    Timer {
        id: overrideReload
        objectName: "appIconOverrideReload"
        interval: 180
        onTriggered: icons.refreshOverrides()
    }
}
