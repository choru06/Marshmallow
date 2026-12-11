// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import ".."

// Shared by every output. No input hooks, wall-clock polling, sleep request,
// delayed action queue or automatic retry of an already delivered lock.
Scope {
    id: policy
    property int minutes: 0
    property bool protocolAvailable: false
    property var lifecycle: null
    property bool inhibited: false
    property url monitorSource: Quickshell.shellPath("standalone/AutoLockMonitor.qml")
    // The preflight and request run in the Rust daemon (--auto-lock): one
    // D-Bus connection instead of a Python helper and a busctl per property.
    property string executable: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    property bool started: false
    property bool verified: false
    property bool attempted: false
    property bool gracePassed: false
    // Signal handlers can revoke the idle observation during publication
    // of attempted/message. Do not admit a nested or resurrected request.
    // The nonce separates policy objects and shell reloads; this token is
    // request correlation, not an authentication secret.
    readonly property var dispatchGate: ({intent:null,inFlight:null,serial:0,
        nonce:"auto-"+Date.now().toString(36)+"-"+Math.random().toString(36).slice(2)})
    property int epoch: 0
    property int probeRetries: 0
    readonly property var probeBackoff: [2000, 5000, 15000]
    property string message: ""
    readonly property bool validDuration: [5,10,15,30].includes(minutes)
    readonly property bool localActive: !!lifecycle && lifecycle.active === true
        && lifecycle.preparingForSleep === false && lifecycle.lockedHint === false
    readonly property bool canProbe: protocolAvailable && monitor.status === Loader.Ready && localActive
    readonly property bool available: canProbe && verified
    readonly property bool busy: probe.running || locking.running
    readonly property bool watching: started && available && validDuration && !inhibited
    readonly property bool idle: monitor.item !== null && monitor.item.isIdle === true

    function resetProbeRetry() {
        probeRetry.stop();
        probeRetries = 0;
    }
    function scheduleProbeRetry() {
        // Only rediscover the helper, never replay a lock request. Recovery
        // starts a fresh grace interval through the watching binding.
        if (!started || !canProbe || !validDuration || verified || probeRetries >= probeBackoff.length) return;
        probeRetry.interval = probeBackoff[probeRetries++];
        probeRetry.restart();
    }
    function refresh() {
        if (!started || !canProbe || probe.running || locking.running) return false;
        resetProbeRetry();
        return probeOnce();
    }
    function probeOnce() {
        if (!started || !canProbe || probe.running || locking.running) return false;
        probeRetry.stop();
        verified = false;
        message = qsTr("잠금 도구 확인 중…");
        probe.epoch = epoch;
        if (probe.start([executable, "--auto-lock", "check"])) return true;
        message = qsTr("잠금 도구를 확인하지 못했습니다.");
        scheduleProbeRetry();
        return false;
    }
    function finishProbe(result, generation) {
        if (!started) return;
        if (generation !== epoch) {
            if (canProbe) Qt.callLater(policy.refresh);
            return;
        }
        verified = canProbe && result.ok && !!result.value && result.value.available === true;
        message = verified ? "" : result.message || qsTr("자동 잠금을 사용할 수 없습니다. 잠금 도구를 확인하세요.");
        if (verified) resetProbeRetry();
        else scheduleProbeRetry();
    }
    function retireLockIntent() {
        if (dispatchGate.intent) dispatchGate.intent.retired = true;
        if (dispatchGate.inFlight) dispatchGate.inFlight.retired = true;
    }
    function resetInterval() {
        retireLockIntent();
        if (!started || !grace) return;
        grace.stop();
        gracePassed = false;
        attempted = false;
        if (watching) grace.restart();
    }
    function observationCurrent(intent) {
        return !!intent && !intent.retired && watching && gracePassed && idle && attempted
            && intent.epoch === epoch && intent.minutes === minutes;
    }
    function lockIntentCurrent(intent) {
        return observationCurrent(intent) && !locking.running;
    }
    function authorizeLock(token) {
        // Invoked by the helper after its session/locker preflight. This
        // observation is single-use and cannot be resurrected by a later
        // idle notification or by restoring the same setting.
        const intent = dispatchGate.inFlight;
        if (!intent || intent.token !== token || intent.used || !locking.running || !observationCurrent(intent))
            return "retired";
        intent.used = true;
        return "authorized";
    }
    function finishLock(result, generation, token) {
        const intent = dispatchGate.inFlight;
        if (!intent || intent.token !== token) return;
        dispatchGate.inFlight = null;
        if (!started) return;
        if (generation !== epoch) {
            if (canProbe) Qt.callLater(policy.refresh);
            return;
        }
        if (intent.retired) {
            if (message === qsTr("화면 잠금 요청 중…")) message = "";
            return;
        }
        const accepted = result.ok && result.value
            && ((result.value.requested === true && result.value.alreadyLocked === false)
                || (result.value.requested === false && result.value.alreadyLocked === true));
        message = accepted ? qsTr("화면 잠금 요청을 마쳤습니다.")
            : result.message || qsTr("자동 잠금을 확인하지 못했습니다. 직접 잠그세요.");
    }
    function considerLock() {
        if (!watching || !gracePassed || !idle || attempted || locking.running || dispatchGate.intent || dispatchGate.inFlight) return false;
        const intent = {epoch:epoch, minutes:minutes, retired:false, used:false,
            token:dispatchGate.nonce+"-"+(++dispatchGate.serial).toString(36)};
        dispatchGate.intent = intent;
        try {
            // Claim this idle period even if the helper cannot start. Never
            // replay an old idle event when another operation completes.
            attempted = true;
            if (!lockIntentCurrent(intent)) return false;
            locking.epoch = intent.epoch;
            if (!lockIntentCurrent(intent)) return false;
            locking.token = intent.token;
            if (!lockIntentCurrent(intent)) return false;
            message = qsTr("화면 잠금 요청 중…");
            if (!lockIntentCurrent(intent)) {
                if (message === qsTr("화면 잠금 요청 중…")) message = "";
                return false;
            }
            dispatchGate.inFlight = intent;
            if (locking.start([executable, "--auto-lock", "lock", intent.token, Quickshell.shellPath("shell.qml")])) return true;
            if (dispatchGate.inFlight === intent) dispatchGate.inFlight = null;
            message = qsTr("자동 잠금을 시작하지 못했습니다.");
            return false;
        } finally {
            dispatchGate.intent = null;
        }
    }
    function idleObserved() {
        if (!idle) {
            retireLockIntent();
            attempted = false;
        } else considerLock();
    }
    onCanProbeChanged: {
        retireLockIntent();
        epoch++;
        if (started) resetProbeRetry();
        verified = false;
        message = "";
        if (started && canProbe) Qt.callLater(policy.refresh);
    }
    onValidDurationChanged: {
        if (started) {
            resetProbeRetry();
            if (validDuration && canProbe && !verified) Qt.callLater(policy.refresh);
        }
    }
    onWatchingChanged: resetInterval()
    onMinutesChanged: resetInterval()
    onIdleChanged: idleObserved()
    Component.onCompleted: {
        started = true;
        if (canProbe) refresh();
    }
    Component.onDestruction: started = false

    Loader {
        id: monitor
        active: policy.protocolAvailable
        source: policy.monitorSource
    }
    Binding {
        target: monitor.item
        property: "timeout"
        value: policy.validDuration ? policy.minutes * 60 : 300
        when: monitor.item !== null
    }
    Binding {
        target: monitor.item
        property: "enabled"
        value: policy.watching
        when: monitor.item !== null
    }
    Timer {
        id: grace
        objectName: "autoLockGrace"
        interval: policy.validDuration ? policy.minutes * 60000 : 300000
        onTriggered: {
            if (!policy.watching) return;
            policy.gracePassed = true;
            policy.considerLock();
        }
    }
    Timer {
        id: probeRetry
        objectName: "autoLockProbeRetry"
        onTriggered: if (policy.validDuration && !policy.verified) policy.probeOnce()
    }
    BridgeProcess {
        id: probe
        objectName: "autoLockProbe"
        timeoutMs: 35000
        property int epoch: -1
        onFinished: result => policy.finishProbe(result, epoch)
    }
    BridgeProcess {
        id: locking
        objectName: "autoLockRequest"
        timeoutMs: 45000
        property int epoch: -1
        property string token: ""
        onFinished: result => policy.finishLock(result, epoch, token)
    }
}
