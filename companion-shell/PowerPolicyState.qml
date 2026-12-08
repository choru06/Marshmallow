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
    property bool pendingRetired: false
    property string message: ""
    property bool started: false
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
    function observe() {
        if (!started) return;
        const next = Logic.step(baseline, input);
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
        const m = monitor, d = deviceState, epoch = input.epoch;
        if (!m || !d) return;
        const lease = d.beginMutation(policy);
        if (!lease) {
            message = qsTr("다른 작업 중이어서 전원 모드를 유지했습니다.");
            notice(message);
            return;
        }
        if (m !== monitor || d !== deviceState || epoch !== input.epoch || !Logic.eligible(input)) {
            d.finishMutation(lease, null);
            return;
        }
        // Bind the lease and reply to the issuing instances and epoch.
        const owner = {};
        pendingMonitor = m;
        pendingDeviceState = d;
        pendingEpoch = epoch;
        pendingOwner = owner;
        pendingRetired = false;
        pendingTarget = next.target;
        token = lease;
        message = qsTr("전원 모드 변경 중…");
        if (pendingRetired || pendingOwner !== owner) return;
        if (!m.sendRadio("power-profile", next.target, owner) && pendingOwner === owner && !pendingRetired)
            finish({ok:false,message:qsTr("전원 모드를 변경하지 못했습니다. 직접 선택하세요.")});
    }
    function finish(result) {
        if (!token) return;
        const lease = token, d = pendingDeviceState;
        const target = pendingTarget;
        const current = !pendingRetired && pendingMonitor === monitor && d === deviceState
            && pendingEpoch === input.epoch && Logic.eligible(input);
        pendingOwner = null;
        pendingTarget = "";
        pendingMonitor = null;
        pendingDeviceState = null;
        pendingEpoch = 0;
        token = 0;
        pendingRetired = false;
        const confirmed = current && !!result && result.ok === true && !!result.value && result.value.powerProfile === target;
        if (d) d.finishMutation(lease, confirmed ? result : current ? {ok:false,message:result && result.message || ""} : null);
        message = confirmed ? (target === "balanced" ? qsTr("균형 모드로 변경했습니다.") : qsTr("절전 모드로 변경했습니다."))
            : (result && result.message || qsTr("전원 모드를 확인하지 못했습니다. 직접 선택하세요."));
        notice(message);
    }
    function retireChangedRequest() {
        if (!token || pendingRetired || (pendingMonitor === monitor && pendingDeviceState === deviceState
                && pendingEpoch === input.epoch && Logic.eligible(input))) return;
        // Invalidate immediately, even if eligibility returns before the next
        // turn. Releasing the lease mutates input.busy; doing that from
        // onInputChanged recursively reevaluates the binding.
        pendingRetired = true;
        const owner = pendingOwner;
        Qt.callLater(() => {
            if (started && token && pendingRetired && pendingOwner === owner)
                finish({ok:false,message:qsTr("전원 서비스 연결이 변경되었습니다.")});
        });
    }
    onInputChanged: {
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
        retireChangedRequest();
        if (started) Qt.callLater(policy.observe);
    }
    onMonitorChanged: {
        baseline = null;
        retireChangedRequest();
    }
    onDeviceStateChanged: {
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
            if (policy.busy && !policy.pendingRetired && owner === policy.pendingOwner && verb === "power-profile" && policy.pendingMonitor === policy.monitor)
                policy.finish(result);
        }
    }
}
