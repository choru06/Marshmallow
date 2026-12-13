// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "ReducedMotionLogic.js" as Logic
import ".." as Shell

// The Marshmallow compositor draws its own animations (window open and close,
// viewport, workspace switch, overview). This keeps them in step with the
// shell's motion settings: it asks the compositor once when the shell starts
// and again whenever the answer changes. A restarted compositor starts this
// shell again, so that case is the start-up request.
//
// The request is the compositor's documented `msg action <name>` client. Its
// override is not saved anywhere; the shell's settings stay the only source.
// Other compositors are never asked, and a failed request is never shown: the
// setting still applies to everything the shell itself draws.
Scope {
    id: sync
    property var theme: null
    property bool standalone: Quickshell.env("MARSHMALLOW_STANDALONE") === "1"
    property string compositor: Quickshell.env("MARSHMALLOW_COMPOSITOR") || ""
    // The session exports the compositor it started; PATH is the fallback.
    property string program: Quickshell.env("MARSHMALLOW_COMPOSITOR_BIN") || "marshmallow-compositor"
    property var retryDelaysMs: Logic.retryDelaysMs

    readonly property bool supported: Logic.supported(standalone, compositor)
    // "" while there is nothing to ask (see ReducedMotionLogic.js).
    readonly property string wanted: Logic.wantedAction(supported, !!theme && theme.settingsLoaded === true,
        theme ? theme.animationsEnabled : true, theme ? theme.reducedMotion : false)
    // The action the compositor last confirmed; "" when that is not known.
    property string applied: ""
    // The action of the request that is running now.
    property string sending: ""
    property int failures: 0
    // A retry is scheduled. Kept apart from the timer's own "running", which
    // the timer's handler must not depend on when it asks again.
    property bool waiting: false
    // Every retry was refused. Only a changed setting asks again.
    property bool stalled: false

    onWantedChanged: {
        failures = 0;
        stalled = false;
        waiting = false;
        retry.stop();
        Qt.callLater(reconcile);
    }
    Component.onCompleted: reconcile()

    function reconcile() {
        if (!wanted || wanted === applied || stalled || waiting || request.running) return;
        const command = Logic.command(program, wanted);
        if (!command) return;
        sending = wanted;
        if (!request.start(command)) sending = "";
    }
    function finish(result) {
        const sent = sending;
        sending = "";
        if (Logic.accepted(result, sent)) {
            applied = sent;
            failures = 0;
        } else {
            // A request that timed out may still have been carried out, so
            // what the compositor holds is unknown until one is confirmed.
            applied = "";
            failures += 1;
            const delay = Logic.retryDelay(retryDelaysMs, failures);
            if (delay <= 0) {
                stalled = true;
                return;
            }
            waiting = true;
            retry.interval = delay;
            retry.restart();
            return;
        }
        // The setting may have changed while the request was running.
        Qt.callLater(reconcile);
    }

    Shell.BridgeProcess {
        id: request
        objectName: "reducedMotionRequest"
        timeoutMs: 5000
        onFinished: result => sync.finish(result)
    }
    Timer {
        id: retry
        objectName: "reducedMotionRetry"
        onTriggered: {
            sync.waiting = false;
            sync.reconcile();
        }
    }
}
