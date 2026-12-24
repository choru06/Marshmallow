// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "CompositorInputFacts.js" as Facts

// What the Marshmallow compositor reports about input: tablet mode, whether a
// touch screen is connected, what the user last pointed with, and whether a
// text field has focus. Other compositors, and other sessions, are never
// asked; there `available` stays false and nothing else changes.
//
// It uses the compositor's own client. `msg subscribe` stays running and
// prints one JSON line per change. A new subscriber is not told the current
// values, so once the subscription is acknowledged `msg status` is read once.
// A subscription that ends is started again after a wait, and the values are
// read again each time. Until then the last known values stay: a keyboard
// must not flicker because a client reconnects.
//
// The same subscription also says which modifiers sticky keys is holding
// (`sticky`) and which button mouse keys act on or keep down (`mouse`). Those
// readings are not kept across a lost subscription: a modifier or a button
// shown as held when nobody can confirm it would be worse than none.
//
// Nothing is written to the compositor and nothing it prints is logged. The
// same lines carry window titles and app ids; only the four values, the
// names of held modifiers and the names of mouse buttons are read.
Scope {
    id: source
    property bool standalone: Quickshell.env("MARSHMALLOW_STANDALONE") === "1"
    property string compositor: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    // The session exports the compositor it started; PATH is the fallback.
    property string program: Quickshell.env("MARSHMALLOW_COMPOSITOR_BIN") || "marshmallow-compositor"
    // Someone needs the report. Nothing runs otherwise.
    property bool wanted: false
    readonly property bool supported: Facts.supported(standalone, compositor)
    readonly property bool active: wanted && supported

    // One consistent reading, replaced as a whole. Readers that combine
    // several values should bind to this object, not to the members below.
    property var facts: Facts.initial()
    // True once a reply contained all four values.
    readonly property bool available: facts.available
    readonly property bool tabletMode: facts.tabletMode
    readonly property bool touchPresent: facts.touchPresent
    // "pointer", "touch" or "pen".
    readonly property string pointing: facts.pointing
    readonly property bool textInputActive: facts.textInputActive
    // Sticky keys: {enabled, latched: [names], locked: [names]}, replaced as a
    // whole. Off until the compositor says otherwise; an older compositor
    // never does.
    property var sticky: Facts.stickyOff()
    // Mouse keys: {enabled, button, held: [names]}, replaced as a whole and
    // off in the same cases.
    property var mouse: Facts.mouseOff()

    // "idle", "connecting" (also while waiting to try again), "listening",
    // "unsupported" (an older compositor) or "unavailable" (never answered).
    property string phase: "idle"
    // Starts so far without a stable run, and the current start.
    property int attempt: 0
    property int generation: 0
    // The subscription was acknowledged; its events are in order from here.
    property bool subscribed: false
    // An event of this subscription already carried all four values. It is
    // newer than a status reply that is still on its way.
    property bool eventSeen: false
    // The same for a sticky keys event, and for a mouse keys event.
    property bool stickySeen: false
    property bool mouseSeen: false
    property bool replied: false
    property int handshakeMs: 5000
    property int stableMs: 30000

    // Start only once every property (the program path too) is set.
    property bool completed: false
    onActiveChanged: {
        if (!completed) return;
        if (active) begin();
        else retire();
    }
    Component.onCompleted: {
        completed = true;
        if (active) begin();
    }

    function adopt(next) {
        if (!Facts.same(facts, next)) facts = next;
    }
    function adoptSticky(next) {
        if (!Facts.sameSticky(sticky, next)) sticky = next;
    }
    function adoptMouse(next) {
        if (!Facts.sameMouse(mouse, next)) mouse = next;
    }
    function stopClients() {
        if (probe.running) probe.running = false;
        if (listener.running) listener.running = false;
    }
    function begin() {
        if (phase !== "idle") return;
        attempt = 0;
        phase = "connecting";
        // A client that is still going away is replaced by the retry timer.
        if (listener.running || probe.running) {
            backoff.interval = 500;
            backoff.restart();
        } else launch();
    }
    function launch() {
        if (!active || phase !== "connecting" || listener.running || probe.running) return;
        const command = Facts.command(source.program, "subscribe");
        if (!command) {
            phase = "unavailable";
            return;
        }
        ++generation;
        subscribed = false;
        eventSeen = false;
        stickySeen = false;
        mouseSeen = false;
        replied = false;
        listener.command = command;
        handshake.restart();
        listener.running = true;
    }
    function relaunch() {
        if (!active || phase !== "connecting") return;
        if (listener.running || probe.running) {
            // The previous clients ignored the polite stop.
            for (const client of [listener, probe]) {
                const pid = client.processId;
                if (client.running && Number.isSafeInteger(pid) && pid > 0) client.signal(9);
            }
            backoff.interval = 500;
            backoff.restart();
            return;
        }
        launch();
    }
    function retire() {
        ++generation;
        handshake.stop();
        backoff.stop();
        stable.stop();
        attempt = 0;
        phase = "idle";
        stopClients();
        // A report nobody follows any more is not a report.
        adopt(Facts.initial());
        adoptSticky(Facts.stickyOff());
        adoptMouse(Facts.mouseOff());
    }
    // The subscription did not start, was refused or ended. The last known
    // values stay while it is tried again; held modifiers do not.
    function failed() {
        handshake.stop();
        stable.stop();
        adoptSticky(Facts.stickyOff());
        adoptMouse(Facts.mouseOff());
        const delay = Facts.retryDelay(attempt, facts.available);
        if (delay < 0) {
            backoff.stop();
            phase = "unavailable";
        } else {
            attempt += 1;
            phase = "connecting";
            backoff.interval = delay;
            backoff.restart();
        }
        stopClients();
    }
    // The compositor answers but does not report input. A newer one would
    // start this shell again, so it is not asked a second time.
    function unsupported() {
        handshake.stop();
        stable.stop();
        backoff.stop();
        phase = "unsupported";
        stopClients();
        adopt(Facts.initial());
        adoptSticky(Facts.stickyOff());
        adoptMouse(Facts.mouseOff());
    }
    function exited(launched) {
        if (launched !== generation || listener.running || backoff.running) return;
        if (phase === "connecting" || phase === "listening") failed();
    }
    // The status client ended. Without a reply the values are still unknown.
    function probeEnded(launched) {
        if (launched !== generation || probe.running || backoff.running) return;
        if (phase === "connecting" && subscribed && !replied) failed();
    }
    // One line of `msg subscribe`.
    function heard(line) {
        if (!listener.running || backoff.running || (phase !== "connecting" && phase !== "listening")) return;
        const record = Facts.event(line);
        if (record.kind === "subscribed") {
            if (phase === "connecting" && !subscribed) {
                subscribed = true;
                ask();
            }
        } else if (record.kind === "refused") {
            if (!subscribed) failed();
        } else if (record.kind === "input" && subscribed) {
            if (record.complete) eventSeen = true;
            adopt(Facts.merge(facts, record.values));
        } else if (record.kind === "sticky" && subscribed) {
            stickySeen = true;
            adoptSticky(record.sticky);
        } else if (record.kind === "mouse" && subscribed) {
            mouseSeen = true;
            adoptMouse(record.mouse);
        }
    }
    function ask() {
        const command = Facts.command(source.program, "status");
        if (!command || probe.running) {
            failed();
            return;
        }
        probe.command = command;
        probe.running = true;
    }
    // The reply of `msg status`: one line.
    function answered(line) {
        if (!probe.running || backoff.running || phase !== "connecting" || !subscribed || replied) return;
        replied = true;
        const record = Facts.status(line);
        if (record.kind === "unsupported") {
            unsupported();
            return;
        }
        if (record.kind !== "facts") {
            failed();
            return;
        }
        if (!eventSeen) adopt(Facts.merge(facts, record.values));
        if (!stickySeen) adoptSticky(Facts.stickyStatus(line));
        if (!mouseSeen) adoptMouse(Facts.mouseStatus(line));
        handshake.stop();
        phase = "listening";
        stable.restart();
    }

    Process {
        id: listener
        objectName: "compositorInputListener"
        stdout: SplitParser { onRead: line => source.heard(line) }
        // A client retired with its owner has nothing left to report.
        onRunningChanged: if (!running && source.phase !== "idle") {
            const launched = source.generation;
            Qt.callLater(() => source.exited(launched));
        }
    }
    Process {
        id: probe
        objectName: "compositorInputProbe"
        stdout: SplitParser { onRead: line => source.answered(line) }
        onRunningChanged: if (!running && source.phase !== "idle") {
            const launched = source.generation;
            Qt.callLater(() => source.probeEnded(launched));
        }
    }
    // No acknowledgement or no status reply: this start is not going to work.
    Timer {
        id: handshake
        objectName: "compositorInputHandshake"
        interval: source.handshakeMs
        onTriggered: if (source.phase === "connecting" && !backoff.running) source.failed()
    }
    Timer {
        id: backoff
        objectName: "compositorInputBackoff"
        onTriggered: source.relaunch()
    }
    // Only a subscription that stayed up earns short waits again.
    Timer {
        id: stable
        objectName: "compositorInputStable"
        interval: source.stableMs
        onTriggered: source.attempt = 0
    }
}
