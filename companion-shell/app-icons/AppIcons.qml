// SPDX-License-Identifier: MIT
pragma Singleton
import QtQuick
import Quickshell
import ".." as Shell
import "IconPolicy.js" as Policy

Scope {
    id: icons
    property var originals: ({})
    property var overrides: ({})
    property var profiles: ({})
    // null: pending or unavailable. An empty successful snapshot is distinct.
    property var desktopSources: null
    property string iconMode: "custom"
    property string selectedPack: ""
    property bool overlayCustom: false
    property var installedThemes: []
    property string loadedPack: ""
    property string requestedPack: ""
    property var packIcons: ({})
    property string packState: "idle"
    property bool packQueued: false
    readonly property var activePackIcons: iconMode === "pack" && loadedPack === selectedPack ? packIcons : ({})
    onIconModeChanged: queuePackRefresh()
    onSelectedPackChanged: queuePackRefresh()
    function queuePackRefresh() {
        if (!packReload) return;
        if (iconMode !== "pack" || !selectedPack) {
            packReload.stop();
            packQueued = false;
            packState = "idle";
            return;
        }
        packState = "loading";
        packReload.restart();
    }
    function refreshPack() {
        if (iconMode !== "pack" || !selectedPack) return;
        if (packScan.running) { packQueued = true; return; }
        packQueued = false;
        requestedPack = selectedPack;
        packState = "loading";
        if (!packScan.start(["python3", Quickshell.shellPath("app-icons/originals.py"), "--bridge-pack", requestedPack]))
            packState = "error";
    }
    function acceptPack(result, requested) {
        // Never show a late reply from a different selection.
        if (iconMode !== "pack" || selectedPack !== requested) return;
        if (result.ok === true && result.theme === requested && Policy.validPack(result.value)) {
            packIcons = result.value;
            loadedPack = requested;
            packState = "ready";
        } else if (result.error === "unavailable" && result.theme === requested) {
            if (loadedPack === requested) { loadedPack = ""; packIcons = ({}); }
            packState = "unavailable";
        } else {
            packState = "error";
        }
    }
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
        const result = Policy.resolve(entry, fallbackIcon, generic, icons.iconMode,
            icons.originals, icons.overrides, icons.activePackIcons, icons.overlayCustom);
        return result.file || Quickshell.iconPath(result.name, generic);
    }

    function windowSource(row: var): string {
        const identity = (row.appId || row.icon || "").replace(/\.desktop$/, "");
        const override = Policy.overrideFor(icons.iconMode, icons.overrides, identity, icons.overlayCustom);
        if (override) return override;
        return source(icons.exactEntries[identity] || icons.entries[identity.toLowerCase()],
                      row.icon || row.appId || "", "preferences-system-windows");
    }

    function refreshOverrides() {
        // An explicit lab mutation should be reflected immediately. It also
        // covers any catalogue change already waiting for the debounce.
        overrideReload.stop();
        if (labScan.running) { overrideRefreshPending = true; return; }
        overrideRefreshPending = false;
        // Opt in to the Lab catalogue, not the daemon's icon-only fast path.
        labScan.start(["python3", Quickshell.shellPath("../apps/lab/cli.py"), "--request",
            '{"op":"overrides","includeDesktopSources":true}']);
    }
    function requestDesktopSources() {
        if (!labScan.running && !overrideReload.running && !overrideRefreshPending) refreshOverrides();
    }
    function queueCatalogRefresh() {
        desktopSources = null;
        refreshPending = true;
        reload.restart();
        overrideReload.restart();
        queuePackRefresh();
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
        scan.start(["python3", Quickshell.shellPath("app-icons/originals.py"), "--bridge-catalogue"]);
    }
    function mapValue(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }
    function acceptOriginals(result) {
        if (result.ok === true && mapValue(result.value)) {
            originals = result.value;
            if (Array.isArray(result.themes) && result.themes.length <= 128
                    && result.themes.every(name => typeof name === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(name)))
                installedThemes = result.themes;
        }
    }
    function acceptOverrides(result) {
        if (result.ok === true && mapValue(result.icons) && mapValue(result.profiles)) {
            overrides = result.icons;
            profiles = result.profiles;
            // A catalogue change can arrive either during the debounce or
            // while an earlier helper is still running. Skip its old snapshot.
            if (!overrideReload.running && !overrideRefreshPending && mapValue(result.desktopSources))
                desktopSources = result.desktopSources;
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
    Shell.BridgeProcess {
        id: packScan
        objectName: "appIconPackScan"
        onFinished: result => {
            icons.acceptPack(result, icons.requestedPack);
            if (icons.packQueued) Qt.callLater(icons.refreshPack);
        }
    }
    Timer {
        id: packReload
        objectName: "appIconPackReload"
        interval: 180
        onTriggered: icons.refreshPack()
    }
    Component.onCompleted: {
        queuePackRefresh();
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
