// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "standalone/StandaloneLogic.js" as Standalone

// One bounded, session-local identification request for every output.
// No output configuration, focus or input changes are performed here.
QtObject {
    id: identify
    property var screens: []
    property bool allowed: false
    readonly property var rows: Standalone.displayIdentificationRows(screens)
    readonly property string topologyKey: JSON.stringify(rows)
    property string owner: ""
    property string snapshotKey: ""
    property var snapshotRows: []
    property var snapshotScreens: []
    property var ownerScreen: null
    readonly property bool active: allowed && owner !== "" && snapshotKey === topologyKey
        && sameScreens(snapshotScreens,screens)
    onScreensChanged: if (owner !== "" && !sameScreens(snapshotScreens,screens)) cancel()
    onTopologyKeyChanged: if (owner !== "") cancel()
    onAllowedChanged: if (!allowed && owner !== "") cancel()

    function sameScreens(before, after) {
        return before.length === after.length && before.every(screen => !!screen && after.includes(screen));
    }
    function begin(name, screen) {
        if (!allowed || !rows.some(row => row.name === name)) return false;
        const candidate = screens.find(item => item && item.name === name);
        if (!candidate || (screen !== undefined && candidate !== screen)) return false;
        snapshotRows = rows.slice();
        snapshotKey = topologyKey;
        snapshotScreens = screens.slice();
        ownerScreen = candidate;
        owner = name;
        if (!active) { cancel(); return false; }
        expiry.restart();
        return true;
    }
    function cancel(name, screen) {
        if (owner === "" || (name !== undefined && name !== owner)
                || (screen !== undefined && screen !== ownerScreen)) return false;
        owner = "";
        ownerScreen = null;
        snapshotRows = [];
        snapshotKey = "";
        snapshotScreens = [];
        expiry.stop();
        return true;
    }
    function rowFor(name) {
        return active ? snapshotRows.find(row => row.name === name) || null : null;
    }
    property Timer expiry: Timer {
        interval: 5000
        repeat: false
        onTriggered: identify.cancel()
    }
}
