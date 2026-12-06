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
    readonly property bool active: allowed && owner !== "" && snapshotKey === topologyKey
    onTopologyKeyChanged: if (owner !== "") cancel()
    onAllowedChanged: if (!allowed && owner !== "") cancel()

    function begin(name) {
        if (!allowed || !rows.some(row => row.name === name)) return false;
        snapshotRows = rows.slice();
        snapshotKey = topologyKey;
        owner = name;
        expiry.restart();
        return true;
    }
    function cancel(name) {
        if (owner === "" || (name !== undefined && name !== owner)) return false;
        owner = "";
        snapshotRows = [];
        snapshotKey = "";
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
