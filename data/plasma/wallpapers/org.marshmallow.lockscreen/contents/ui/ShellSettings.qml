// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Qt.labs.folderlistmodel

// Read-only view of the touch shell's weather scene choices in
// $XDG_CONFIG_HOME/marshmallow-touch.json. The wallpaper never writes that
// file, and the shell never writes Plasma's configuration: the scene keys are
// picked out, validated one by one and everything else in the file (memo,
// tasks, location) is dropped. A missing, unreadable, oversized or newer-schema
// file yields no values, and each absent key falls back to the plugin's own
// KConfig. The folder watcher sees the shell's atomic rename, so a change in
// the shell reaches the wallpaper without polling.
Item {
    id: shell
    visible: false
    // Off: no watcher and no values.
    property bool enabled: true
    readonly property bool watching: enabled && fileUrl.toString().startsWith("file:///")
    // The host passes $XDG_CONFIG_HOME/marshmallow-touch.json; empty disables.
    property url fileUrl: ""
    property int maxBytes: 512 * 1024
    readonly property int newestSchema: 5
    readonly property var scenes: ["live", "clear", "cloudy", "rain", "snow", "storm", "fog"]
    // {weatherSceneMode?, weatherAnimations?, weatherIntensity?, animationsEnabled?, reducedMotion?}
    property var values: ({})
    property int revision: 0
    readonly property string folderUrl: {
        const text = fileUrl.toString();
        return text.slice(0, text.lastIndexOf("/") + 1);
    }
    readonly property string fileName: {
        const text = fileUrl.toString();
        return decodeURIComponent(text.slice(text.lastIndexOf("/") + 1));
    }

    function has(name) { return Object.prototype.hasOwnProperty.call(values, name); }
    function value(name, fallback) { return has(name) ? values[name] : fallback; }
    function pick(data) {
        const result = {};
        if (!data || typeof data !== "object" || Array.isArray(data)) return result;
        const version = data.schemaVersion;
        if (version !== undefined && !(Number.isInteger(version) && version >= 0 && version <= newestSchema)) return result;
        if (scenes.indexOf(data.weatherSceneMode) >= 0) result.weatherSceneMode = data.weatherSceneMode;
        for (const name of ["weatherAnimations", "animationsEnabled", "reducedMotion"])
            if (typeof data[name] === "boolean") result[name] = data[name];
        const intensity = data.weatherIntensity;
        if (typeof intensity === "number" && Number.isFinite(intensity) && intensity >= 0 && intensity <= 100)
            result.weatherIntensity = intensity;
        return result;
    }
    function parse(text) {
        if (typeof text !== "string" || text.length === 0 || text.length > maxBytes) return {};
        try { return pick(JSON.parse(text)); } catch (_) { return {}; }
    }
    function read() {
        let next = {};
        if (watching && files.status === FolderListModel.Ready && files.count === 1) {
            const size = files.get(0, "fileSize");
            if (typeof size === "number" && size > 0 && size <= maxBytes) {
                // TextDocument reads a local file without XMLHttpRequest's
                // QML_XHR_ALLOW_FILE_READ opt-in; a fresh reader per change
                // avoids its same-URL cache.
                const reader = readerComponent.createObject(shell);
                if (reader) {
                    reader.textDocument.source = fileUrl;
                    next = parse(reader.text);
                    reader.destroy();
                }
            }
        }
        if (JSON.stringify(next) !== JSON.stringify(values)) values = next;
        revision++;
    }
    function scheduleRead() { Qt.callLater(shell.read); }

    Component {
        id: readerComponent
        TextEdit { visible: false; readOnly: true; textFormat: TextEdit.PlainText }
    }
    FolderListModel {
        id: files
        objectName: "shellSettingsWatcher"
        folder: shell.watching ? shell.folderUrl : ""
        nameFilters: [shell.fileName]
        showDirs: false
        showDotAndDotDot: false
        showHidden: true
        sortField: FolderListModel.Unsorted
        onStatusChanged: shell.scheduleRead()
        onCountChanged: shell.scheduleRead()
        onDataChanged: shell.scheduleRead()
    }
    onWatchingChanged: scheduleRead()
    onFileUrlChanged: scheduleRead()
}
