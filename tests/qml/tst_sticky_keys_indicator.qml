// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell/standalone" as Standalone

// The sticky keys pill, and the readings it shows (sticky keys and mouse keys). The compositor's `msg`
// client is the Process stand-in here, so nothing is asked of a real
// compositor; the tests print what `msg subscribe` and `msg status` would
// print. How a line is read is checked in tests/test_compositor_input_facts.js,
// what the pill says in tests/test_sticky_keys_logic.js. The window that
// carries the pill (StickyKeysHost.qml) needs a layer shell and is pinned by
// source in the latter.
Item {
    id: root
    width: 400
    height: 300

    // Not named `palette`: an Item has one of its own.
    QtObject {
        id: swatch
        property color card: "#fff0f0"
        property color tint: "#f5d1d8"
        property color ink: "#493239"
        property color stroke: "#cba4af"
        property bool highContrast: false
        property bool motionEnabled: false
        property bool reducedMotion: false
        property string fontFamily: "sans"
        property var typeScale: ({caption: 13, control: 15, body: 16})
        function fontAxes(weight) { return {}; }
        function duration(ms) { return motionEnabled ? ms : 0; }
    }
    // What is under the pill on screen: it must still get every press.
    MouseArea {
        id: under
        anchors.fill: parent
        property int presses: 0
        onPressed: presses += 1
    }
    Component {
        id: pillComponent
        Standalone.StickyKeysIndicator {
            x: 40
            y: 20
            width: implicitWidth
            height: implicitHeight
            theme: swatch
        }
    }
    Component {
        id: sourceComponent
        Standalone.CompositorInputState {
            standalone: true
            compositor: "marshmallow"
            program: "fixture-compositor"
        }
    }

    TestCase {
        id: test
        name: "StickyKeysIndicator"
        when: windowShown
        readonly property string ack: '{"ok":true,"subscribed":true}'
        readonly property string off: '{"enabled":false,"latched":[],"locked":[]}'
        readonly property string mouseOff: '{"enabled":false,"button":"left","held":[]}'

        function init() {
            failOnWarning(/.?/);
            swatch.highContrast = false;
            swatch.motionEnabled = false;
            swatch.reducedMotion = false;
            under.presses = 0;
            root.forceActiveFocus(Qt.OtherFocusReason);
        }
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
        function held(latched, locked) { return {enabled: true, latched: latched || [], locked: locked || []}; }
        // Mouse keys on, acting on `button` and keeping `down` pressed.
        function keypad(button, down) { return {enabled: true, button: button || "left", held: down || []}; }
        function makePill(sticky) {
            const pill = createTemporaryObject(pillComponent, root, sticky === undefined ? {} : {sticky: sticky});
            verify(pill);
            return pill;
        }
        function names(pill) { return pill.entries.map(entry => entry.name); }
        // True when the item or anything in it can be reached with Tab.
        function reachable(item) {
            if (item.activeFocusOnTab === true) return true;
            for (let i = 0; i < item.children.length; i++)
                if (reachable(item.children[i])) return true;
            return false;
        }

        // The lines the compositor would print.
        function statusLine(sticky) {
            const reply = {ok: true, version: 1, socket: "fixture", tablet_mode: false, touch_present: true,
                           pointing: "pointer", text_input_active: false};
            if (sticky !== undefined) reply.sticky_keys = sticky;
            return JSON.stringify(reply);
        }
        function stickyLine(sticky) { return JSON.stringify(Object.assign({event: "sticky_keys"}, sticky)); }
        function mouseLine(mouse) { return JSON.stringify(Object.assign({event: "mouse_keys"}, mouse)); }
        // The status reply for both readings.
        function fullStatusLine(sticky, mouse) {
            const reply = JSON.parse(statusLine(sticky));
            reply.mouse_keys = mouse;
            return JSON.stringify(reply);
        }
        function mouseReading(source) { return JSON.stringify(source.mouse); }
        function reading(source) { return JSON.stringify(source.sticky); }
        function makeSource(properties) {
            const source = createTemporaryObject(sourceComponent, root, properties || {wanted: true});
            verify(source);
            return source;
        }
        // A source that has heard the acknowledgement and the first reply.
        function listeningSource(sticky) {
            const source = makeSource();
            part(source, "compositorInputListener").stdout.read(ack);
            const probe = part(source, "compositorInputProbe");
            verify(probe.running);
            probe.stdout.read(statusLine(sticky));
            probe.running = false;
            compare(source.phase, "listening");
            return source;
        }

        function test_hidden_until_sticky_keys_holds_something() {
            const pill = makePill();
            verify(!pill.visible && !pill.shown, "nothing is known yet");
            compare(pill.Accessible.name, "");
            pill.sticky = held();
            verify(!pill.visible, "on, but nothing is held");
            // Off is off, whatever else the reading says.
            pill.sticky = {enabled: false, latched: ["shift"], locked: ["ctrl"]};
            verify(!pill.visible);
            pill.sticky = "shift";
            verify(!pill.visible);

            pill.sticky = held(["shift"]);
            verify(pill.visible && pill.shown);
            compare(names(pill), ["shift"]);
            const shift = part(pill, "stickyKey-shift");
            compare(shift.modelData.text, "Shift");
            verify(!shift.locked);
            compare(pill.Accessible.name, "고정 키: Shift 눌림");

            pill.sticky = held([], ["shift"]);
            compare(part(pill, "stickyKey-shift").modelData.text, "Shift 고정");
            compare(pill.Accessible.name, "고정 키: Shift 고정");

            pill.sticky = held();
            verify(!pill.visible && !pill.shown);
            compare(pill.Accessible.name, "");
        }

        function test_mouse_keys_show_a_button_kept_down_and_a_button_other_than_the_left() {
            const pill = makePill();
            pill.mouse = keypad();
            verify(!pill.visible && !pill.shown, "on with the left button and nothing kept down: nothing to tell");
            compare(pill.Accessible.name, "");

            pill.mouse = keypad("left", ["left"]);
            verify(pill.visible && pill.shown);
            compare(names(pill), ["mouse-left"]);
            const left = part(pill, "stickyKey-mouse-left");
            compare(left.modelData.text, "왼쪽 버튼 고정");
            verify(left.locked, "kept down is told like a locked modifier");
            compare(pill.Accessible.name, "마우스 키: 왼쪽 버튼 고정");

            pill.mouse = keypad("right");
            compare(names(pill), ["mouse-right"]);
            const right = part(pill, "stickyKey-mouse-right");
            compare(right.modelData.text, "오른쪽 버튼");
            verify(!right.locked);
            compare(pill.Accessible.name, "마우스 키: 오른쪽 버튼 선택");

            // Held modifiers come first, mouse keys after them, in one pill.
            pill.sticky = held(["shift"]);
            pill.mouse = keypad("right", ["left"]);
            compare(names(pill), ["shift", "mouse-left", "mouse-right"]);
            compare(pill.Accessible.name, "고정 키: Shift 눌림. 마우스 키: 왼쪽 버튼 고정, 오른쪽 버튼 선택");
            const body = part(pill, "stickyKeysPill");
            tryVerify(() => pill.implicitWidth === body.width && body.width <= root.width, 2000, "the pill still fits");

            // Off is off, whatever else the reading says.
            pill.mouse = {enabled: false, button: "right", held: ["left"]};
            compare(names(pill), ["shift"]);
            pill.mouse = "left";
            compare(names(pill), ["shift"]);
            pill.sticky = held();
            verify(!pill.visible && !pill.shown);
        }

        function test_mouse_keys_come_over_the_same_subscription() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            compare(mouseReading(source), mouseOff);
            // Before the acknowledgement an event belongs to nobody.
            listener.stdout.read(mouseLine(keypad("right")));
            compare(mouseReading(source), mouseOff);
            listener.stdout.read(ack);
            verify(probe.running);
            probe.stdout.read(fullStatusLine(held(["shift"]), keypad("right", ["right"])));
            probe.running = false;
            compare(source.phase, "listening");
            compare(mouseReading(source), '{"enabled":true,"button":"right","held":["right"]}');
            compare(reading(source), '{"enabled":true,"latched":["shift"],"locked":[]}', "sticky keys come from the same reply");

            const pill = makePill();
            pill.sticky = Qt.binding(() => source.sticky);
            pill.mouse = Qt.binding(() => source.mouse);
            compare(names(pill), ["shift", "mouse-right"]);
            verify(part(pill, "stickyKey-mouse-right").locked);
            // From here every change is one line of the same subscription.
            listener.stdout.read(mouseLine(keypad("right")));
            compare(mouseReading(source), '{"enabled":true,"button":"right","held":[]}');
            verify(!part(pill, "stickyKey-mouse-right").locked, "let go, the right button is still the chosen one");
            // Each reading changes only with its own event.
            const before = source.mouse;
            listener.stdout.read(stickyLine(held()));
            listener.stdout.read('{"event":"input","pointing":"touch","button":"middle","held":["left"]}');
            compare(source.mouse, before);
            compare(names(pill), ["mouse-right"]);
            const sticky = source.sticky;
            listener.stdout.read(mouseLine(keypad("left")));
            compare(source.sticky, sticky);
            verify(!pill.visible, "the left button and nothing kept down");

            // A lost subscription keeps no button down either.
            listener.stdout.read(mouseLine(keypad("left", ["left"])));
            verify(pill.visible);
            listener.running = false;
            tryCompare(source, "phase", "connecting");
            compare(mouseReading(source), mouseOff, "a button nobody can confirm is not shown as kept down");
            verify(!pill.visible);
            compare(listener.writes.length, 0, "nothing is written to the compositor");
        }

        function test_a_mouse_keys_event_newer_than_the_status_reply_wins() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            listener.stdout.read(ack);
            listener.stdout.read(mouseLine(keypad("middle")));
            probe.stdout.read(fullStatusLine(held(), keypad("right", ["right"])));
            probe.running = false;
            compare(source.phase, "listening");
            compare(mouseReading(source), '{"enabled":true,"button":"middle","held":[]}', "the reply was already out of date");
            // An older compositor says nothing about mouse keys: off.
            const older = listeningSource(held(["shift"]));
            compare(mouseReading(older), mouseOff);
            compare(reading(older), '{"enabled":true,"latched":["shift"],"locked":[]}');
        }

        function test_it_lists_every_held_modifier_in_one_order() {
            // The compositor's order, whatever order they were pressed in.
            const pill = makePill(held(["alt", "shift"], ["super", "ctrl"]));
            compare(names(pill), ["shift", "ctrl", "alt", "super"]);
            compare(pill.Accessible.name, "고정 키: Shift 눌림, Ctrl 고정, Alt 눌림, Super 고정");
            const texts = {shift: "Shift", ctrl: "Ctrl 고정", alt: "Alt", super: "Super 고정"};
            let right = -1;
            for (const name of names(pill)) {
                const cap = part(pill, "stickyKey-" + name);
                compare(cap.modelData.text, texts[name]);
                // Left to right in that order, none on top of another.
                const left = cap.mapToItem(pill, 0, 0).x;
                verify(left >= right, name + " starts after the one before it");
                right = left + cap.width;
            }
            // Locked is told by its word and its weight, not by colour alone.
            verify(part(pill, "stickyKey-ctrl").border.width > part(pill, "stickyKey-shift").border.width);

            // All seven still make one small line.
            pill.sticky = held(["shift", "ctrl", "alt", "super", "altgr", "meta", "hyper"]);
            compare(names(pill).length, 7);
            const body = part(pill, "stickyKeysPill");
            tryVerify(() => pill.implicitWidth === body.width && body.width > 100 && body.width <= root.width
                      && pill.implicitHeight === 40, 2000, "the pill is as wide as what it lists");
            // A name the shell does not know is not shown as a key.
            pill.sticky = held(["shift", "capslock"], ["fn"]);
            compare(names(pill), ["shift"]);
        }

        function test_it_takes_neither_the_keyboard_nor_a_press() {
            const pill = makePill(held(["shift"], ["ctrl"]));
            tryVerify(() => pill.width > 60 && pill.height === 40, 2000, "the pill has its size");
            verify(!reachable(pill), "nothing in it is a stop for Tab");
            keyClick(Qt.Key_Tab);
            verify(!pill.activeFocus, "Tab does not land on it");
            keyClick(Qt.Key_Space);
            keyClick(Qt.Key_Return);
            verify(pill.visible, "no key dismisses it");

            // A press on it lands on whatever is underneath.
            mouseClick(pill);
            compare(under.presses, 1);
            mouseClick(part(pill, "stickyKey-ctrl"));
            compare(under.presses, 2);
            const finger = touchEvent(pill);
            finger.press(0, pill, pill.width / 2, pill.height / 2).commit();
            finger.release(0, pill, pill.width / 2, pill.height / 2).commit();
            tryCompare(under, "presses", 3);
            verify(!pill.activeFocus && pill.visible);
            compare(pill.Accessible.name, "고정 키: Shift 눌림, Ctrl 고정");
        }

        function test_a_change_draws_the_eye_once_unless_motion_is_reduced() {
            swatch.motionEnabled = true;
            const pill = makePill();
            const body = part(pill, "stickyKeysPill");
            verify(!pill.pulsing);
            pill.sticky = held(["shift"]);
            verify(pill.pulsing, "a newly held modifier pulses");
            tryCompare(pill, "pulsing", false, 3000);
            compare(body.scale, 1);
            // The same reading again is not news.
            pill.sticky = held(["shift"]);
            verify(!pill.pulsing);
            pill.sticky = held([], ["shift"]);
            verify(pill.pulsing, "locking it is");

            // Asked for less motion while it moves: it stops where it belongs.
            swatch.reducedMotion = true;
            verify(!pill.pulsing);
            compare(body.scale, 1);
            pill.sticky = held(["alt"], ["shift"]);
            verify(!pill.pulsing, "reduced motion keeps it still");
            compare(body.scale, 1);
            verify(pill.visible);

            swatch.reducedMotion = false;
            swatch.motionEnabled = false;
            pill.sticky = held(["alt"]);
            verify(!pill.pulsing, "so does motion that is switched off");
            compare(body.scale, 1);
        }

        function test_high_contrast_draws_firm_edges() {
            const pill = makePill(held(["shift"], ["ctrl"]));
            const body = part(pill, "stickyKeysPill");
            compare(body.border.width, 1);
            swatch.highContrast = true;
            compare(body.border.width, 2);
            verify(Qt.colorEqual(body.border.color, swatch.ink));
            verify(Qt.colorEqual(part(pill, "stickyKey-shift").border.color, swatch.ink));
        }

        function test_the_first_reading_comes_with_the_status_reply() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            compare(reading(source), off);
            // Before the acknowledgement an event belongs to nobody.
            listener.stdout.read(stickyLine(held(["shift"])));
            compare(reading(source), off);
            listener.stdout.read(ack);
            verify(probe.running);
            compare(reading(source), off);
            probe.stdout.read(statusLine(held(["shift"], ["ctrl"])));
            probe.running = false;
            compare(source.phase, "listening");
            compare(reading(source), '{"enabled":true,"latched":["shift"],"locked":["ctrl"]}');
            verify(source.available, "the input report is read from the same reply");

            // From here every change is one line of the same subscription.
            listener.stdout.read(stickyLine(held([], ["ctrl"])));
            compare(reading(source), '{"enabled":true,"latched":[],"locked":["ctrl"]}');
            // A line about something else changes nothing, whatever it carries.
            const before = source.sticky;
            listener.stdout.read('{"event":"input","pointing":"touch","latched":["alt"],"locked":["alt"]}');
            listener.stdout.read('{"event":"focus","title":"private","enabled":true,"latched":["alt"]}');
            listener.stdout.read("not json");
            compare(source.sticky, before);
            compare(source.pointing, "touch", "the input report goes on as before");
            // Switched off in the settings: nothing is held any more.
            listener.stdout.read(stickyLine({enabled: false, latched: [], locked: []}));
            compare(reading(source), off);
            compare(listener.writes.length, 0, "nothing is written to the compositor");
            compare(probe.writes.length, 0);
            compare(listener.command.join(" "), "fixture-compositor msg subscribe");
            compare(probe.command.join(" "), "fixture-compositor msg status");
        }

        function test_an_event_newer_than_the_status_reply_wins() {
            const source = makeSource();
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            listener.stdout.read(ack);
            listener.stdout.read(stickyLine(held([], ["alt"])));
            compare(reading(source), '{"enabled":true,"latched":[],"locked":["alt"]}');
            probe.stdout.read(statusLine(held(["shift"])));
            probe.running = false;
            compare(source.phase, "listening");
            compare(reading(source), '{"enabled":true,"latched":[],"locked":["alt"]}', "the reply was already out of date");
        }

        function test_a_compositor_that_does_not_say_reads_as_off() {
            // An older compositor: the input report, but no word on sticky keys.
            const source = listeningSource(undefined);
            compare(source.phase, "listening");
            verify(source.available && source.touchPresent, "the input report still works");
            compare(reading(source), off);
            const pill = makePill();
            pill.sticky = Qt.binding(() => source.sticky);
            verify(!pill.visible);
            // A member that is not a reading is no reading.
            const odd = listeningSource("on");
            compare(reading(odd), off);
            const partial = listeningSource({enabled: true});
            compare(reading(partial), '{"enabled":true,"latched":[],"locked":[]}');
        }

        function test_a_lost_subscription_holds_nothing() {
            const source = listeningSource(held(["shift"], ["ctrl"]));
            const listener = part(source, "compositorInputListener");
            const probe = part(source, "compositorInputProbe");
            const pill = makePill();
            pill.sticky = Qt.binding(() => source.sticky);
            verify(pill.visible);
            compare(names(pill), ["shift", "ctrl"]);

            listener.running = false;
            tryCompare(source, "phase", "connecting");
            verify(source.available, "the input report is kept while it reconnects");
            compare(reading(source), off, "a modifier nobody can confirm is not shown as held");
            verify(!pill.visible);

            fire(source, "compositorInputBackoff");
            verify(listener.running);
            listener.stdout.read(ack);
            verify(probe.running, "what is held is read again after every start");
            probe.stdout.read(statusLine(held(["alt"])));
            probe.running = false;
            compare(source.phase, "listening");
            compare(reading(source), '{"enabled":true,"latched":["alt"],"locked":[]}');
            verify(pill.visible);
            compare(names(pill), ["alt"]);

            // Nobody needs the report any more.
            source.wanted = false;
            compare(source.phase, "idle");
            compare(reading(source), off);
            verify(!pill.visible);
            verify(!listener.running && !probe.running);
        }

        function test_other_sessions_are_never_asked() {
            const elsewhere = makeSource({wanted: true, compositor: "kwin"});
            compare(elsewhere.phase, "idle");
            verify(!part(elsewhere, "compositorInputListener").running);
            compare(reading(elsewhere), off);
            const plasma = makeSource({wanted: true, standalone: false});
            verify(!part(plasma, "compositorInputListener").running);
            compare(reading(plasma), off);
        }
    }
}
