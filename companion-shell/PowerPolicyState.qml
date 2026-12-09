// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "PowerPolicy.js" as Logic

// Shared across outputs; never enqueue an automatic device action.
Scope {
    id: policy
    property bool enabled: false
    property var monitor: null
    property var deviceState: null
    property var baseline: null
    property int token: 0
    property string pendingTarget: ""
    property var pendingMonitor: null
    property var pendingDeviceState: null
    property int pendingEpoch: 0
    property var pendingOwner: null
    property string message: ""
    property bool started: false
    // Non-notifying dispatch reservation. Acquisition can synchronously
    // publish new observations before the lease is returned.
    readonly property var dispatchGate: ({busy:false,intent:null})
    signal notice(string message)
    readonly property bool busy: token !== 0
    readonly property var input: {
        const m = monitor;
        const fields = m ? m.deviceFields : null;
        const session = m ? m.sessionLifecycle : null;
        return {enabled:enabled,
            active:!!m && m.ready === true && !!session && session.active === true && session.preparingForSleep === false,
            epoch:m ? m.observedEpoch : 0,
            control:!!m && m.canRadio("power-profile") === true,
            battery:fields ? fields.battery : null,
            profiles:fields ? fields.powerProfiles : null,
            profile:fields ? fields.powerProfile : "",
            busy:busy || !deviceState || deviceState.mutationBusy || !m || m.actionBusy
                || (typeof m.radioBusyFor === "function" && m.radioBusyFor("power-profile"))};
    }
    readonly property bool available: Logic.eligible(Object.assign({}, input, {enabled:true}))
    function dispatchCurrent(intent) {
        return !!intent && !intent.retired && started && intent.monitor === monitor
            && intent.device === deviceState && Logic.eligible(input)
            && intent.epoch === input.epoch && intent.plugged === input.battery.plugged
            && intent.profile === input.profile && input.profiles.includes(intent.target);
    }
    function invalidateDispatch() {
        const intent = dispatchGate.intent;
        if (intent && !dispatchCurrent(intent)) intent.retired = true;
    }
    function observe() {
        if (!started || dispatchGate.busy) return;
        dispatchGate.busy = true;
        try { observeTransition(); }
        finally {
            dispatchGate.intent = null;
            dispatchGate.busy = false;
        }
    }
    function observeTransition() {
        const next = Logic.step(baseline, input);
        const m = monitor, d = deviceState, epoch = input.epoch;
        const intent = next.target ? {monitor:m, device:d, epoch:epoch, plugged:next.baseline.plugged,
            profile:input.profile, target:next.target, retired:false} : null;
        dispatchGate.intent = intent;
        baseline = next.baseline;
        if (!next.baseline) {
            message = "";
            return;
        }
        if (next.skipped) {
            message = qsTr("전원 모드를 자동 변경하지 못했습니다. 직접 선택하세요.");
            notice(message);
            return;
        }
        if (!next.target) return;
        // Consume the transition before attempting to acquire the shared lease.
        if (!m || !d || !dispatchCurrent(intent)) return;
        const lease = d.beginMutation(policy);
        if (!lease) {
            message = qsTr("다른 작업 중이어서 전원 모드를 유지했습니다.");
            notice(message);
            return;
        }
        if (!dispatchCurrent(intent) || m.actionBusy === true
                || (typeof m.radioBusyFor === "function" && m.radioBusyFor("power-profile"))) {
            d.finishMutation(lease, null);
            return;
        }
        // Bind the lease and reply to the issuing instances and epoch.
        const owner = {};
        pendingMonitor = m;
        pendingDeviceState = d;
        pendingEpoch = epoch;
        pendingOwner = owner;
        pendingTarget = next.target;
        token = lease;
        message = qsTr("전원 모드 변경 중…");
        // The lease fields and message also emit synchronous signals.
        if (!dispatchCurrent(intent) || token !== lease || pendingOwner !== owner
                || m.actionBusy === true || (typeof m.radioBusyFor === "function" && m.radioBusyFor("power-profile"))) {
            if (token === lease && pendingDeviceState === d) {
                pendingOwner = null;
                finish({ok:false,message:qsTr("전원 상태가 변경되어 이전 요청을 취소했습니다.")});
            }
            return;
        }
        if (!m.sendRadio("power-profile", next.target, owner))
            finish({ok:false,message:qsTr("전원 모드를 변경하지 못했습니다. 직접 선택하세요.")});
    }
    function finish(result) {
        if (!token) return;
        const lease = token, d = pendingDeviceState;
        const target = pendingTarget;
        const current = pendingOwner !== null && pendingMonitor === monitor && d === deviceState
            && pendingEpoch === input.epoch && Logic.eligible(input);
        pendingOwner = null;
        pendingTarget = "";
        pendingMonitor = null;
        pendingDeviceState = null;
        pendingEpoch = 0;
        token = 0;
        const confirmed = current && !!result && result.ok === true && !!result.value && result.value.powerProfile === target;
        if (d) d.finishMutation(lease, confirmed ? result : current ? {ok:false,message:result && result.message || ""} : null);
        message = confirmed ? (target === "balanced" ? qsTr("균형 모드로 변경했습니다.") : qsTr("절전 모드로 변경했습니다."))
            : (result && result.message || qsTr("전원 모드를 확인하지 못했습니다. 직접 선택하세요."));
        notice(message);
    }
    function retireChangedRequest(deferRelease = false) {
        if (token && (pendingOwner === null || pendingMonitor !== monitor || pendingDeviceState !== deviceState
                || pendingEpoch !== input.epoch || !Logic.eligible(input))) {
            // Invalidate consent immediately, even if the service recovers or
            // delivers a reply before the deferred lease release.
            pendingOwner = null;
            if (deferRelease) Qt.callLater(policy.retireChangedRequest);
            else finish({ok:false,message:qsTr("전원 서비스 연결이 변경되었습니다.")});
        }
    }
    onInputChanged: {
        invalidateDispatch();
        // Losing a service/active login resets the baseline even if it returns
        // before the next event-loop turn. Recovery alone never causes a write.
        if (!Logic.eligible(input)) baseline = null;
        else if (started && input.busy && baseline && baseline.epoch === input.epoch
                && baseline.plugged !== input.battery.plugged) {
            // Consume a busy transition immediately, even if a completion
            // arrives before the coalesced observation on the next turn.
            const skipped = Logic.step(baseline, input);
            baseline = skipped.baseline;
            if (skipped.skipped) message = qsTr("다른 작업 중이어서 전원 모드를 유지했습니다.");
        }
        // Retirement releases the device lease and changes busy, both inputs
        // to this binding. Finish it after input has finished evaluating.
        retireChangedRequest(true);
        if (started) Qt.callLater(policy.observe);
    }
    onMonitorChanged: {
        invalidateDispatch();
        baseline = null;
        retireChangedRequest();
    }
    onDeviceStateChanged: {
        invalidateDispatch();
        baseline = null;
        retireChangedRequest();
    }
    Component.onCompleted: { started = true; observe(); }
    Component.onDestruction: {
        started = false;
        if (token && pendingDeviceState) pendingDeviceState.finishMutation(token, null);
    }
    Connections {
        target: policy.monitor
        function onDeviceActionFinished(owner, verb, result) {
            if (policy.busy && owner === policy.pendingOwner && verb === "power-profile" && policy.pendingMonitor === policy.monitor)
                policy.finish(result);
        }
    }
}
