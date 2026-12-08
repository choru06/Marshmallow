// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell

// One transaction for all outputs. Persist first, let the notification Loader
// settle, then change the native service. A failed handoff restores both sides.
Scope {
    id: state
    required property var theme
    required property var deviceState
    property bool standaloneMode: false
    property bool preparing: false
    property bool serviceLoaded: false
    property bool serviceReady: false
    property bool serviceFailed: false
    property string phase: "idle"
    readonly property bool busy: phase !== "idle"
    property string message: ""
    property bool recoveryNeeded: false
    property bool previousShell: false
    property bool requestedShell: false
    property bool restoreSaveFailed: false
    property string failureReason: ""
    property int lease: 0
    property var bridge: null
    // If even the compensating save fails, preserve the old service for this
    // session and offer an explicit retry instead of pretending the disk agrees.
    property int runtimeOverride: -1
    readonly property bool shellEnabled: standaloneMode || (runtimeOverride < 0 ? theme.shellNotifications : runtimeOverride === 1)

    function request(toShell) {
        if (typeof toShell !== "boolean") return false;
        if (standaloneMode) {
            if (!toShell) message = "독립 세션에서는 Plasma 알림 전환을 지원하지 않습니다.";
            return toShell;
        }
        if (busy || preparing || theme.optionsSaving || deviceState.mutationBusy) {
            message = "앞선 작업을 마친 뒤 다시 시도해 주세요.";
            return false;
        }
        if (!theme.settingsWritable) {
            message = "현재 설정 파일을 변경할 수 없어 알림 표시 방식을 바꾸지 않았습니다.";
            return false;
        }
        if (toShell === theme.shellNotifications && runtimeOverride < 0) return true;
        lease = deviceState.beginMutation(state);
        if (!lease) return false;
        previousShell = shellEnabled;
        requestedShell = toShell;
        restoreSaveFailed = false;
        failureReason = "";
        recoveryNeeded = false;
        message = "알림 표시 방식을 바꾸고 있습니다…";
        phase = "saving";
        persist(toShell);
        return true;
    }
    function persist(value) {
        const stage = phase;
        if (!theme.setOption("shellNotifications", value)) {
            saveFailed();
        } else if (phase === stage && !theme.optionsSaving && theme.shellNotifications === value) {
            // Equivalent writes emit no signal; synchronous writes may already
            // have advanced the transaction from inside setOption().
            saved({shellNotifications: value});
        }
    }
    function saved(snapshot) {
        if (!snapshot) return;
        if (phase === "saving" && snapshot.shellNotifications === requestedShell) {
            runtimeOverride = -1;
            phase = "waiting";
        } else if (phase === "restoring" && snapshot.shellNotifications === previousShell) {
            phase = "waitingRestore";
        } else return;
        serviceWait.restart();
        Qt.callLater(advance);
    }
    function saveFailed() {
        if (phase === "saving") {
            finish(null, "설정을 저장하지 못해 알림 표시 방식을 바꾸지 않았습니다.", runtimeOverride >= 0);
        } else if (phase === "restoring") {
            restoreSaveFailed = true;
            phase = "waitingRestore";
            serviceWait.restart();
            Qt.callLater(advance);
        }
    }
    function restore(reason) {
        serviceWait.stop();
        failureReason = reason || "알림 서비스에 연결하지 못했습니다.";
        message = "이전 알림 방식으로 되돌리고 있습니다…";
        runtimeOverride = previousShell ? 1 : 0;
        phase = "restoring";
        persist(previousShell);
    }
    function advance() {
        const restoring = phase === "waitingRestore";
        if (phase !== "waiting" && !restoring) return;
        const toShell = restoring ? previousShell : requestedShell;
        if (toShell && serviceFailed) {
            if (restoring) finish(null, failureReason + " 이전 서비스도 준비하지 못했습니다. 복구를 다시 시도해 주세요.", true);
            else restore("셸 알림 모듈을 불러오지 못했습니다.");
            return;
        }
        if (toShell ? !serviceReady : serviceLoaded) return;
        serviceWait.stop();
        phase = restoring ? "restoringService" : "applying";
        if (!bridge) bridge = bridgeComponent.createObject(state);
        if (!bridge || !bridge.start(["python3", Quickshell.shellPath("bridge.py"), "notifier", toShell ? "shell" : "plasma"])) {
            if (restoring) finish(null, failureReason + " 이전 서비스를 복구하지 못했습니다. 다시 시도해 주세요.", true);
            else restore("알림 전환 작업을 시작하지 못했습니다.");
        }
    }
    function completed(result) {
        if (phase !== "applying" && phase !== "restoringService") return;
        const restoring = phase === "restoringService";
        const expected = (restoring ? previousShell : requestedShell) ? "shell" : "plasma";
        const confirmed = result && result.ok === true && result.value && result.value.notifier === expected;
        if (!restoring && !confirmed) {
            restore(result && result.message ? result.message : "알림 표시 방식을 바꾸지 못했습니다.");
        } else if (restoring) {
            if (confirmed && !restoreSaveFailed) runtimeOverride = -1;
            let notice = failureReason + (confirmed ? " 이전 알림 방식으로 되돌렸습니다."
                : " 이전 서비스를 복구하지 못했습니다. 다시 시도해 주세요.");
            if (restoreSaveFailed) notice += " 설정 복원도 저장하지 못했습니다. 쓰기 권한을 확인한 뒤 복구를 다시 시도해 주세요.";
            finish(confirmed ? result : null, notice, !confirmed || restoreSaveFailed);
        } else {
            runtimeOverride = -1;
            finish(result, "알림 표시 방식을 변경했습니다.", false);
        }
    }
    function finish(result, notice, retry) {
        serviceWait.stop();
        const token = lease;
        lease = 0;
        if (token) deviceState.finishMutation(token, result);
        recoveryNeeded = retry;
        message = notice;
        phase = "idle";
    }
    function retryRestore() { return recoveryNeeded ? request(previousShell) : false; }
    onServiceLoadedChanged: Qt.callLater(advance)
    onServiceReadyChanged: Qt.callLater(advance)
    onServiceFailedChanged: Qt.callLater(advance)
    Connections {
        target: state.theme
        function onOptionsSaved(snapshot) { state.saved(snapshot); }
        function onOptionsSaveFailed() { state.saveFailed(); }
    }
    Timer {
        id: serviceWait
        objectName: "notifierServiceWait"
        interval: 6000
        onTriggered: {
            if (state.phase === "waiting") state.restore("알림 서비스가 준비되지 않았습니다.");
            else if (state.phase === "waitingRestore")
                state.finish(null, state.failureReason + " 이전 서비스가 준비되지 않았습니다. 복구를 다시 시도해 주세요.", true);
        }
    }
    Component {
        id: bridgeComponent
        BridgeProcess {
            id: bridgeTransport
            objectName: "notifierBridge"
            onFinished: result => state.completed(result)
        }
    }
    Component.onDestruction: if (lease && deviceState) deviceState.forget(state)
}
