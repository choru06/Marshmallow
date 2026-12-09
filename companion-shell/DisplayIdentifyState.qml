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
    // Publish one snapshot: labels, output identity and ownership must
    // never be assembled from separately observable property changes.
    property var request: null
    readonly property string owner: request ? request.name : ""
    readonly property var ownerScreen: request ? request.screen : null
    readonly property bool active: requestCurrent(request)
    readonly property var dispatchGate: ({busy:false,candidate:null})
    onScreensChanged: invalidate()
    onTopologyKeyChanged: invalidate()
    onAllowedChanged: invalidate()

    function sameScreens(before, after) {
        return before.length === after.length && before.every(screen => !!screen && after.includes(screen));
    }
    function requestCurrent(intent) {
        return !!intent && !intent.retired && allowed && intent.key === topologyKey
            && sameScreens(intent.screens,screens);
    }
    function invalidate() {
        const candidate = dispatchGate.candidate;
        if (candidate && !requestCurrent(candidate)) candidate.retired = true;
        if (request && !requestCurrent(request)) cancel();
    }
    function begin(name, screen) {
        if (dispatchGate.busy || !allowed || !rows.some(row => row.name === name)) return false;
        const candidate = screens.find(item => item && item.name === name);
        if (!candidate || (screen !== undefined && candidate !== screen)) return false;
        const intent = {name:name, screen:candidate, rows:rows.slice(), key:topologyKey,
            screens:screens.slice(), retired:false};
        dispatchGate.busy = true;
        dispatchGate.candidate = intent;
        try {
            request = intent;
            if (!requestCurrent(intent) || request !== intent) {
                if (request === intent) cancel();
                return false;
            }
            expiry.restart();
            if (!requestCurrent(intent) || request !== intent) {
                if (request === intent) cancel();
                else expiry.stop();
                return false;
            }
            return true;
        } finally {
            dispatchGate.candidate = null;
            dispatchGate.busy = false;
        }
    }
    function cancel(name, screen) {
        const intent = request;
        if (!intent || (name !== undefined && name !== intent.name)
                || (screen !== undefined && screen !== intent.screen)) return false;
        const wasBusy = dispatchGate.busy;
        dispatchGate.busy = true;
        try {
            if (dispatchGate.candidate === intent) intent.retired = true;
            request = null;
            expiry.stop();
            return true;
        } finally { dispatchGate.busy = wasBusy; }
    }
    function rowFor(name) {
        return active && request ? request.rows.find(row => row.name === name) || null : null;
    }
    property Timer expiry: Timer {
        interval: 5000
        repeat: false
        onTriggered: identify.cancel()
    }
}
