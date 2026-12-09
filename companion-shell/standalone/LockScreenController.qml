// SPDX-License-Identifier: MIT
import QtQuick
import "StandaloneLogic.js" as Logic

// The lock's decisions, without Wayland or PAM types, so tests can drive it
// with doubles. LockScreen.qml supplies the real WlSessionLock and PamContext.
//
// Fail closed:
//   - "secure" is reported only from the compositor's confirmation
//     (WlSessionLock.secure), never from the request itself.
//   - The only code that sets sessionLock.locked = false is finishUnlock(),
//     reached from PAM success or logind's Unlock signal for this session.
//     An exception, an unknown PAM result or a missing surface leaves it true.
//   - The password lives only in the focused field until PAM asks for it; it
//     is handed to respond() and the field is cleared in the same step. It is
//     never copied into a property, logged or stored.
QtObject {
    id: control

    // Duck-typed: {locked (writable), secure} and lockStateChanged /
    // secureStateChanged signals, as WlSessionLock provides.
    required property var sessionLock
    // Duck-typed PamContext: active, responseRequired, message,
    // messageIsError, start(), respond(text), abort().
    required property var pam

    readonly property bool locked: !!sessionLock && sessionLock.locked === true
    readonly property bool secure: !!sessionLock && sessionLock.secure === true
    readonly property string state: Logic.lockStateName(locked, secure)

    // The field whose text answers PAM's next prompt. An item, not its text.
    property var responder: null
    property bool authenticating: false
    // A PAM conversation belongs to this lock and is settled exactly once.
    property bool attemptOpen: false
    // PAM asked for something other than the first password (an OTP, say).
    property bool secondaryPrompt: false
    property string message: ""
    property bool messageIsError: false
    property int failures: 0
    // The rate limit is an elapsed timer budget, never a wall-clock
    // deadline. A clock correction cannot skip or extend the cooldown.
    readonly property int retryIntervalMs: 250
    property int retryTicksRemaining: 0
    readonly property int retrySeconds: Math.ceil(retryTicksRemaining * retryIntervalMs / 1000)
    readonly property bool waiting: retryTicksRemaining > 0
    readonly property bool canSubmit: locked && !authenticating && !waiting
        && (!pam.active || attemptOpen)
    // Bumped after every finished attempt: surfaces clear and refocus fields.
    property int attempt: 0
    property bool unlockRequested: false
    // The same QML lock object may be unlocked and locked again. Its
    // identity alone cannot authorize an older PAM completion.
    readonly property var lockEpoch: ({value:0})
    readonly property var unlockGate: ({busy:false})
    onSessionLockChanged: if (lockEpoch) lockEpoch.value += 1

    signal lockFailed(string reason)   // compositor refused before confirming
    signal lockEnded()                 // the lock went away without our unlock

    function lock() {
        if (locked) return true;
        unlockRequested = false;
        message = "";
        messageIsError = false;
        sessionLock.locked = true;
        return sessionLock.locked === true;
    }

    function submit(field) {
        if (!field || !canSubmit) return false;
        if (attemptOpen) {
            return pam.active === true && pam.responseRequired === true && answer(field);
        }
        if (pam.active === true) return false;
        if (String(field.text).length === 0) {
            showMessage("비밀번호를 입력하세요.", false);
            return false;
        }
        responder = field;
        attemptOpen = true;
        authenticating = true;
        secondaryPrompt = false;
        showMessage("확인하는 중…", false);
        deadline.restart();
        let started = false;
        try { started = pam.start() === true; } catch (_) { started = false; }
        if (!started) finishAttempt(Logic.lockPamErrorMessage("startFailed"), true, false);
        return started;
    }
    function answer(field) {
        const target = field || responder;
        if (!locked || !attemptOpen || !target || pam.active !== true || pam.responseRequired !== true)
            return false;
        responder = null;
        secondaryPrompt = false;
        authenticating = true;
        deadline.restart();
        let sent = false;
        try { pam.respond(target.text); sent = true; } catch (_) {}
        finally { target.text = ""; }
        if (!sent) finishAttempt("인증 응답을 보내지 못했습니다. 다시 시도하세요.", true, false);
        return sent;
    }
    function clearField(field) {
        if (field && !authenticating) field.text = "";
        if (!authenticating && !waiting) message = "";
    }

    // ---- PamContext signals (forwarded by LockScreen.qml) --------------------
    function pamMessage() {
        if (!locked || !attemptOpen) return;
        if (pam.responseRequired === true) {
            if (responder && String(responder.text).length > 0) {
                answer(responder);
                return;
            }
            // A further question: show PAM's prompt and let the user answer.
            authenticating = false;
            secondaryPrompt = true;
            deadline.stop();
            showMessage(String(pam.message || "추가 정보를 입력하세요."), false);
            attempt += 1;
            return;
        }
        if (pam.message) showMessage(String(pam.message), pam.messageIsError === true);
    }
    function pamCompleted(result) {
        if (!locked || !attemptOpen) return;
        const outcome = Logic.lockAuthOutcome(result);
        if (outcome.unlock) {
            const owner = sessionLock, epoch = lockEpoch.value;
            failures = 0;
            finishAttempt("", false, false);
            finishUnlock(owner, epoch);
            return;
        }
        if (outcome.failure) failures += 1;
        finishAttempt(outcome.message, true, outcome.failure || result === "maxTries");
    }
    function pamError(error) {
        finishAttempt(Logic.lockPamErrorMessage(error), true, false);
    }

    function closeAttempt() {
        // Retire the conversation before abort: error/completed can be
        // delivered together or reentrantly during cancellation.
        attemptOpen = false;
        deadline.stop();
        if (responder) responder.text = "";
        responder = null;
        secondaryPrompt = false;
        if (pam && pam.active === true) {
            try { pam.abort(); } catch (_) {}
        }
        authenticating = false;
    }
    function finishAttempt(text, isError, delayed) {
        if (!locked || !attemptOpen) return;
        closeAttempt();
        const delay = delayed ? Math.max(Logic.lockRetryDelayMs(failures), failures >= 3 ? 2000 : 0) : 0;
        if (delay > 0) {
            retryTicksRemaining = Math.ceil(delay / retryIntervalMs);
            retryTick.restart();
        }
        if (text) showMessage(text, isError);
        else if (!waiting) message = "";
        attempt += 1;
    }
    function showMessage(text, isError) {
        message = text;
        messageIsError = isError === true;
    }
    function unlockCurrent(owner, epoch) {
        return !!owner && locked && sessionLock === owner && owner.locked === true
            && lockEpoch.value === epoch;
    }
    // Reached only from PAM success or logind's Unlock request. Revalidate
    // after observable UI cleanup and again after publishing unlockRequested.
    function finishUnlock(owner, epoch) {
        if (unlockGate.busy || !unlockCurrent(owner, epoch)) return false;
        unlockGate.busy = true;
        try {
            message = "";
            failures = 0;
            clearRetry();
            if (!unlockCurrent(owner, epoch)) return false;
            unlockRequested = true;
            if (!unlockCurrent(owner, epoch)) {
                unlockRequested = false;
                return false;
            }
            owner.locked = false;
            return true;
        } finally {
            unlockGate.busy = false;
        }
    }
    // logind's Unlock signal for this session (loginctl unlock-session).
    function sessionUnlockRequested() {
        if (!locked || unlockGate.busy) return false;
        const owner = sessionLock, epoch = lockEpoch.value;
        closeAttempt();
        return finishUnlock(owner, epoch);
    }

    property bool wasSecure: false
    onSecureChanged: if (secure) wasSecure = true
    onLockedChanged: {
        if (lockEpoch) lockEpoch.value += 1;
        if (locked) return;
        const confirmed = wasSecure;
        wasSecure = false;
        // No conversation, timeout or retry penalty survives a retired lock.
        closeAttempt();
        clearRetry();
        failures = 0;
        message = "";
        messageIsError = false;
        if (unlockRequested) { unlockRequested = false; return; }
        // The compositor ended or refused the lock: nothing was unlocked here.
        if (confirmed) lockEnded();
        else lockFailed("compositor");
    }

    readonly property Timer deadline: Timer {
        // A PAM module that never answers must not leave the field disabled.
        interval: 60000
        onTriggered: control.finishAttempt("인증 응답이 없습니다. 다시 시도하세요.", true, false)
    }
    function clearRetry() {
        retryTick.stop();
        retryTicksRemaining = 0;
    }
    function advanceRetry() {
        if (!locked || retryTicksRemaining <= 0) {
            clearRetry();
            return;
        }
        retryTicksRemaining -= 1;
        if (!waiting) {
            retryTick.stop();
            if (messageIsError) message = "";
        }
    }
    readonly property Timer retryTick: Timer {
        interval: control.retryIntervalMs
        repeat: true
        // A delayed event loop may conservatively extend the delay, but
        // never remove the rate limit because the wall clock changed.
        onTriggered: control.advanceRetry()
    }
}
