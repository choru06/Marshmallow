// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell/standalone" as Standalone

// 화면 자판 opening by itself. The compositor's `msg` client is the Process
// stand-in here, so nothing is asked of a real compositor, and the keyboard
// is a stand-in with the members TouchKeyboardControl uses, so nothing is
// typed. The rules themselves are checked in tests/test_touch_keyboard_policy.js.
Item {
    id: root
    width: 400
    height: 300

    Component {
        id: sourceComponent
        Standalone.CompositorInputState {
            standalone: true
            compositor: "marshmallow"
            program: "fixture-compositor"
        }
    }
    Component {
        id: keyboardComponent
        QtObject {
            property bool available: true
            property bool sessionAllowed: true
            property bool shown: false
            property int commits: 0
            function commitComposition() { commits += 1; }
            function show() {
                if (!available || !sessionAllowed) return false;
                shown = true;
                return true;
            }
            function hide() { shown = false; }
            function request(action) {
                if (action === "hide") {
                    shown = false;
                    return "hidden";
                }
                if (!available) return "unavailable";
                if (!sessionAllowed) return "locked";
                shown = action === "toggle" ? !shown : true;
                return shown ? "shown" : "hidden";
            }
        }
    }
    Component {
        id: controlComponent
        Standalone.TouchKeyboardControl {}
    }

    TestCase {
        id: test
        name: "TouchKeyboardAuto"
        when: windowShown
        readonly property string ack: '{"ok":true,"subscribed":true}'

        function init() { failOnWarning(/.?/); }
        // A client's exit is noticed on the next turn; let it finish first.
        function cleanup() { wait(0); }

        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        // Ends a wait now instead of sleeping through it.
        function fire(owner, name) {
            const timer = part(owner, name);
            timer.stop();
            timer.triggered();
        }
        // One line the compositor would print, with only the given values changed.
        function line(head, values) {
            return JSON.stringify(Object.assign({}, head, {tablet_mode: false, touch_present: true,
                pointing: "pointer", text_input_active: false}, values || {}));
        }
        function statusLine(values) { return line({ok: true, version: 1, socket: "fixture"}, values); }
        function inputLine(values) { return line({event: "input"}, values); }
        function makeSource(properties) {
            const source = createTemporaryObject(sourceComponent, root, properties || {wanted: true});
            verify(source);
            return source;
        }
        // A source that has heard the acknowledgement and the first reply.
        function listeningSource(values) {
            const source = makeSource();
            part(source, "compositorInputListener").stdout.read(ack);
            const probe = part(source, "compositorInputProbe");
            verify(probe.running);
            probe.stdout.read(statusLine(values));
            probe.running = false;
            compare(source.phase, "listening");
            return source;
        }
        // One reading, as TouchKeyboardControl gets it from the source.
        function reading(values) {
            return Object.assign({available: true, tabletMode: false, touchPresent: true,
                pointing: "touch", textInputActive: false}, values || {});
        }
        function makeControl(properties) {
            const keyboard = createTemporaryObject(keyboardComponent, root);
            verify(keyboard);
            const control = createTemporaryObject(controlComponent, root,
                Object.assign({keyboard: keyboard, mode: "auto", autoShow: true, inputFacts: reading()}, properties || {}));
            verify(control);
            return control;
        }

        function test_report_is_asked_only_of_the_marshmallow_compositor() {
            const idle = makeSource({wanted: false});
            compare(idle.phase, "idle");
            verify(!part(idle, "compositorInputListener").running);

            const elsewhere = makeSource({wanted: true, compositor: "kwin"});
            verify(!elsewhere.supported);
            compare(elsewhere.phase, "idle");
            verify(!part(elsewhere, "compositorInputListener").running);
            verify(!elsewhere.available);

            const plasma = makeSource({wanted: true, standalone: false});
            verify(!plasma.active);
            verify(!part(plasma, "compositorInputListener").running);
        }

        function test_subscription_then_one_status_reading() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            compare(source.phase, "connecting");
            verify(listener.running);
            compare(listener.command.join(" "), "fixture-compositor msg subscribe");
            verify(!probe.running, "the values are read once the subscription is acknowledged");
            verify(!source.available);

            // Events before the acknowledgement belong to nobody.
            listener.stdout.read(inputLine({pointing: "touch"}));
            verify(!source.available);
            listener.stdout.read(ack);
            verify(probe.running);
            compare(probe.command.join(" "), "fixture-compositor msg status");
            probe.stdout.read(statusLine({pointing: "touch"}));
            probe.running = false;
            compare(source.phase, "listening");
            verify(source.available);
            verify(source.touchPresent);
            compare(source.pointing, "touch");
            verify(!source.textInputActive);
            verify(!source.tabletMode);

            listener.stdout.read(inputLine({pointing: "touch", text_input_active: true, tablet_mode: true}));
            verify(source.textInputActive);
            verify(source.tabletMode);
            // Other events, and lines that are not records, change nothing.
            const before = source.facts;
            listener.stdout.read('{"event":"focus","title":"private","text_input_active":false}');
            listener.stdout.read("not json");
            listener.stdout.read('{"event":"input","pointing":7}');
            compare(source.facts, before);
            // An unknown pointing kind is an ordinary pointer.
            listener.stdout.read(inputLine({pointing: "eye-tracker"}));
            compare(source.pointing, "pointer");
            compare(listener.writes.length, 0, "nothing is written to the compositor");
            compare(probe.writes.length, 0);
        }

        function test_event_newer_than_the_status_reply_wins() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            listener.stdout.read(ack);
            listener.stdout.read(inputLine({pointing: "touch", text_input_active: true}));
            verify(source.textInputActive);
            probe.stdout.read(statusLine({pointing: "pointer", text_input_active: false}));
            probe.running = false;
            compare(source.phase, "listening");
            verify(source.textInputActive, "the reply was already out of date");
            compare(source.pointing, "touch");
        }

        function test_older_compositor_is_not_asked_again() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            listener.stdout.read(ack);
            probe.stdout.read('{"ok":true,"version":1,"socket":"fixture"}');
            compare(source.phase, "unsupported");
            verify(!source.available);
            verify(!listener.running);
            verify(!probe.running);
            wait(0);
            compare(source.phase, "unsupported");
            verify(!part(source, "compositorInputBackoff").running);
        }

        function test_ended_subscription_keeps_the_values_and_starts_again() {
            const source = listeningSource({pointing: "touch", text_input_active: true});
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            listener.running = false;
            tryCompare(source, "phase", "connecting");
            verify(source.available, "a reconnecting client must not make the keyboard flicker");
            verify(source.textInputActive);
            const backoff = part(source, "compositorInputBackoff");
            verify(backoff.running);
            compare(backoff.interval, 1000);
            verify(!listener.running);

            fire(source, "compositorInputBackoff");
            verify(listener.running);
            listener.stdout.read(ack);
            verify(probe.running, "the values are read again after every start");
            probe.stdout.read(statusLine({pointing: "pointer", text_input_active: false}));
            probe.running = false;
            compare(source.phase, "listening");
            verify(!source.textInputActive);
            compare(source.pointing, "pointer");
        }

        function test_report_that_never_worked_is_given_up() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const waits = [1000, 3000, 10000, 30000];
            for (let attempt = 0; attempt < waits.length; attempt++) {
                verify(listener.running, "start " + (attempt + 1));
                listener.stdout.read('{"ok":false,"error":"too many subscribers"}');
                compare(source.phase, "connecting");
                verify(!listener.running);
                compare(part(source, "compositorInputBackoff").interval, waits[attempt]);
                wait(0);
                fire(source, "compositorInputBackoff");
            }
            verify(listener.running);
            // No acknowledgement at all counts the same.
            fire(source, "compositorInputHandshake");
            compare(source.phase, "unavailable");
            verify(!listener.running);
            verify(!part(source, "compositorInputBackoff").running);
            verify(!source.available);
        }

        function test_report_nobody_needs_is_dropped() {
            const source = listeningSource({pointing: "touch"});
            const listener = part(source, "compositorInputListener");
            verify(source.touchPresent);
            source.wanted = false;
            compare(source.phase, "idle");
            verify(!listener.running);
            verify(!source.available);
            verify(!source.touchPresent);
            wait(0);
            compare(source.phase, "idle");
            source.wanted = true;
            compare(source.phase, "connecting");
            verify(listener.running);
        }

        function test_automatic_mode_is_on_only_with_a_touch_screen() {
            const control = makeControl({inputFacts: null});
            const keyboard = control.keyboard;
            verify(control.needsInput);
            verify(!control.active, "no report: no touch screen is known");
            verify(!control.buttonVisible);
            compare(control.request("show"), "disabled");
            verify(!keyboard.shown);

            control.inputFacts = reading({touchPresent: false, pointing: "pointer"});
            verify(!control.active);
            control.inputFacts = reading({pointing: "pointer"});
            verify(control.active);
            verify(!control.buttonVisible, "a mouse user is not left with a floating button");
            control.inputFacts = reading({pointing: "touch"});
            verify(control.buttonVisible);
            control.inputFacts = reading({pointing: "pointer", tabletMode: true});
            verify(control.buttonVisible);
            compare(control.request("show"), "shown");
            verify(!control.buttonVisible, "the keyboard has its own close key");

            control.mode = "off";
            verify(!control.active);
            verify(!control.needsInput);
            compare(control.request("toggle"), "disabled");
        }

        function test_always_on_needs_no_report() {
            const control = makeControl({mode: "on", autoShow: false, inputFacts: null});
            const keyboard = control.keyboard;
            verify(control.active);
            verify(!control.needsInput);
            verify(control.buttonVisible, "also with a mouse or a switch device");
            compare(control.request("toggle"), "shown");
            compare(control.shownBy, "manual");
            compare(control.request("toggle"), "hidden");
            compare(control.shownBy, "");
            keyboard.available = false;
            verify(!control.buttonVisible);
            compare(control.request("show"), "unavailable");
            control.autoShow = true;
            verify(control.needsInput);
        }

        function test_opens_for_a_touched_text_field_and_closes_after_it() {
            const control = makeControl();
            const keyboard = control.keyboard;
            const grace = part(control, "touchKeyboardGrace");
            verify(!keyboard.shown);
            control.inputFacts = reading({textInputActive: true});
            verify(keyboard.shown);
            compare(control.shownBy, "auto");
            compare(keyboard.commits, 1);

            // Moving to another field is shorter than the wait.
            control.inputFacts = reading({textInputActive: false});
            verify(keyboard.shown);
            verify(grace.running);
            control.inputFacts = reading({textInputActive: true});
            verify(!grace.running);
            verify(keyboard.shown);

            control.inputFacts = reading({textInputActive: false});
            verify(grace.running);
            compare(grace.interval, 400);
            fire(control, "touchKeyboardGrace");
            verify(!keyboard.shown);
            compare(control.shownBy, "");
            compare(keyboard.commits, 4, "a syllable is never carried into another field");
        }

        function test_typing_with_a_mouse_opens_nothing_until_touch_is_used() {
            const control = makeControl({inputFacts: reading({pointing: "pointer"})});
            const keyboard = control.keyboard;
            control.inputFacts = reading({pointing: "pointer", textInputActive: true});
            verify(!keyboard.shown);
            control.inputFacts = reading({pointing: "touch", textInputActive: true});
            verify(keyboard.shown);
            compare(control.shownBy, "auto");
        }

        function test_closed_by_hand_stays_closed_for_that_field() {
            const control = makeControl();
            const keyboard = control.keyboard;
            control.inputFacts = reading({textInputActive: true});
            verify(keyboard.shown);
            // The keyboard's own close key.
            keyboard.hide();
            compare(control.shownBy, "");
            control.inputFacts = reading({pointing: "pointer", textInputActive: true});
            control.inputFacts = reading({pointing: "touch", textInputActive: true});
            verify(!keyboard.shown, "the user closed it for this field");
            control.inputFacts = reading({textInputActive: false});
            control.inputFacts = reading({textInputActive: true});
            verify(keyboard.shown, "a newly touched field opens it again");
        }

        function test_opened_by_hand_is_never_closed_from_here() {
            const control = makeControl();
            const keyboard = control.keyboard;
            const grace = part(control, "touchKeyboardGrace");
            compare(control.request("show"), "shown");
            compare(control.shownBy, "manual");
            control.inputFacts = reading({textInputActive: true});
            control.inputFacts = reading({textInputActive: false});
            verify(!grace.running);
            verify(keyboard.shown);

            // Asked for while it was up by itself: it is the user's from then on.
            compare(control.request("hide"), "hidden");
            control.inputFacts = reading({textInputActive: true});
            compare(control.shownBy, "auto");
            compare(control.request("show"), "shown");
            compare(control.shownBy, "manual");
            control.inputFacts = reading({textInputActive: false});
            verify(!grace.running);
            verify(keyboard.shown);
        }

        function test_switch_for_opening_by_itself_is_respected() {
            const control = makeControl({autoShow: false});
            const keyboard = control.keyboard;
            control.inputFacts = reading({textInputActive: true});
            verify(!keyboard.shown);
            verify(control.buttonVisible, "it can still be opened by hand");
            compare(keyboard.commits, 1);

            control.autoShow = true;
            verify(!keyboard.shown, "only a newly touched field opens it");
            control.inputFacts = reading({textInputActive: false});
            control.inputFacts = reading({textInputActive: true});
            verify(keyboard.shown);
            // Switched off while it is up: it stays, as if opened by hand.
            control.autoShow = false;
            compare(control.shownBy, "manual");
            control.inputFacts = reading({textInputActive: false});
            verify(!part(control, "touchKeyboardGrace").running);
            verify(keyboard.shown);
        }

        function test_locked_session_and_starting_helper_only_delay_it() {
            const control = makeControl();
            const keyboard = control.keyboard;
            keyboard.sessionAllowed = false;
            verify(!control.buttonVisible);
            control.inputFacts = reading({textInputActive: true});
            verify(!keyboard.shown);
            keyboard.sessionAllowed = true;
            verify(keyboard.shown, "opened as soon as it could");
            compare(control.shownBy, "auto");

            const later = makeControl();
            later.keyboard.available = false;
            later.inputFacts = reading({textInputActive: true});
            verify(!later.keyboard.shown);
            // The field is gone before the helper is ready: nothing is owed.
            later.inputFacts = reading({textInputActive: false});
            later.keyboard.available = true;
            verify(!later.keyboard.shown);
        }
    }
}
