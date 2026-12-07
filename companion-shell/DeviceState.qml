// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "SystemMetricFeed.js" as MetricFeed

// One device snapshot and polling loop for the entire shell. Screens subscribe
// while their controls are visible; writes invalidate older reads on all outputs.
Scope {
    id: state
    property string helper: Quickshell.shellPath("bridge.py")
    property var value: null
    property var eventFields: ({})
    property bool standaloneMode: false
    readonly property var systemMetrics: MetricFeed.selectReading(eventFields, value && value.systemMetrics)
    readonly property var displayValue: {
        if (value === null && Object.keys(eventFields).length === 0) return null;
        const merged = Object.assign({}, value || {}, eventFields);
        if (systemMetrics !== null || Object.prototype.hasOwnProperty.call(merged, "systemMetrics"))
            merged.systemMetrics = systemMetrics;
        // Battery readings belong to the live BlueZ device record, not to a
        // cached list returned by an earlier connect/disconnect action.
        if (!Object.prototype.hasOwnProperty.call(eventFields, "btDevices") && Array.isArray(merged.btDevices)) {
            merged.btDevices = merged.btDevices.map(row => {
                if (!object(row) || !Object.prototype.hasOwnProperty.call(row, "batteryPercent")) return row;
                const copy = Object.assign({}, row);
                delete copy.batteryPercent;
                return copy;
            });
        }
        // Power profile support is live-only; a completed write cannot keep
        // controls visible after the daemon or profile service disappears.
        if (!Object.prototype.hasOwnProperty.call(eventFields, "powerProfiles")) {
            delete merged.powerProfiles; delete merged.powerProfile;
        }
        // Session authorization observations are live-only too.
        if (!Object.prototype.hasOwnProperty.call(eventFields, "powerCapabilities"))
            delete merged.powerCapabilities;
        return merged;
    }
    // Device metrics and volume change more often than provider availability.
    // Only rebuild the skip-list when ownership of a relevant field changes.
    readonly property bool liveWifi: Object.prototype.hasOwnProperty.call(eventFields, "wifi")
    readonly property bool liveBluetooth: Object.prototype.hasOwnProperty.call(eventFields, "bluetooth")
    readonly property bool liveSound: Object.prototype.hasOwnProperty.call(eventFields, "sound")
    readonly property var liveRadios: {
        const result = [];
        if (liveWifi) result.push("wifi");
        if (liveBluetooth) result.push("bluetooth");
        if (liveSound) result.push("sound");
        return result;
    }
    property var previousLiveRadios: []
    onLiveRadiosChanged: {
        const lost = previousLiveRadios.some(key => !liveRadios.includes(key));
        previousLiveRadios = liveRadios.slice();
        if (lost) {
            // An in-flight reduced read cannot satisfy a full fallback read.
            revision++;
            pending = true;
            pendingFull = true;
            Qt.callLater(pump);
        }
    }
    property bool stale: false
    property string message: ""
    // Shared feedback for native profile writes, including across outputs.
    property string powerProfileMessage: ""
    property var viewers: []
    readonly property bool detailed: viewers.length > 0
    // Full CLI snapshots retain an exclusive lease. Native results contain
    // only one service's fields and may overlap other native services.
    property var scopedMutations: ({})
    readonly property bool mutationBusy: mutationToken !== 0 || Object.keys(scopedMutations).length > 0
    property int mutationToken: 0
    property var mutationOwner: null
    property int revision: 0
    property int serial: 0
    property int activeRead: 0
    property bool pending: false
    property bool pendingFull: false

    function watch(owner, visible) {
        const at = viewers.indexOf(owner);
        if (visible && at < 0) {
            const alreadyDetailed = detailed;
            viewers = viewers.concat([owner]);
            // A second output shares the already active detailed feed.
            // Reopening after the last viewer leaves still requests fresh data.
            if (!alreadyDetailed || stale || value === null) refresh(true);
        } else if (!visible && at >= 0) {
            viewers = viewers.filter(viewer => viewer !== owner);
        }
    }
    function forget(owner) {
        watch(owner, false);
        // Removing an output also destroys its Process. Release its write lease
        // so the other outputs can continue to refresh and change devices.
        if (mutationOwner === owner) finishMutation(mutationToken, null);
        for (const key of Object.keys(scopedMutations)) {
            const lease = scopedMutations[key];
            if (lease.owner === owner) finishMutation(lease.token, null);
        }
    }
    function object(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }
    // Rich Wi-Fi fields from bridge.py. Both are optional: older helpers and
    // native radio events only report enabled/name, so wifiState derives one.
    readonly property var wifiStates: ["connected", "connecting", "disconnected", "blocked"]
    readonly property var wifiConnectivity: ["full", "limited", "none", "unknown"]
    function wifiStateOf(item) {
        if (!object(item)) return "";
        if (item.blocked === true || item.state === "blocked") return "blocked";
        if (wifiStates.includes(item.state)) return item.state;
        return item.enabled === true && item.name !== "" ? "connected" : "disconnected";
    }
    readonly property string wifiState: wifiStateOf(displayValue ? displayValue.wifi : null)
    readonly property string wifiConnectivityState: displayValue && object(displayValue.wifi)
        && wifiConnectivity.includes(displayValue.wifi.connectivity) ? displayValue.wifi.connectivity : ""
    readonly property var onDemandFields: ["mic", "sinks", "defaultSink", "wifiList", "btDevices"]
    readonly property var snapshotFields: ({
        systemMetrics: item => MetricFeed.validReading(item),
        powerProfile: item => ["power-saver","balanced","performance"].includes(item),
        powerProfiles: item => Array.isArray(item) && item.every(profile => ["power-saver","balanced","performance"].includes(profile)),
        wifi: item => item === null || (object(item) && typeof item.enabled === "boolean"
            && typeof item.name === "string" && (item.blocked === undefined || typeof item.blocked === "boolean")
            && (item.state === undefined || wifiStates.includes(item.state))
            && (item.connectivity === undefined || wifiConnectivity.includes(item.connectivity))),
        wifiList: item => Array.isArray(item) && item.every(profile => object(profile)
            && typeof profile.name === "string" && profile.name.length > 0 && typeof profile.active === "boolean"
            && (profile.disconnectId === undefined || (profile.active === true && typeof profile.disconnectId === "string"
                && /^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}@[1-9][0-9]{0,19}$/.test(profile.disconnectId)))),
        dnd: item => item === null || (object(item) && typeof item.enabled === "boolean"),
        bluetooth: item => item === null || (object(item) && typeof item.enabled === "boolean"),
        btDevices: item => Array.isArray(item) && item.every(device => object(device)
            && typeof device.address === "string" && /^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$/.test(device.address)
            && typeof device.name === "string" && typeof device.connected === "boolean"),
        notifier: item => typeof item === "string",
        brightness: item => item === null || (Number.isFinite(item) && item >= 0 && item <= 100),
        brightnessControl: item => typeof item === "boolean",
        powerCapabilities: item => object(item) && ["available", "suspend", "reboot", "powerOff"].every(key => typeof item[key] === "boolean"),
        serviceDiagnostics: item => object(item) && typeof item.available === "boolean" && object(item.services)
            && ["notifications", "statusNotifierWatcher", "impanel", "fcitx5"].every(key => ["owned", "unowned", "unavailable"].includes(item.services[key])),
        sound: item => item === null || (object(item) && Number.isFinite(item.value)
            && item.value >= 0 && typeof item.muted === "boolean"),
        mic: item => object(item) && typeof item.available === "boolean" && typeof item.muted === "boolean"
            && (item.value === undefined || (item.available && Number.isFinite(item.value) && item.value >= 0)),
        sinks: item => Array.isArray(item) && item.every(sink => object(sink)
            && Number.isInteger(sink.id) && sink.id > 0 && typeof sink.name === "string"),
        defaultSink: item => item === null || (Number.isInteger(item) && item > 0)
    })
    function plainSnapshot(snapshot) {
        if (!object(snapshot)) return snapshot;
        const result = {};
        for (const key of Object.keys(snapshot)) {
            const item = snapshot[key];
            if (item === undefined) result[key] = undefined;
            else {
                try { result[key] = JSON.parse(JSON.stringify(item)); }
                catch (_) { result[key] = undefined; }
            }
        }
        return result;
    }
    // Public validators also accept QVariant wrappers. Internal reply paths
    // normalize once and validate/publish that same detached snapshot.
    function validSnapshot(snapshot, full) {
        return validPlainSnapshot(plainSnapshot(snapshot), full);
    }
    function validPlainSnapshot(snapshot, full) {
        if (!object(snapshot)) return false;
        const required = full ? ["wifi", "dnd", "bluetooth", "notifier", "brightness", "sound"] : ["wifi", "dnd"];
        const owns = key => Object.prototype.hasOwnProperty.call(snapshot, key);
        if (!required.every(key => owns(key) && snapshotFields[key](snapshot[key]))) return false;
        // A complete reply may omit on-demand fields, but an explicit null or
        // malformed value is not an omission. Reject unknown fields as well.
        return !full || Object.keys(snapshot).every(key =>
            Object.prototype.hasOwnProperty.call(snapshotFields, key) && snapshotFields[key](snapshot[key]));
    }
    function validPartial(snapshot) {
        return validPlainPartial(plainSnapshot(snapshot));
    }
    function validPlainPartial(snapshot) {
        if (!object(snapshot)) return false;
        const keys = Object.keys(snapshot);
        return keys.length > 0 && keys.every(key => Object.prototype.hasOwnProperty.call(snapshotFields, key)
            && snapshotFields[key](snapshot[key]));
    }
    function accept(snapshot, full) {
        acceptPlainSnapshot(plainSnapshot(snapshot), full);
    }
    function acceptPlainSnapshot(snapshot, full) {
        const next = Object.assign({}, full ? {} : value || {});
        // Keep forward compatibility without copying unexpected helper keys
        // (including __proto__) into the shared state.
        for (const key of Object.keys(snapshotFields)) {
            if (Object.prototype.hasOwnProperty.call(snapshot, key)) next[key] = snapshot[key];
        }
        // Periodic status omits on-demand fields. Keep them available while a
        // drawer is open and on the next open while its refresh is in flight.
        if (full && value) {
            for (const key of onDemandFields) {
                if (next[key] === undefined && value[key] !== undefined) next[key] = value[key];
            }
        }
        if (JSON.stringify(next) !== JSON.stringify(value)) value = next;
    }
    function failed() {
        // A transient helper failure must not erase all sliders and switches.
        stale = true;
        message = "기기 상태를 새로 읽지 못했습니다. 잠시 뒤 다시 시도합니다.";
    }
    function refresh(full) {
        const needFull = full === true || value === null || stale;
        // Native notification and Wi-Fi events already own idle glance fields.
        if (standaloneMode && !needFull && liveWifi && !pending && !activeRead && !mutationBusy) return;
        // A current full read also satisfies another screen opening its controls.
        // A glance cannot satisfy that request, so remember the full follow-up.
        if (activeRead && reader.generation === revision && !mutationBusy
                && (reader.full || !needFull)) return;
        pending = true;
        pendingFull = pendingFull || needFull;
        pump();
    }
    function pump() {
        if (!pending || mutationBusy || activeRead !== 0 || reader.running) return;
        reader.full = pendingFull;
        reader.generation = revision;
        reader.ticket = ++serial;
        activeRead = reader.ticket;
        pending = false;
        pendingFull = false;
        const verb = reader.full ? "status" : "glance";
        // Live fields are overlaid independently, not written into an in-flight mutation.
        reader.start(["python3", helper, liveRadios.length ? verb + "-live" : verb].concat(liveRadios));
    }
    function finishRead(ticket, result) {
        if (activeRead !== ticket || ticket === 0) return;
        if (reader.generation === revision && !mutationBusy) {
            const snapshot = object(result) && result.ok === true ? plainSnapshot(result.value) : null;
            if (validPlainSnapshot(snapshot, reader.full)) {
                acceptPlainSnapshot(reader.full ? snapshot : {wifi: snapshot.wifi, dnd: snapshot.dnd}, reader.full);
                stale = false;
                message = "";
            } else failed();
        }
        activeRead = 0;
        Qt.callLater(pump);
    }
    readonly property var scopedFields: ({
        audio: ["sound", "mic"],
        network: ["wifi"],
        bluetooth: ["bluetooth", "btDevices"],
        backlight: ["brightness", "brightnessControl"],
        "power-profiles": ["powerProfile", "powerProfiles"]
    })
    function canBeginScopedMutation(scope) {
        return Object.prototype.hasOwnProperty.call(scopedFields, scope)
            && mutationToken === 0 && !Object.prototype.hasOwnProperty.call(scopedMutations, scope);
    }
    function beginScopedMutation(owner, scope) {
        if (!canBeginScopedMutation(scope)) return 0;
        if (activeRead) {
            pending = true;
            pendingFull = pendingFull || reader.full;
        }
        ++revision;
        const token = ++serial;
        const next = Object.assign({}, scopedMutations);
        next[scope] = {owner: owner, token: token};
        scopedMutations = next;
        return token;
    }
    function finishScopedMutation(token, result) {
        const scope = Object.keys(scopedMutations).find(key => scopedMutations[key].token === token);
        if (!scope) return;
        const answered = object(result) && typeof result.ok === "boolean";
        const snapshot = answered ? plainSnapshot(result.value) : null;
        // A native completion cannot replace another service or consume a
        // queued full refresh. Reject the entire result on unexpected fields.
        if (validPlainPartial(snapshot) && Object.keys(snapshot).every(key => scopedFields[scope].includes(key))) {
            if (value === null) { pending = true; pendingFull = true; }
            acceptPlainSnapshot(snapshot, false);
            if (!result.ok && typeof result.message === "string") message = result.message;
            else if (!stale) message = "";
        } else {
            failed();
            pending = true;
            pendingFull = true;
        }
        const next = Object.assign({}, scopedMutations);
        delete next[scope];
        scopedMutations = next;
        Qt.callLater(pump);
    }
    function beginMutation(owner) {
        if (mutationBusy) return 0;
        if (activeRead) {
            pending = true;
            pendingFull = pendingFull || reader.full;
        }
        ++revision;
        mutationOwner = owner;
        mutationToken = ++serial;
        return mutationToken;
    }
    function finishMutation(token, result) {
        if (!token) return;
        if (token !== mutationToken) { finishScopedMutation(token, result); return; }
        const answered = object(result) && typeof result.ok === "boolean";
        const snapshot = answered ? plainSnapshot(result.value) : null;
        if (answered && result.ok && validPlainSnapshot(snapshot, true)) {
            acceptPlainSnapshot(snapshot, true);
            stale = false;
            message = "";
            pending = false;
            pendingFull = false;
        } else if (answered && validPlainPartial(snapshot)) {
            if (value === null) {
                pending = true;
                pendingFull = true;
            }
            acceptPlainSnapshot(snapshot, false);
            if (!result.ok && typeof result.message === "string") message = result.message;
            else if (!stale) message = "";
        } else {
            failed();
            pending = true;
            pendingFull = true;
        }
        mutationOwner = null;
        mutationToken = 0;
        Qt.callLater(pump);
    }

    BridgeProcess {
        id: reader
        objectName: "deviceReader"
        property bool full: true
        property int generation: 0
        property int ticket: 0
        onFinished: result => state.finishRead(ticket, result)
    }
    Timer {
        // Sound is read live from PipeWire (VolumeState); this snapshot covers the
        // radios, brightness and do-not-disturb, so it can be read less often.
        interval: state.detailed ? 8000 : 60000
        running: true
        repeat: true
        onTriggered: state.refresh(state.detailed)
    }
    // Initial device data must not depend on an animation-timer frame.
    // The first detailed viewer still requests a full read via watch().
    Component.onCompleted: refresh(false)
}
