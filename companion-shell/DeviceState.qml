// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// One device snapshot and polling loop for the entire shell. Screens subscribe
// while their controls are visible; writes invalidate older reads on all outputs.
Scope {
    id: state
    property string helper: Quickshell.shellPath("bridge.py")
    property var value: null
    property bool stale: false
    property string message: ""
    property var viewers: []
    readonly property bool detailed: viewers.length > 0
    readonly property bool mutationBusy: mutationToken !== 0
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
            viewers = viewers.concat([owner]);
            refresh(true);
        } else if (!visible && at >= 0) {
            viewers = viewers.filter(viewer => viewer !== owner);
        }
    }
    function forget(owner) {
        watch(owner, false);
        // Removing an output also destroys its Process. Release its write lease
        // so the other outputs can continue to refresh and change devices.
        if (mutationOwner === owner) finishMutation(mutationToken, null);
    }
    function object(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
    }
    function validSnapshot(snapshot, full) {
        if (!object(snapshot)) return false;
        const flag = item => item === null || (object(item) && typeof item.enabled === "boolean");
        if (!flag(snapshot.wifi) || !flag(snapshot.dnd)) return false;
        if (snapshot.wifi !== null && typeof snapshot.wifi.name !== "string") return false;
        if (!full) return true;
        if (!flag(snapshot.bluetooth) || typeof snapshot.notifier !== "string") return false;
        if (snapshot.brightness !== null && (typeof snapshot.brightness !== "number"
                || !Number.isFinite(snapshot.brightness) || snapshot.brightness < 0 || snapshot.brightness > 100)) return false;
        return snapshot.sound === null || (object(snapshot.sound)
            && typeof snapshot.sound.value === "number" && Number.isFinite(snapshot.sound.value)
            && snapshot.sound.value >= 0 && typeof snapshot.sound.muted === "boolean");
    }
    function accept(snapshot, full) {
        const next = full ? snapshot : Object.assign({}, value || {}, {wifi: snapshot.wifi, dnd: snapshot.dnd});
        if (JSON.stringify(next) !== JSON.stringify(value)) value = next;
        stale = false;
        message = "";
    }
    function failed() {
        // A transient helper failure must not erase all sliders and switches.
        stale = true;
        message = "기기 상태를 새로 읽지 못했습니다. 잠시 뒤 다시 시도합니다.";
    }
    function refresh(full) {
        const needFull = full === true || value === null || stale;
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
        reader.start(["python3", helper, reader.full ? "status" : "glance"]);
    }
    function finishRead(ticket, result) {
        if (activeRead !== ticket || ticket === 0) return;
        if (reader.generation === revision && !mutationBusy) {
            if (object(result) && result.ok === true
                    && validSnapshot(result.value, reader.full)) accept(result.value, reader.full);
            else failed();
        }
        activeRead = 0;
        Qt.callLater(pump);
    }
    function beginMutation(owner) {
        if (mutationBusy) return 0;
        ++revision;
        mutationOwner = owner;
        mutationToken = ++serial;
        return mutationToken;
    }
    function finishMutation(token, result) {
        if (!token || token !== mutationToken) return;
        const valid = object(result) && result.ok === true && validSnapshot(result.value, true);
        if (valid) {
            accept(result.value, true);
            // Device actions already return a full snapshot, satisfying any
            // refresh queued while a control was being changed.
            pending = false;
            pendingFull = false;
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
        triggeredOnStart: true
        onTriggered: state.refresh(state.detailed)
    }
}
