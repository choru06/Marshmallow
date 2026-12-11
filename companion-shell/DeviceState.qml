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
    // The standalone session reads without Python; Plasma keeps the helper.
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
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
            queueRead(true);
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
    // Serialize only the synchronous publication/retirement boundaries.
    // Distinct native services still own concurrent asynchronous leases.
    readonly property var mutationGate: ({busy:false,registering:null,finishing:0,draining:false,deferred:[]})
    readonly property bool mutationBusy: mutationToken !== 0 || Object.keys(scopedMutations).length > 0
    property int mutationToken: 0
    property int mutationRevision: 0
    property var mutationOwner: null
    property int revision: 0
    property int serial: 0
    property int activeRead: 0
    // A single notification publishes both the presence and scope of a
    // queued read. A full request must never be lost between two flag writes.
    property int queuedRead: 0 // 0 = none, 1 = glance, 2 = full
    readonly property bool pending: queuedRead !== 0
    readonly property bool pendingFull: queuedRead === 2
    readonly property var readGate: ({launching:false,finishing:false})
    function queueRead(full) {
        queuedRead = Math.max(queuedRead, full === true ? 2 : 1);
    }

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
        const registering = mutationGate.registering;
        if (registering && registering.owner === owner) registering.cancelled = true;
        watch(owner, false);
        // Removing an output also destroys its Process. Release its write lease
        // so the other outputs can continue to refresh and change devices.
        if (mutationOwner === owner) finishMutation(mutationToken, null);
        for (const key of Object.keys(scopedMutations)) {
            const lease = scopedMutations[key];
            if (lease && lease.owner === owner) finishMutation(lease.token, null);
        }
    }
    function object(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }
    // Rich Wi-Fi fields from bridge.py. Both are optional: older helpers and
    // native radio events only report enabled/name, so wifiState derives one.
    readonly property var wifiStates: ["connected", "connecting", "disconnected", "blocked"]
    readonly property var wifiConnectivity: ["full", "limited", "none", "unknown", "portal"]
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
        powerProfiles: item => Array.isArray(item) && new Set(item).size === item.length
            && item.every(profile => ["power-saver","balanced","performance"].includes(profile)),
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
        // Preserve every own key for validation. Assigning JSON's __proto__
        // to a normal object changes its prototype instead of adding a key.
        const result = Object.create(null);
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
    function validSnapshot(snapshot, full) {
        snapshot = plainSnapshot(snapshot);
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
        snapshot = plainSnapshot(snapshot);
        if (!object(snapshot)) return false;
        const keys = Object.keys(snapshot);
        return keys.length > 0 && keys.every(key => Object.prototype.hasOwnProperty.call(snapshotFields, key)
            && snapshotFields[key](snapshot[key]));
    }
    function accept(snapshot, full) {
        snapshot = plainSnapshot(snapshot);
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
        queueRead(needFull);
        pump();
    }
    function pump() {
        if (!queuedRead || mutationBusy || mutationGate.busy || activeRead !== 0 || reader.running
                || readGate.launching || readGate.finishing) return;
        readGate.launching = true;
        const full = queuedRead === 2, generation = revision, radios = liveRadios.slice();
        let ticket = 0, launched = false, rejected = false;
        try {
            // Consume this observation once. Reentrant refreshes publish a
            // new queuedRead value rather than modifying the consumed request.
            queuedRead = 0;
            reader.full = full;
            reader.generation = generation;
            ticket = ++serial;
            reader.ticket = ticket;
            activeRead = ticket;
            // A provider change or mutation during publication retires the
            // old read before it starts, even if the service is ready again.
            if (revision !== generation || mutationBusy || mutationGate.busy || activeRead !== ticket) return;
            const verb = full ? "status" : "glance";
            const command = standaloneMode && daemon !== "" ? [daemon, "--device-status", verb]
                : ["python3", helper, radios.length ? verb + "-live" : verb];
            launched = reader.start(command.concat(radios)) === true;
            rejected = !launched;
        } finally {
            if (!launched) {
                if (activeRead === ticket) activeRead = 0;
                // No tight retry loop if start rejects: the existing timer
                // or an explicit refresh will try again.
                queueRead(full || rejected);
                if (rejected) failed();
            }
            readGate.launching = false;
        }
    }
    function finishRead(ticket, result) {
        if (activeRead !== ticket || ticket === 0 || readGate.finishing) return;
        readGate.finishing = true;
        try {
            const generation = reader.generation;
            if (generation === revision && !mutationBusy && !mutationGate.busy) {
                if (object(result) && result.ok === true
                        && validSnapshot(result.value, reader.full)) {
                    const snapshot = result.value;
                    accept(reader.full ? snapshot : {wifi: snapshot.wifi, dnd: snapshot.dnd}, reader.full);
                    // Publishing the snapshot can reenter a write or provider
                    // change; only the still-current observation may clear stale.
                    if (generation === revision && !mutationBusy && !mutationGate.busy) {
                        stale = false;
                        message = "";
                    }
                } else failed();
            } else if (mutationGate.busy) queueRead(reader.full);
        } finally {
            activeRead = 0;
            readGate.finishing = false;
            Qt.callLater(pump);
        }
    }
    readonly property var scopedFields: ({
        audio: ["sound", "mic"],
        network: ["wifi"],
        bluetooth: ["bluetooth", "btDevices"],
        backlight: ["brightness", "brightnessControl"],
        "power-profiles": ["powerProfile", "powerProfiles"]
    })
    function liveMutation(token) {
        return token !== 0 && (token === mutationToken
            || Object.keys(scopedMutations).some(key => scopedMutations[key].token === token));
    }
    function canBeginScopedMutation(scope) {
        // This is also a QML UI binding predicate. Do not expose the
        // non-notifying synchronous gate through it; registerMutation checks it.
        return Object.prototype.hasOwnProperty.call(scopedFields, scope)
            && mutationToken === 0 && !Object.prototype.hasOwnProperty.call(scopedMutations, scope);
    }
    function beginScopedMutation(owner, scope) {
        if (!canBeginScopedMutation(scope)) return 0;
        return registerMutation(owner, scope);
    }
    function beginMutation(owner) {
        if (mutationGate.busy || mutationBusy) return 0;
        return registerMutation(owner, "");
    }
    function registerMutation(owner, scope) {
        const gate = mutationGate;
        if (gate.busy) return 0;
        const registration = {owner:owner,token:0,cancelled:false};
        gate.busy = true;
        gate.registering = registration;
        let token = 0;
        try {
            if (activeRead) queueRead(reader.full);
            const generation = revision + 1;
            revision = generation;
            token = ++serial;
            registration.token = token;
            if (!registration.cancelled) {
                if (scope) {
                    const next = Object.assign({}, scopedMutations);
                    next[scope] = {owner:owner,token:token};
                    scopedMutations = next;
                } else {
                    mutationRevision = generation;
                    mutationOwner = owner;
                    if (!registration.cancelled) mutationToken = token;
                }
            }
            // An output may disappear in any synchronous Changed handler.
            // It must not receive a token for a command that cannot run.
            if (registration.cancelled) {
                if (scope) {
                    if (scopedMutations[scope] && scopedMutations[scope].token === token) {
                        const next = Object.assign({}, scopedMutations);
                        delete next[scope];
                        scopedMutations = next;
                    }
                } else {
                    mutationOwner = null;
                    mutationToken = 0;
                }
                queueRead(true);
            }
        } finally {
            gate.registering = null;
            gate.busy = false;
        }
        drainMutationCompletions();
        if (registration.cancelled || !liveMutation(token)) {
            Qt.callLater(pump);
            return 0;
        }
        return token;
    }
    function finishScopedMutation(token, result) {
        const scope = Object.keys(scopedMutations).find(key => scopedMutations[key].token === token);
        if (!scope) return;
        const answered = object(result) && typeof result.ok === "boolean";
        const snapshot = answered ? plainSnapshot(result.value) : null;
        // A native completion cannot replace another service or consume a
        // queued full refresh. Reject the entire result on unexpected fields.
        if (validPartial(snapshot) && Object.keys(snapshot).every(key => scopedFields[scope].includes(key))) {
            if (value === null) { queueRead(true); }
            accept(snapshot, false);
            if (!result.ok && typeof result.message === "string") message = result.message;
            else if (!stale) message = "";
        } else {
            failed();
            queueRead(true);
        }
        const next = Object.assign({}, scopedMutations);
        delete next[scope];
        scopedMutations = next;
        Qt.callLater(pump);
    }
    function drainMutationCompletions() {
        const gate = mutationGate;
        if (gate.busy || gate.draining) return;
        gate.draining = true;
        try {
            while (gate.deferred.length) {
                const next = gate.deferred.shift();
                finishMutation(next.token,next.result);
            }
        } finally { gate.draining = false; }
    }
    function finishMutation(token, result) {
        if (!token) return;
        const gate = mutationGate;
        if (gate.registering && gate.registering.token === token) {
            // No caller has received this token yet, so it cannot own a
            // completion. Treat cancellation as retirement, never data.
            gate.registering.cancelled = true;
            return;
        }
        if (!liveMutation(token) || gate.finishing === token) return;
        if (gate.busy) {
            // Other service replies may arrive synchronously. Preserve the
            // first terminal observation without recursively retiring slots.
            if (!gate.deferred.some(row => row.token === token))
                gate.deferred.push({token:token,result:result});
            return;
        }
        gate.busy = true;
        gate.finishing = token;
        try { completeMutation(token,result); }
        finally {
            gate.finishing = 0;
            gate.busy = false;
        }
        drainMutationCompletions();
        Qt.callLater(pump);
    }
    function completeMutation(token, result) {
        if (token !== mutationToken) { finishScopedMutation(token, result); return; }
        const answered = object(result) && typeof result.ok === "boolean";
        if (answered && result.ok && validSnapshot(result.value, true)) {
            accept(result.value, true);
            stale = false;
            message = "";
            if (mutationRevision === revision) queuedRead = 0;
        } else if (answered && validPartial(result.value)) {
            if (value === null) {
                queueRead(true);
            }
            accept(result.value, false);
            if (!result.ok && typeof result.message === "string") message = result.message;
            else if (!stale) message = "";
        } else {
            failed();
            queueRead(true);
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
