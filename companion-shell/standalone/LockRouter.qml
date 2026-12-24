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
    // The published view is one coherent observation. The private owner
    // also covers registration, clearing, and dispatch of a bridge command.
    property var pendingIntent: null
    readonly property string pending: pendingIntent ? pendingIntent.kind : ""
    readonly property var pendingLock: pendingIntent ? pendingIntent.lock : null
    readonly property var pendingController: pendingIntent ? pendingIntent.controller : null
    readonly property var dispatchGate: ({intent:null,busy:false})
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
    function retirementReason(intent, checkEpoch) {
        // Read the exact provider object too; derived QML bindings can notify
        // in a different order when a controller or availability changes.
        if (!nativeEffective || !nativeLock || nativeLock !== intent.lock || nativeLock.available !== true
                || nativeLock.controller !== intent.controller || controller !== intent.controller)
            return "provider";
        if (intent.kind !== "suspend") return "";
        if (!intent.owner || intent.owner !== intent.controller.sessionLock || intent.controller.unlockRequested
                || (checkEpoch && intent.controller.lockEpoch.value !== intent.epoch))
            return "lock";
        // The Timer can be delivered after the compositor reply when the UI
        // loop wakes. Wall time also counts time asleep; a backward or
        // invalid reading can retire consent, never grant more time.
        const now = Date.now();
        if (!(now >= intent.checkedAt && now - intent.startedAt < intent.duration))
            return "timeout";
        intent.checkedAt = now;
        return "";
    }
    function currentIntent(intent, checkEpoch = true) {
        if (!intent) return false;
        if (!intent.retired) intent.retired = retirementReason(intent, checkEpoch);
        return !intent.retired;
    }
    function pendingCurrent() {
        return !!pendingIntent && currentIntent(pendingIntent);
    }
    function clearPending() {
        suspendDeadline.stop();
        pendingIntent = null;
    }
    function retiredNotice(intent) {
        if (intent.retired === "timeout")
            notice("잠금을 확인하지 못해 절전하지 않았습니다.");
        else if (intent.retired === "lock")
            notice("잠금 상태가 변경되어 절전하지 않았습니다.");
        else
            notice(intent.kind === "suspend"
                ? "잠금 제공자가 변경되어 절전하지 않았습니다."
                : "잠금 제공자가 변경되어 잠금 요청을 확인하지 못했습니다.");
    }
    function cancelIfRetired(reason = "", checkEpoch = true) {
        const intent = dispatchGate.intent || pendingIntent;
        if (!intent) return false;
        if (reason && !intent.retired) intent.retired = reason;
        if (currentIntent(intent, checkEpoch)) return false;
        if (dispatchGate.busy) return true;
        dispatchGate.busy = true;
        dispatchGate.intent = intent;
        try {
            clearPending();
            retiredNotice(intent);
        } finally {
            dispatchGate.intent = null;
            dispatchGate.busy = false;
        }
        return true;
    }
    function secureObserved() {
        if (dispatchGate.busy || !pendingIntent || cancelIfRetired()) return;
        const intent = pendingIntent;
        if (!intent.controller.locked || !intent.controller.secure) return;
        settleIntent(intent, false);
    }
    function request(kind) {
        if (dispatchGate.busy || !handles(kind) || !controller || (pendingIntent && pendingIntent.kind === "suspend") || suspendRequest.running)
            return false;
        const intent = {kind:kind, lock:nativeLock, controller:controller, retired:"", failure:""};
        if (kind === "suspend") {
            intent.owner = intent.controller.sessionLock;
            intent.epoch = intent.controller.lockEpoch.value;
            intent.startedAt = intent.checkedAt = Date.now();
            intent.duration = suspendTimeoutMs;
        }
        dispatchGate.busy = true;
        dispatchGate.intent = intent;
        try {
            pendingIntent = intent;
            if (!currentIntent(intent)) {
                clearPending();
                retiredNotice(intent);
                return true;
            }
            if (intent.controller.locked && intent.controller.secure) {
                dispatchIntent(intent, false);
                return true;
            }
            const acquiring = kind === "suspend" && !intent.controller.locked;
            let started = false;
            try { started = intent.lock.lock() === true; } catch (_) { started = false; }
            if (acquiring && currentIntent(intent, false)) {
                // Only our one lock attempt may advance the captured epoch.
                // A refusal can make no transition or publish lock then end.
                if (started && intent.controller.locked) intent.epoch += 1;
                else if (intent.failure && !intent.controller.locked
                        && intent.controller.lockEpoch.value === intent.epoch + 2) intent.epoch += 2;
            }
            if (!currentIntent(intent)) {
                clearPending();
                retiredNotice(intent);
            } else if (intent.failure || !started) {
                dispatchIntent(intent, true, intent.failure || "마시멜로 잠금을 시작하지 못해 기본 잠금(swaylock)을 사용합니다.");
            } else if (intent.controller.locked && intent.controller.secure) {
                dispatchIntent(intent, false);
            } else if (kind === "suspend") {
                suspendDeadline.restart();
                if (!currentIntent(intent)) {
                    clearPending();
                    retiredNotice(intent);
                }
            }
            return true;
        } finally {
            dispatchGate.intent = null;
            dispatchGate.busy = false;
        }
    }
    function settleIntent(intent, useFallback, reason) {
        if (dispatchGate.busy || pendingIntent !== intent) return;
        dispatchGate.busy = true;
        dispatchGate.intent = intent;
        try { dispatchIntent(intent, useFallback, reason); }
        finally {
            dispatchGate.intent = null;
            dispatchGate.busy = false;
        }
    }
    // Synchronous refusal is recorded on the same intent; the request
    // owner decides after lock() returns, not from a nested signal handler.
    function fallback(reason) {
        const intent = dispatchGate.intent || pendingIntent;
        if (!intent || cancelIfRetired("", false)) return;
        if (dispatchGate.busy) { intent.failure = reason; return; }
        if (intent.kind === "suspend") {
            // The original pending lock may be refused once. A re-lock or
            // any other change cannot authorize the old fallback request.
            const refusedEpoch = intent.epoch + 1;
            if (intent.controller.locked || intent.controller.secure
                    || intent.controller.lockEpoch.value !== refusedEpoch) {
                cancelIfRetired("lock");
                return;
            }
            intent.epoch = refusedEpoch;
        }
        settleIntent(intent, true, reason);
    }
    function startSuspend() {
        if (pendingIntent) secureObserved();
    }
    function dispatchCurrent(intent, useFallback) {
        if (!currentIntent(intent)) return false;
        if (intent.kind !== "suspend") return true;
        // A QML signal may run while the controller's bindings still describe
        // the last lock. Check the same raw handle as well at the handoff.
        const expected = !useFallback;
        if (intent.owner.locked === expected && intent.owner.secure === expected
                && intent.controller.locked === expected && intent.controller.secure === expected)
            return true;
        intent.retired = "lock";
        return false;
    }
    function dispatchIntent(intent, useFallback, reason) {
        clearPending();
        if (!dispatchCurrent(intent, useFallback)) {
            retiredNotice(intent);
            return;
        }
        if (useFallback) {
            if (reason) notice(reason);
            const command = ["python3", "-B", helper, "session", intent.kind];
            for (const color of [theme.paper, theme.berry])
                command.push(Qt.rgba(color.r, color.g, color.b, 1).toString());
            // Clearing pending and emitting notice can both retire the
            // provider. Never let a replacement inherit the old consent.
            if (!dispatchCurrent(intent, true)) { retiredNotice(intent); return; }
            if (swaylockRequest.start(command)) lastRequest = ["session", intent.kind];
            else notice("잠금 요청이 이미 진행 중입니다.");
        } else if (intent.kind === "suspend") {
            // The bridge also rechecks the secure lock before logind.
            if (suspendRequest.start(["python3", "-B", helper, "session", "suspend-locked"]))
                lastRequest = ["session", "suspend-locked"];
        }
    }
    function timeoutPending() {
        const intent = pendingIntent;
        if (!intent || intent.kind !== "suspend" || dispatchGate.busy) return;
        cancelIfRetired("timeout");
    }
    // Sleep guards: lock natively when it is the effective provider; the
    // caller then polls lockState until "secure". Never unlocks.
    function lockForSleep() {
        // A provider change affects future requests, not a live lock. Keep
        // reporting pending until the compositor confirms or ends it.
        const state = lockState;
        if (!nativeEffective) return state === "secure" || state === "pending" ? state : "unavailable";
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
        function onSessionLockChanged() { router.cancelIfRetired(); }
        function onUnlockRequestedChanged() {
            if (router.controller?.unlockRequested) router.cancelIfRetired();
        }
        function onLockEnded() { router.cancelIfRetired(); }
        function onLockFailed(reason) {
            router.fallback("마시멜로 잠금을 컴포지터가 거절해 기본 잠금(swaylock)을 사용합니다.");
        }
    }
    Timer {
        id: suspendDeadline
        interval: router.suspendTimeoutMs
        // Unconfirmed: never suspend, never unlock; the lock request stays.
        onTriggered: router.timeoutPending()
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
