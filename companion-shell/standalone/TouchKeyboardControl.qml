// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "TouchKeyboardPolicy.js" as Policy

// Decides whether the app keyboard is on, opens and closes it by itself and
// says when its corner button shows. The rules are TouchKeyboardPolicy.js;
// this only hands them the current inputs and does what they answer.
//
// It never types and never sees what is typed.
Scope {
    id: control
    // TouchKeyboardState, or a stand-in with available, sessionAllowed, shown,
    // show(), hide(), request(action) and commitComposition().
    property var keyboard: null
    // The setting: "auto", "on" or "off".
    property string mode: "off"
    // The setting "글 입력란을 누르면 자동으로 띄우기".
    property bool autoShow: false
    // One reading of CompositorInputState (its `facts`), or null without it.
    property var inputFacts: null
    property int graceMs: Policy.hideGraceMs

    // Everything the rules look at, as one object, so that a change of
    // several values at once is one step and not several half-updated ones.
    readonly property var facts: Policy.facts({
        mode: control.mode,
        autoShow: control.autoShow,
        available: !!control.inputFacts && control.inputFacts.available === true,
        tabletMode: !!control.inputFacts && control.inputFacts.tabletMode === true,
        touchPresent: !!control.inputFacts && control.inputFacts.touchPresent === true,
        pointing: control.inputFacts ? control.inputFacts.pointing : "pointer",
        textInputActive: !!control.inputFacts && control.inputFacts.textInputActive === true,
        locked: !control.keyboard || control.keyboard.sessionAllowed !== true,
        helperReady: !!control.keyboard && control.keyboard.available === true
    })
    // The rules' own memory (who opened the keyboard, what is still owed).
    property var policy: Policy.initial()

    // The setting's effective state. The helper runs only while this is true.
    readonly property bool active: Policy.enabled(facts)
    // Whether the compositor's input report is worth asking for.
    readonly property bool needsInput: Policy.needsInput(mode, autoShow)
    readonly property bool buttonVisible: Policy.buttonVisible(facts, !!keyboard && keyboard.shown === true)
    // "" while hidden, "auto" when it opened by itself, "manual" otherwise.
    readonly property string shownBy: policy.shownBy

    // Not notifying: a step that is running, and what it must still look at.
    readonly property var gate: ({busy: false, applying: false, queue: []})
    property bool completed: false
    onFactsChanged: if (completed) dispatch("")
    Component.onCompleted: {
        completed = true;
        dispatch("");
    }

    // One step of the rules. Steps asked for while one is running (a show or
    // hide answers with change signals) wait their turn.
    function dispatch(event) {
        gate.queue.push(event);
        if (gate.busy) return;
        gate.busy = true;
        try {
            // Each step can ask for at most one more; the bound is a safeguard.
            for (let rounds = 0; gate.queue.length > 0 && rounds < 32; rounds++) {
                const result = Policy.step(policy, facts, gate.queue.shift());
                policy = result.state;
                perform(result.effects);
            }
        } finally {
            gate.queue.length = 0;
            gate.busy = false;
        }
    }
    function perform(effects) {
        if (policy.grace) {
            if (!grace.running) grace.restart();
        } else grace.stop();
        if (!keyboard) return;
        if (effects.commit) keyboard.commitComposition();
        if (!effects.show && !effects.hide) return;
        gate.applying = true;
        try {
            if (effects.show) keyboard.show();
            else keyboard.hide();
        } finally {
            gate.applying = false;
        }
        // The keyboard has the last word on whether it is up.
        const shown = keyboard.shown === true;
        if (shown !== (policy.shownBy !== "")) gate.queue.push(shown ? "shown" : "hidden");
    }

    // show, hide or toggle from the shell's IPC handler. The answers are the
    // keyboard's own, and "disabled" while the setting leaves it off.
    function request(action) {
        if (!keyboard || !active) return "disabled";
        const wasShown = keyboard.shown === true;
        let reply = "";
        gate.applying = true;
        try {
            reply = keyboard.request(action);
        } finally {
            gate.applying = false;
        }
        // An explicit request is the user's, also when nothing changed: a
        // keyboard that opened by itself and is then asked for stays.
        if (reply === "shown") dispatch("shown");
        else if (wasShown && keyboard.shown !== true) dispatch("hidden");
        return reply;
    }

    Connections {
        target: control.keyboard
        ignoreUnknownSignals: true
        // The corner button, the keyboard's own close key, the lock screen
        // and a helper that went away all end up here.
        function onShownChanged() {
            if (!control.gate.applying) control.dispatch(control.keyboard.shown === true ? "shown" : "hidden");
        }
    }
    // A keyboard that opened by itself closes this long after the text field
    // lost focus, unless another field has it by then.
    Timer {
        id: grace
        objectName: "touchKeyboardGrace"
        interval: control.graceMs
        onTriggered: control.dispatch("grace")
    }
}
