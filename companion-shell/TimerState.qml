import QtQuick
import "Format.js" as Format

// One wall-clock countdown shared by every screen, widget and island. A delayed
// frame (or resume from suspend) catches up instead of making the timer drift.
// The countdown and the quiet mode it owns are saved with the settings
// (timerSession), so a restarted or crashed shell resumes it, or completes it
// once and gives back the quiet mode exactly as it was before the focus.
QtObject {
    id: countdown
    required property var theme
    property bool standaloneMode: false
    property double endsAt: 0
    property double pausedMilliseconds: 0
    property double lastTickAt: 0
    // Every explicit replacement retires edits that sampled the old timer.
    property double sessionGeneration: 0
    property int remaining: 0
    property int total: 0
    property bool paused: false
    property bool finished: false
    property bool focus: false
    property bool lastWasFocus: false
    // A break after a focus. It counts down like a plain timer but is named
    // as a break everywhere the countdown is shown.
    property bool rest: false
    property bool lastWasRest: false
    readonly property string kindLabel: finished
        ? (lastWasFocus ? "집중 끝" : lastWasRest ? "휴식 끝" : "타이머 끝")
        : focus ? "집중" : rest ? "휴식" : "타이머"
    property bool quietBefore: false
    // Acquisition record; queued/saved session state is authoritative after
    // a manual change. A failed settings write can restore the prior claim.
    property bool quietClaimed: false
    readonly property bool quietOwned: effectiveQuietOwnership()
    readonly property bool running: endsAt > 0
    readonly property bool active: running || paused
    readonly property bool canSubtractMinute: active && remaining > 60 && total > 60
    readonly property bool canResetPaused: paused && !running && !finished && Format.validTimerSeconds(total) && Number.isFinite(pausedMilliseconds) && pausedMilliseconds > 0 && pausedMilliseconds < total * 1000
    readonly property bool canRepeat: finished && !active && !lastWasFocus && !lastWasRest
        && Format.validTimerSeconds(total)
    readonly property real progress: total > 0 ? Math.max(0, Math.min(1, (total - remaining) / total)) : 0
    signal completed(bool wasFocus)
    signal audibleCompleted(string kind)
    // QML property notifications and settings writes are synchronous. A
    // mutation owns the whole state transition, including its persistence.
    // Completion is delivered only after that owner has released the gate,
    // so the completed handler can intentionally start the next session.
    readonly property var transitionGate: ({busy:false,completion:null})
    function withTransition(action) {
        if (transitionGate.busy) return false;
        transitionGate.busy = true;
        transitionGate.completion = null;
        let result, completion;
        try {
            result = action();
            completion = transitionGate.completion;
        } finally {
            transitionGate.completion = null;
            transitionGate.busy = false;
        }
        if (completion) {
            completed(completion.wasFocus);
            if (completion.audible) audibleCompleted(completion.kind);
        }
        return result;
    }
    function soundAllowed(enabled, requested, quiet, owned, late, restoredExpiry) {
        return enabled === true && requested === true && (!quiet || owned)
            && !restoredExpiry && Number.isFinite(late) && late >= 0 && late <= 5000;
    }

    function validMinutes(value) {
        return typeof value === "number" && Number.isFinite(value) && value >= 1 && value <= 180;
    }
    property bool restored: false
    function desiredOption(key) {
        // Config applies values after an atomic save succeeds. Read its latest
        // queued intent when starting/restoring focus, including a mute write
        // that has not committed yet (start followed immediately by cancel).
        const options = theme.editingOptions;
        return options && typeof options === "object" && key in options ? options[key] : theme[key];
    }
    function effectiveQuietOwnership() {
        if (!quietClaimed) return false;
        const latest = desiredOption("timerSession");
        return !latest || latest.focus !== true || latest.quietOwned === true;
    }
    function session(newFocus) {
        if (!running && !paused) return null;
        return {endsAt: running ? endsAt : 0, total: total, paused: paused, pausedMilliseconds: paused ? pausedMilliseconds : 0,
                focus: focus, rest: rest, quietOwned: newFocus === true ? quietClaimed : quietOwned, quietBefore: quietBefore};
    }
    // One write carries the countdown and any quiet-mode change together, so a
    // crash can never leave quiet mode on without the session that owns it.
    function persist(extra, retry, newFocus) {
        if (typeof theme.setOptions !== "function") {
            if (extra && typeof theme.setOption === "function")
                for (const key of Object.keys(extra)) theme.setOption(key, extra[key]);
            return;
        }
        const values = extra || {};
        values.timerSession = session(newFocus);
        // Clearing a finished/cancelled session matters even without quiet
        // mode: a failed write must not resurrect a timer on the next launch.
        if (active) clearRetryState();
        else {
            if (retry !== true) {
                quietRetry.stop();
                quietRetries = 0;
            }
            clearPending = true;
            if ("doNotDisturb" in values) quietRestore = values.doNotDisturb === true;
        }
        const accepted = theme.setOptions(values);
        if (clearPending && accepted === false) scheduleClearRetry();
        // Config may accept an identical write without emitting optionsSaved.
        else if (clearPending && !theme.savingSettings && theme.timerSession === null)
            clearRetryState();
    }
    property bool clearPending: false
    // The quiet-mode value a finished focus still has to write, or null.
    property var quietRestore: null
    property int quietRetries: 0
    function clearRetryState() {
        clearPending = false;
        quietRestore = null;
        quietRetries = 0;
        quietRetry.stop();
    }
    function scheduleClearRetry() {
        if (clearPending && quietRetries < 3) quietRetry.restart();
    }
    function restorePendingQuiet(values) {
        // Only the still-persisted focus that owns quiet mode needs a restore.
        // If its session is already gone, a newer user quiet setting is theirs.
        const saved = desiredOption("timerSession");
        // If both the manual write and queued clear failed, the original
        // ownership still exists. If manual choice succeeded, leave it alone.
        if (saved && saved.focus === true && saved.quietOwned === true
                && desiredOption("doNotDisturb") === true) values.doNotDisturb = false;
    }
    function retryClear() {
        return withTransition(() => {
            quietRetry.stop();
            if (!clearPending || active || quietRetries >= 3) return;
            quietRetries += 1;
            const values = {};
            restorePendingQuiet(values);
            persist(values, true);
        });
    }
    property Connections quietWrites: Connections {
        target: countdown.theme
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            // A matching quiet value alone does not prove the timer was cleared.
            // Config commits the session and quiet setting atomically.
            if (countdown.clearPending && snapshot && snapshot.timerSession === null)
                countdown.clearRetryState();
        }
        function onOptionsSaveFailed() {
            countdown.scheduleClearRetry();
        }
    }
    property Timer quietRetry: Timer {
        objectName: "timerQuietRetry"
        interval: 5000
        onTriggered: countdown.retryClear()
    }
    function endFocus(extra) {
        const values = extra || {};
        focus = false;
        // Restore only the quiet mode that this countdown enabled. A session
        // that was already quiet, or was manually unmuted, is left alone.
        // Record the restore even when an unmute is already queued: a failed
        // write can discard that queued value along with the session clear.
        if (quietOwned) values.doNotDisturb = quietBefore;
        quietClaimed = false;
        return values;
    }
    function start(minutes, asFocus, asRest) {
        if (!validMinutes(minutes)) return false;
        return begin(Math.round(minutes * 60), asFocus, asRest);
    }
    // Keep the existing minutes API for presets, focus and legacy callers.
    // Custom durations are plain timers and never replace an active session.
    function startSeconds(seconds) {
        if (active || finished) return false;
        return begin(seconds, false, false);
    }
    // Explicitly repeat the completed plain timer, including any added time.
    // Unlike startSeconds(), this action belongs to the completion surface.
    function repeatCompleted() {
        if (!canRepeat) return false;
        return begin(total, false, false);
    }
    function begin(seconds, asFocus, asRest) {
        return withTransition(() => {
            if (!Format.validTimerSeconds(seconds)) return false;
            sessionGeneration += 1;
            const continuingFocus = focus && asFocus === true;
            const values = continuingFocus ? {} : endFocus();
            // Starting a new session supersedes the pending terminal write. Carry
            // its still-owned quiet restore into the same atomic settings update,
            // before persist() clears the retry. A new focus can acquire it again.
            if (clearPending) restorePendingQuiet(values);
            total = seconds;
            remaining = total;
            focus = asFocus === true;
            rest = !focus && asRest === true;
            if (focus && !continuingFocus) {
                // The restore above is queued already; read the state it leads to.
                quietBefore = "doNotDisturb" in values ? values.doNotDisturb === true : desiredOption("doNotDisturb") === true;
                quietClaimed = (standaloneMode || desiredOption("shellNotifications") === true) && !quietBefore;
                if (quietClaimed) values.doNotDisturb = true;
            }
            lastTickAt = Date.now();
            endsAt = lastTickAt + total * 1000;
            // Establish the new activity before clearing the old paused/completed
            // one so views never observe a spurious empty state between sessions.
            finished = false;
            paused = false;
            pausedMilliseconds = 0;
            lastWasFocus = false;
            lastWasRest = false;
            persist(values, false, focus && !continuingFocus);
            return true;
        });
    }
    function startFocus(minutes) {
        return start(minutes === undefined ? theme.focusMinutes : minutes, true);
    }
    function startBreak(minutes) {
        return start(minutes === undefined ? theme.breakMinutes : minutes, false, true);
    }
    function pause() {
        return withTransition(() => {
            if (!running) return;
            const generation = sessionGeneration;
            const at = Date.now();
            advanceTick(at);
            if (!running || sessionGeneration !== generation) return;
            const left = endsAt - at;
            if (left <= 0) return;
            pausedMilliseconds = left;
            remaining = Math.ceil(left / 1000);
            paused = true;
            endsAt = 0;
            persist();
        });
    }
    function resume() {
        return withTransition(() => {
            if (!paused || pausedMilliseconds <= 0) return;
            lastTickAt = Date.now();
            endsAt = lastTickAt + pausedMilliseconds;
            paused = false;
            pausedMilliseconds = 0;
            advanceTick(lastTickAt);
            if (running) persist();
        });
    }
    // Reset is explicit and only while paused. Preserve the current session,
    // including focus's quiet ownership and the duration after +/- adjustments.
    function resetPaused() {
        return withTransition(() => {
            if (!canResetPaused) return false;
            pausedMilliseconds = total * 1000;
            remaining = total;
            persist();
            return true;
        });
    }
    function togglePause() {
        if (paused) resume();
        else pause();
    }
    function add(minutes) {
        return withTransition(() => {
            const generation = sessionGeneration;
            const at = Date.now();
            if (running) advanceTick(at);
            if (sessionGeneration !== generation || !active || !validMinutes(minutes)) return;
            // A countdown remains bounded even after many taps on +1 minute.
            const extra = Math.min(Math.round(minutes * 60), 180 * 60 - total);
            if (extra <= 0) return;
            total += extra;
            if (paused) {
                pausedMilliseconds += extra * 1000;
                remaining = Math.ceil(pausedMilliseconds / 1000);
            } else {
                endsAt += extra * 1000;
                advanceTick(at);
            }
            if (active) persist();
        });
    }
    // Shorten the same session without restarting it or releasing focus's
    // quiet-mode ownership. A delayed input cannot subtract past expiry.
    function subtractMinute() {
        return withTransition(() => {
            const generation = sessionGeneration;
            const at = Date.now();
            if (running) advanceTick(at);
            if (sessionGeneration !== generation || !canSubtractMinute) return false;
            const left = paused ? pausedMilliseconds : endsAt - at;
            if (left <= 60000) return false;
            total -= 60;
            if (paused) {
                pausedMilliseconds -= 60000;
                remaining = Math.ceil(pausedMilliseconds / 1000);
            } else {
                endsAt -= 60000;
                advanceTick(at);
            }
            if (active) persist();
            return true;
        });
    }
    function cancel() {
        return withTransition(() => {
            sessionGeneration += 1;
            endsAt = 0;
            paused = false;
            pausedMilliseconds = 0;
            lastTickAt = 0;
            remaining = 0;
            total = 0;
            finished = false;
            lastWasFocus = false;
            rest = false;
            lastWasRest = false;
            persist(endFocus());
        });
    }
    function tick(now, restoredExpiry) {
        return withTransition(() => advanceTick(now, restoredExpiry));
    }
    function advanceTick(now, restoredExpiry) {
        if (!running) return;
        const at = typeof now === "number" && Number.isFinite(now) ? now : Date.now();
        // A backwards clock correction must not lengthen the countdown. A
        // forward jump still catches up, including time spent suspended.
        const corrected = lastTickAt > 0 && at < lastTickAt;
        if (corrected) endsAt -= lastTickAt - at;
        lastTickAt = at;
        const left = Math.max(0, Math.ceil((endsAt - at) / 1000));
        remaining = Math.min(total, left);
        if (left > 0) {
            // A restart must use the corrected deadline, not the old clock's
            // deadline. Ordinary 250 ms ticks still never write settings.
            if (corrected) persist();
            return;
        }
        // Take ownership into account before endFocus restores quiet mode.
        // Never replay a completion that was already overdue at restoration.
        const audible = soundAllowed(theme.timerCompletionSound, desiredOption("timerCompletionSound"),
            desiredOption("doNotDisturb") === true, focus && quietOwned && !quietBefore,
            at - endsAt, restoredExpiry === true);
        // Signals and settings writes can synchronously start another timer.
        // Publish the completed session's immutable identity, not new fields.
        const wasFocus = focus;
        const wasRest = rest;
        lastWasFocus = wasFocus;
        lastWasRest = wasRest;
        rest = false;
        finished = true;
        endsAt = 0;
        persist(endFocus());
        // Publish after the owning transaction, never inside a property
        // notification or a still-in-flight settings update.
        transitionGate.completion = {wasFocus, audible,
            kind: wasFocus ? "focus" : wasRest ? "break" : "timer"};
    }
    property Timer ticker: Timer {
        interval: 250
        running: countdown.running
        repeat: true
        onTriggered: countdown.tick()
    }
    // Resume what the saved settings say was running. A countdown that ended
    // while the shell was away completes now, once: its completion write
    // clears the session together with the quiet mode it gives back.
    // Only once the settings are readable: a quarantined file is not the
    // user's state yet, and a backup restored later may hold a running focus
    // (with the quiet mode it owns) that must still be resumed or ended.
    function restorable() {
        return theme.settingsLoaded === true && theme.settingsQuarantined !== true;
    }
    function restore() {
        return withTransition(() => {
            if (restored || !restorable()) return;
            restored = true;
            if (active) return;
            const saved = desiredOption("timerSession");
            if (!saved || typeof saved !== "object" || !(saved.total > 0)) return;
            sessionGeneration += 1;
            total = saved.total;
            focus = saved.focus === true;
            rest = !focus && saved.rest === true;
            lastWasRest = false;
            quietClaimed = focus && saved.quietOwned === true;
            quietBefore = quietClaimed ? false : saved.quietBefore === true;
            finished = false;
            lastWasFocus = false;
            if (saved.paused === true && saved.pausedMilliseconds > 0) {
                pausedMilliseconds = Math.min(saved.pausedMilliseconds, total * 1000);
                remaining = Math.ceil(pausedMilliseconds / 1000);
                paused = true;
                endsAt = 0;
                return;
            }
            // Wall-clock time: a restart (or a night switched off) is caught up.
            // A clock set back while the shell was away leaves the saved end
            // further off than the whole countdown; it must not freeze at full.
            lastTickAt = 0;
            const at = Date.now();
            endsAt = Math.min(saved.endsAt, at + total * 1000);
            const corrected = endsAt !== saved.endsAt;
            remaining = total;
            advanceTick(at, true);
            // Save the one-time clamp, otherwise every restart can restore a
            // full countdown until the old wall-clock deadline comes back in range.
            if (corrected && running) persist();
        });
    }
    property Connections settingsLoad: Connections {
        target: countdown.theme
        ignoreUnknownSignals: true
        function onSettingsLoadedChanged() { countdown.restore(); }
        function onSettingsQuarantinedChanged() { countdown.restore(); }
    }
    // A shell being torn down keeps its session: the next start resumes it.
    Component.onCompleted: restore()
}
