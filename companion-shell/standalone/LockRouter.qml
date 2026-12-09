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
    // What the native lock asked for and has not settled yet: "", "lock", "suspend".
    property string pending: ""
    // A deferred sleep request belongs to the exact provider and controller
    // that received it. A replacement lock cannot inherit the user's intent.
    property var pendingLock: null
    property var pendingController: null
    onNativeLockChanged: cancelIfRetired()
    onControllerChanged: cancelIfRetired()
    onNativeEffectiveChanged: cancelIfRetired()
    // The settings page's 미리 보기 window (shell.qml); never a lock.
    property bool previewOpen: false
    // The bridge verbs last sent (["session", "lock"]), for checks.
    property var lastRequest: []
    signal notice(string text)

    function handles(kind) {
        return nativeEffective && (kind === "lock" || kind === "suspend");
    }
    function pendingCurrent() {
        return !!pending && nativeEffective && !!controller && pendingLock === nativeLock
            && pendingController === controller;
    }
    function clearPending() {
        pending = "";
        pendingLock = null;
        pendingController = null;
        suspendDeadline.stop();
    }
    function cancelIfRetired() {
        if (!pending || pendingCurrent()) return false;
        const kind = pending;
        clearPending();
        notice(kind === "suspend"
            ? "잠금 제공자가 변경되어 절전하지 않았습니다."
            : "잠금 제공자가 변경되어 잠금 요청을 확인하지 못했습니다.");
        return true;
    }
    function secureObserved() {
        if (!pending || cancelIfRetired() || !controller.locked || !controller.secure) return;
        if (pending === "suspend") startSuspend();
        else clearPending();
    }
    function request(kind) {
        if (!handles(kind) || !controller || pending === "suspend" || suspendRequest.running) return false;
        if (controller.locked && controller.secure) {
            if (kind === "suspend") startSuspend();
            return true;
        }
        pendingLock = nativeLock;
        pendingController = controller;
        pending = kind;
        let started = false;
        try { started = nativeLock.lock() === true; } catch (_) { started = false; }
        // A refusal can arrive synchronously through onLockFailed, which has
        // already fallen back and cleared `pending`.
        if (!started) {
            if (pending === kind) fallback("마시멜로 잠금을 시작하지 못해 기본 잠금(swaylock)을 사용합니다.");
            return true;
        }
        if (kind === "suspend" && pending === "suspend") suspendDeadline.restart();
        return true;
    }
    // The existing bridge command, exactly as Controls.runSession sends it.
    function fallback(reason) {
        if (!pending || cancelIfRetired()) return;
        const kind = pending;
        clearPending();
        if (reason) notice(reason);
        const command = ["python3", "-B", helper, "session", kind];
        for (const color of [theme.paper, theme.berry])
            command.push(Qt.rgba(color.r, color.g, color.b, 1).toString());
        if (swaylockRequest.start(command)) lastRequest = ["session", kind];
        else notice("잠금 요청이 이미 진행 중입니다.");
    }
    function startSuspend() {
        if (pending && cancelIfRetired()) return;
        if (!nativeEffective || !controller || !controller.locked || !controller.secure) {
            clearPending();
            return;
        }
        clearPending();
        // The bridge rechecks the session, the permission and, over IPC, that
        // this lock is still secure before it asks logind to suspend.
        if (suspendRequest.start(["python3", "-B", helper, "session", "suspend-locked"]))
            lastRequest = ["session", "suspend-locked"];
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
        onTriggered: if (router.pending === "suspend") {
            router.clearPending();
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
