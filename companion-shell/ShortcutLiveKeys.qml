// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "ShortcutBinds.js" as Binds

// The keys the Marshmallow compositor matches right now, for the shortcut
// guide. Asked once each time the guide comes into view, and again when the
// guide itself has changed a key (refresh), with the compositor's own client
// (`msg binds`), so a key the user changed in the compositor's settings is
// what the guide shows. Other compositors have no such request and are never
// asked.
//
// Read only: nothing is written to the compositor, and nothing it prints is
// logged. Whenever there is no usable answer (an older compositor, no reply in
// time, a reply that is not the expected one) `live` is null and the guide
// keeps the built-in list.
Scope {
    id: source
    // The compositor the session's login profile was generated for.
    property string backend: ""
    // The session exports the compositor it started; PATH is the fallback.
    property string program: Quickshell.env("MARSHMALLOW_COMPOSITOR_BIN") || "marshmallow-compositor"
    // The guide is on screen. Nothing runs otherwise.
    property bool wanted: false
    readonly property bool supported: backend === "marshmallow"
    readonly property bool active: wanted && supported

    // ShortcutBinds.parse() of the last answer. While the guide is asked
    // again the previous answer stays, so the list does not jump.
    property var live: null
    // "idle" (not asked), "asking", "known" or "unavailable".
    property string phase: "idle"
    property int timeoutMs: 4000
    property int drainMs: 500

    // Start only once every property (the program path too) is set.
    property bool completed: false
    onActiveChanged: {
        if (!completed) return;
        if (active) ask();
        else retire();
    }
    Component.onCompleted: {
        completed = true;
        if (active) ask();
    }

    function ask() {
        if (!active) return;
        phase = "asking";
        // An answer nobody waited for is on its way out; ask after it.
        if (client.busy) client.again = true;
        else launch();
    }
    // Asks again now: the guide itself has just changed a key. An answer that
    // is still on its way was read before the change, so it is not used.
    function refresh() {
        if (!active) return;
        if (!client.busy) {
            ask();
            return;
        }
        phase = "asking";
        client.discard = true;
        client.again = true;
        if (client.running) client.running = false;
    }
    function launch() {
        const command = Binds.command(source.program);
        // A client that outlived its deadline is still going away.
        if (!command || client.running) {
            live = null;
            phase = "unavailable";
            return;
        }
        client.reply = "";
        client.outputDone = false;
        client.exitDone = false;
        client.exitCode = -1;
        client.discard = false;
        client.again = false;
        client.busy = true;
        client.command = command;
        deadline.restart();
        client.running = true;
    }
    function retire() {
        client.again = false;
        if (client.busy) {
            client.discard = true;
            if (client.running) client.running = false;
        }
        phase = "idle";
        // Another compositor's keys are not these.
        if (!supported) live = null;
    }
    function finish() {
        if (!client.busy) return;
        deadline.stop();
        drain.stop();
        const discard = client.discard, again = client.again;
        const parsed = !discard && client.exitCode === 0 ? Binds.parse(Binds.replyLine(client.reply)) : null;
        client.busy = false;
        client.reply = "";
        client.discard = false;
        client.again = false;
        if (discard) {
            // The client that just ended is released on the next turn.
            if (again) Qt.callLater(source.resume);
            return;
        }
        live = parsed;
        phase = parsed ? "known" : "unavailable";
    }
    function resume() {
        if (active && phase === "asking" && !client.busy) launch();
    }

    Process {
        id: client
        objectName: "shortcutLiveClient"
        property string reply: ""
        property bool busy: false
        property bool outputDone: false
        property bool exitDone: false
        property int exitCode: -1
        // The guide went away while this was running.
        property bool discard: false
        // The guide came back before it ended.
        property bool again: false
        stdout: StdioCollector {
            onStreamFinished: {
                if (!client.busy || client.outputDone) return;
                client.reply = text;
                client.outputDone = true;
                if (client.exitDone) source.finish();
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (!client.busy || client.exitDone) return;
            client.exitCode = exitStatus === 0 ? exitCode : -1;
            client.exitDone = true;
            if (client.outputDone || client.exitCode !== 0) source.finish();
            else drain.restart();
        }
    }
    // The last output can arrive after the exit; wait for it a little.
    Timer {
        id: drain
        objectName: "shortcutLiveDrain"
        interval: source.drainMs
        onTriggered: source.finish()
    }
    // A compositor that does not answer leaves the built-in list in place.
    Timer {
        id: deadline
        objectName: "shortcutLiveDeadline"
        interval: source.timeoutMs
        onTriggered: {
            if (!client.busy) return;
            client.reply = "";
            client.outputDone = true;
            client.exitDone = true;
            client.exitCode = -1;
            if (client.running) client.running = false;
            source.finish();
        }
    }
}
