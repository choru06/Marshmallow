// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell
import "StandaloneLogic.js" as Logic
import ".." as Shell

// Chooses the provider for every lock request: the control center's 잠금 and
// 절전, Super+Shift+L (IPC lockScreen), logind's Lock/Unlock and the sleep
// guards (IPC lockForSleep/lockState). swaylock stays the default; the native
// lock is used only when chosen and verified available. With swaylock, every
// request keeps its existing bridge path, untouched.
Scope {
    id: router
    required property var theme
    // LockScreen.qml's item, or null when it could not load.
    property var nativeLock: null
    property string helper: Quickshell.shellPath("bridge.py")
    property int suspendTimeoutMs: 8000

    readonly property string provider: theme && Logic.lockProviders.includes(theme.lockProvider) ? theme.lockProvider : "swaylock"
    readonly property bool nativeAvailable: !!nativeLock && !!nativeLock.controller && nativeLock.available === true
    readonly property string effective: Logic.lockProviderPlan(provider, nativeAvailable)
    readonly property bool nativeEffective: effective === "native"
    readonly property var controller: nativeLock ? nativeLock.controller : null
    // "secure" | "pending" | "unlocked" | "unavailable" (for IPC and guards)
    readonly property string lockState: !nativeLock || !controller ? "unavailable"
        : controller.locked ? controller.state : nativeEffective ? controller.state : "unavailable"
    // Publish the kind and both identities together. No observer can see a
    // pending request whose provider was taken from a different generation.
    property var pendingIntent: null
    readonly property string pending: pendingIntent ? pendingIntent.kind : ""
    readonly property var pendingLock: pendingIntent ? pendingIntent.lock : null
    readonly property var pendingController: pendingIntent ? pendingIntent.controller : null
    // Plain JS object: reservation/retirement cannot itself emit Qt signals.
    readonly property var requestGate: ({generation:0, requesting:false, dispatching:false, retiring:false})
    onNativeLockChanged: providerChanged()
    onControllerChanged: providerChanged()
    onNativeEffectiveChanged: providerChanged()
    // The settings page's 미리 보기 window (shell.qml); never a lock.
    property bool previewOpen: false
    // The bridge verbs last sent (["session", "lock"]), for checks.
    property var lastRequest: []
    signal notice(string text)

    function handles(kind) {
        return nativeEffective && (kind === "lock" || kind === "suspend");
    }
    function intentCurrent(intent) {
        return !!intent && nativeEffective && !!controller && intent.lock === nativeLock
            && intent.controller === controller && nativeLock.controller === controller
            && nativeLock.available === true && theme.lockProvider === "native"
            && intent.generation === requestGate.generation;
    }
    function pendingCurrent() {
        return intentCurrent(pendingIntent);
    }
    function providerChanged() {
        if (!requestGate) return;
        ++requestGate.generation;
        cancelIfRetired();
    }
    function clearPending(intent) {
        if (!intent) intent = pendingIntent;
        if (!intent || pendingIntent !== intent || requestGate.retiring) return false;
        requestGate.retiring = true;
        try {
            pendingIntent = null;
            suspendDeadline.stop();
            return true;
        } finally { requestGate.retiring = false; }
    }
    function cancelIfRetired() {
        const intent = pendingIntent;
        if (!intent || intentCurrent(intent)) return false;
        if (!clearPending(intent)) return true;
        notice(intent.kind === "suspend"
            ? "잠금 제공자가 변경되어 절전하지 않았습니다."
            : "잠금 제공자가 변경되어 잠금 요청을 확인하지 못했습니다.");
        return true;
    }
    function secureObserved() {
        const intent = pendingIntent;
        if (!intent || cancelIfRetired() || !intent.controller.locked || !intent.controller.secure) return;
        if (intent.kind === "suspend") startSuspend(intent);
        else clearPending(intent);
    }
    function request(kind) {
        if (!handles(kind) || !controller || (pendingIntent && pendingIntent.kind === "suspend")
                || suspendRequest.running || requestGate.requesting || requestGate.dispatching || requestGate.retiring)
            return false;
        const intent = {kind:kind, lock:nativeLock, controller:controller, generation:requestGate.generation};
        if (!intentCurrent(intent)) return false;
        requestGate.requesting = true;
        try {
            pendingIntent = intent;
            if (pendingIntent !== intent || cancelIfRetired()) return true;
            if (intent.controller.locked && intent.controller.secure) {
                secureObserved();
                return true;
            }
            let started = false;
            try { started = intent.lock.lock() === true; } catch (_) { started = false; }
            // Synchronous success, refusal or provider retirement may have
            // already consumed this exact intent. Never act on another one.
            if (pendingIntent !== intent || cancelIfRetired()) return true;
            if (!started) {
                fallback("마시멜로 잠금을 시작하지 못해 기본 잠금(swaylock)을 사용합니다.");
                return true;
            }
            if (kind === "suspend") suspendDeadline.restart();
            return true;
        } finally { requestGate.requesting = false; }
    }
    // The existing bridge command, exactly as Controls.runSession sends it.
    function fallback(reason) {
        const intent = pendingIntent;
        if (!intent || cancelIfRetired() || requestGate.dispatching) return;
        requestGate.dispatching = true;
        try {
            if (!clearPending(intent)) return;
            if (reason) notice(reason);
            const command = ["python3", "-B", helper, "session", intent.kind];
            for (const color of [theme.paper, theme.berry])
                command.push(Qt.rgba(color.r, color.g, color.b, 1).toString());
            // A notice or pendingChanged handler can change the provider,
            // including changing away and back, before process admission.
            if (!intentCurrent(intent)) return;
            if (swaylockRequest.start(command)) lastRequest = ["session", intent.kind];
            else notice("잠금 요청이 이미 진행 중입니다.");
        } finally { requestGate.dispatching = false; }
    }
    function startSuspend(intent) {
        if (!intent || pendingIntent !== intent || cancelIfRetired() || requestGate.dispatching) return;
        requestGate.dispatching = true;
        try {
            if (!clearPending(intent)) return;
            if (!intentCurrent(intent) || !intent.controller.locked || !intent.controller.secure) return;
            // The bridge rechecks the session, the permission and, over IPC,
            // that this lock is still secure before it asks logind to suspend.
            if (suspendRequest.start(["python3", "-B", helper, "session", "suspend-locked"]))
                lastRequest = ["session", "suspend-locked"];
        } finally { requestGate.dispatching = false; }
    }
    // Sleep guards: lock natively when it is the effective provider; the
    // caller then polls lockState until "secure". Never unlocks.
    function lockForSleep() {
        if (!nativeEffective) return lockState === "secure" ? "secure" : "unavailable";
        if (!controller.locked) {
            try { nativeLock.lock(); } catch (_) {}
        }
        return lockState;
    }
    // logind Lock/Unlock signals for this session, from the daemon.
    function sessionRequest(kind) {
        if (kind === "unlock")
            return !!nativeLock && !!controller && controller.locked && nativeLock.sessionUnlockRequested() === true;
        if (kind === "lock" && nativeEffective && !controller.locked) return request("lock");
        return false;
    }

    Connections {
        target: router.controller
        function onSecureChanged() { router.secureObserved(); }
        function onLockFailed(reason) {
            if (router.pending) router.fallback("마시멜로 잠금을 컴포지터가 거절해 기본 잠금(swaylock)을 사용합니다.");
        }
    }
    Timer {
        id: suspendDeadline
        interval: router.suspendTimeoutMs
        // Unconfirmed: never suspend, never unlock; the lock request stays.
        onTriggered: {
            const intent = router.pendingIntent;
            if (intent && intent.kind === "suspend" && router.clearPending(intent))
                router.notice("잠금을 확인하지 못해 절전하지 않았습니다.");
        }
    }
    Shell.BridgeProcess {
        id: swaylockRequest
        onFinished: result => { if (!result.ok) router.notice(result.message || "잠금에 실패했습니다."); }
    }
    Shell.BridgeProcess {
        id: suspendRequest
        onFinished: result => { if (!result.ok) router.notice(result.message || "절전 요청을 확인하지 못했습니다. 잠금은 유지됩니다."); }
    }
}
