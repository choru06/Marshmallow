import QtQuick

// One wall-clock countdown shared by every screen, widget and island. A delayed
// frame (or resume from suspend) catches up instead of making the timer drift.
QtObject {
    id: countdown
    required property var theme
    property double endsAt: 0
    property double pausedMilliseconds: 0
    property double lastTickAt: 0
    property int remaining: 0
    property int total: 0
    property bool paused: false
    property bool finished: false
    property bool focus: false
    property bool lastWasFocus: false
    property bool quietBefore: false
    property bool quietOwned: false
    readonly property bool running: endsAt > 0
    readonly property bool active: running || paused
    readonly property real progress: total > 0 ? Math.max(0, Math.min(1, (total - remaining) / total)) : 0
    signal completed(bool wasFocus)

    function validMinutes(value) {
        return typeof value === "number" && Number.isFinite(value) && value >= 1 && value <= 180;
    }
    function desiredOption(key) {
        // Config applies values after an atomic save succeeds. Read its latest
        // queued intent when starting/restoring focus, including a mute write
        // that has not committed yet (start followed immediately by cancel).
        return typeof theme.currentOptions === "function" ? theme.currentOptions()[key] : theme[key];
    }
    function endFocus() {
        focus = false;
        // Restore only the quiet mode that this countdown enabled. A session
        // that was already quiet, or was manually unmuted, is left alone.
        if (quietOwned && desiredOption("doNotDisturb") === true)
            theme.setOption("doNotDisturb", quietBefore);
        quietOwned = false;
    }
    function start(minutes, asFocus) {
        if (!validMinutes(minutes)) return false;
        const continuingFocus = focus && asFocus === true;
        if (!continuingFocus) endFocus();
        total = Math.round(minutes * 60);
        remaining = total;
        focus = asFocus === true;
        if (focus && !continuingFocus) {
            quietBefore = desiredOption("doNotDisturb") === true;
            quietOwned = desiredOption("shellNotifications") === true && !quietBefore;
            if (quietOwned) theme.setOption("doNotDisturb", true);
        }
        lastTickAt = Date.now();
        endsAt = lastTickAt + total * 1000;
        // Establish the new activity before clearing the old paused/completed
        // one so views never observe a spurious empty state between sessions.
        finished = false;
        paused = false;
        pausedMilliseconds = 0;
        lastWasFocus = false;
        return true;
    }
    function startFocus(minutes) {
        return start(minutes === undefined ? theme.focusMinutes : minutes, true);
    }
    function startBreak(minutes) {
        return start(minutes === undefined ? theme.breakMinutes : minutes, false);
    }
    function pause() {
        if (!running) return;
        tick();
        if (!running) return;
        const left = endsAt - Date.now();
        if (left <= 0) { tick(); return; }
        pausedMilliseconds = left;
        remaining = Math.ceil(left / 1000);
        paused = true;
        endsAt = 0;
    }
    function resume() {
        if (!paused || pausedMilliseconds <= 0) return;
        lastTickAt = Date.now();
        endsAt = lastTickAt + pausedMilliseconds;
        paused = false;
        pausedMilliseconds = 0;
        tick();
    }
    function togglePause() {
        if (paused) resume();
        else pause();
    }
    function add(minutes) {
        if (running) tick();
        if (!active || !validMinutes(minutes)) return;
        // A countdown remains bounded even after many taps on +1 minute.
        const extra = Math.min(Math.round(minutes * 60), 180 * 60 - total);
        if (extra <= 0) return;
        total += extra;
        if (paused) {
            pausedMilliseconds += extra * 1000;
            remaining = Math.ceil(pausedMilliseconds / 1000);
        } else {
            endsAt += extra * 1000;
            tick();
        }
    }
    function cancel() {
        endsAt = 0;
        paused = false;
        pausedMilliseconds = 0;
        lastTickAt = 0;
        remaining = 0;
        total = 0;
        finished = false;
        lastWasFocus = false;
        endFocus();
    }
    function tick(now) {
        if (!running) return;
        const at = typeof now === "number" && Number.isFinite(now) ? now : Date.now();
        // A backwards clock correction must not lengthen the countdown. A
        // forward jump still catches up, including time spent suspended.
        if (lastTickAt > 0 && at < lastTickAt) endsAt -= lastTickAt - at;
        lastTickAt = at;
        const left = Math.max(0, Math.ceil((endsAt - at) / 1000));
        remaining = Math.min(total, left);
        if (left > 0) return;
        lastWasFocus = focus;
        finished = true;
        endsAt = 0;
        endFocus();
        // Completion stays visible until acknowledged or another timer starts.
        completed(lastWasFocus);
    }
    property Timer ticker: Timer {
        interval: 250
        running: countdown.running
        repeat: true
        onTriggered: countdown.tick()
    }
    Component.onDestruction: endFocus()
}
