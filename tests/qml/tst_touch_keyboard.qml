// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

// 화면 자판 for ordinary apps. The daemon's virtual-keyboard helper is the
// Process stand-in here: every line the shell would write to it is inspected
// and nothing is typed anywhere. The lock screen's own use of the same key
// grid is checked last.
Item {
    id: root
    width: 900
    height: 700
    Shell.Config { id: config }

    Component {
        id: stateComponent
        Standalone.TouchKeyboardState { executable: "fixture-daemon" }
    }
    Component {
        id: panelComponent
        Item {
            property alias keys: panelKeys
            property alias sheet: panelSheet
            width: 900
            height: panelSheet.implicitHeight
            Standalone.TouchKeyboardState { id: panelKeys; executable: "fixture-daemon"; wanted: true }
            Standalone.TouchKeyboardSheet { id: panelSheet; anchors.fill: parent; theme: config; keyboard: panelKeys }
        }
    }
    Component {
        id: lockComponent
        Item {
            property alias field: lockField
            property alias pad: lockPad
            width: 600
            height: 400
            TextInput { id: lockField; width: parent.width; height: 48 }
            Standalone.TouchKeyboard {
                id: lockPad
                theme: config
                field: lockField
                y: 60
                width: parent.width
                height: implicitHeight
            }
        }
    }
    Component {
        id: settingsComponent
        Shell.FocusScrollView {
            id: viewport
            property alias appearance: page
            width: 760
            height: 680
            Shell.AppearanceSettings {
                id: page
                width: viewport.availableWidth
                theme: config
            }
        }
    }
    SignalSpy { id: pressedSpy; signalName: "keyPressed" }
    SignalSpy { id: layoutSpy; signalName: "layoutSwitched" }
    SignalSpy { id: acceptedSpy; signalName: "accepted" }
    SignalSpy { id: dismissedSpy; signalName: "dismissed" }

    TestCase {
        id: test
        name: "TouchKeyboard"
        when: windowShown
        readonly property string readyLine: '{"version":1,"kind":"virtual-keyboard","ok":true,"ready":true}'
        readonly property var store: findChild(config, "settingsStore")

        function init() {
            failOnWarning(/.?/);
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false}));
        }
        function cleanup() {
            for (const spy of [pressedSpy, layoutSpy, acceptedSpy, dismissedSpy]) {
                spy.target = null;
                spy.clear();
            }
            // A helper's exit is noticed on the next turn; let it finish first.
            wait(0);
        }

        function edit(backspaces, text) { return {kind: "edit", backspaces: backspaces, text: text}; }
        function key(name, modifiers) { return modifiers ? {kind: "key", name: name, modifiers: modifiers} : {kind: "key", name: name}; }
        // The exact bytes the helper should have received.
        function wire(requests) { return requests.map(request => JSON.stringify(request) + "\n").join(""); }
        function worker(keys) {
            const process = findChild(keys, "touchKeyboardWorker");
            verify(process, "the helper process");
            return process;
        }
        function part(owner, name) {
            const item = findChild(owner, name);
            verify(item, name);
            return item;
        }
        // Ends a wait now instead of sleeping through it.
        function fire(keys, name) {
            const timer = part(keys, name);
            timer.stop();
            timer.triggered();
        }
        function announceReady(keys) { worker(keys).stdout.read(readyLine); }
        function makeState(wanted) {
            const keys = createTemporaryObject(stateComponent, root, {wanted: wanted});
            verify(keys);
            return keys;
        }
        function readyState() {
            const keys = makeState(true);
            announceReady(keys);
            compare(keys.phase, "ready");
            return keys;
        }
        function makePanel() {
            const panel = createTemporaryObject(panelComponent, root);
            verify(panel);
            announceReady(panel.keys);
            compare(panel.keys.request("show"), "shown");
            verify(panel.sheet.shown);
            return panel;
        }
        function tap(owner, name) {
            const button = part(owner, "touchKey-" + name);
            verify(button.visible && button.enabled, name);
            verify(button.width >= 48 && button.height >= 48, name);
            // A layout switch replaces the grid delegates on the next polish.
            waitForPolish(button.parent);
            mouseClick(button);
        }

        function test_helper_runs_only_while_the_setting_is_on() {
            const keys = makeState(false);
            const process = worker(keys);
            verify(!process.running);
            compare(keys.phase, "idle");
            compare(keys.request("show"), "unavailable");
            keys.wanted = true;
            verify(process.running);
            verify(process.stdinEnabled);
            compare(process.command.join(" "), "fixture-daemon --virtual-keyboard");
            compare(keys.phase, "starting");
            verify(!keys.available);
            compare(keys.request("toggle"), "unavailable", "nothing can be shown before the helper is ready");
            verify(!keys.shown);
            announceReady(keys);
            verify(keys.available);
            compare(keys.request("show"), "shown");
            verify(keys.presented);
            keys.wanted = false;
            verify(!process.running);
            compare(keys.phase, "idle");
            verify(!keys.shown && !keys.available);
            compare(keys.request("show"), "unavailable");
            compare(process.writes.length, 0);
            keys.wanted = true;
            verify(process.running, "turning the setting back on starts it again");
            compare(keys.phase, "starting");
        }

        function test_keys_are_written_as_one_json_line_each() {
            const keys = readyState();
            compare(keys.request("show"), "shown");
            for (const name of ["ㅎ", "ㅏ", "ㄴ", "delete", "space", "A", "accept", "tab", "left",
                                "copy", "paste", "selectAll", "undo", "escape", "delete"])
                verify(keys.press(name), name);
            const process = worker(keys);
            for (const line of process.writes) compare(line.indexOf("\n"), line.length - 1, "one line per request");
            compare(process.writes.join(""), wire([
                edit(0, "ㅎ"), edit(1, "하"), edit(1, "한"), edit(1, "하"), key("space"), edit(0, "A"),
                key("Return"), key("Tab"), key("Left"), key("c", ["ctrl"]), key("v", ["ctrl"]),
                key("a", ["ctrl"]), key("z", ["ctrl"]), key("Escape"), key("BackSpace")]));
            // Layout keys and unknown names are handled without a request.
            verify(keys.press("language"));
            verify(keys.press("no-such-key"));
            compare(process.writes.length, 15);
        }

        function test_older_daemon_or_missing_protocol_leaves_it_unavailable_data() {
            return [
                {tag: "older daemon prints its window list", line: '{"version":1,"kind":"snapshot","windows":[]}', error: "not-a-helper"},
                {tag: "compositor without the protocol", line: '{"version":1,"kind":"virtual-keyboard","ok":false,"error":"unsupported"}', error: "unsupported"},
                {tag: "plain text", line: "usage: fixture-daemon", error: "not-a-helper"}
            ];
        }
        function test_older_daemon_or_missing_protocol_leaves_it_unavailable(data) {
            const keys = makeState(true);
            const process = worker(keys);
            verify(process.running);
            process.stdout.read(data.line);
            compare(keys.phase, "unavailable");
            compare(keys.lastError, data.error);
            verify(!process.running, "its output is stopped, not read");
            wait(0);
            compare(keys.phase, "unavailable");
            verify(!part(keys, "touchKeyboardBackoff").running, "no restart is scheduled");
            verify(!part(keys, "touchKeyboardStartup").running);
            compare(keys.request("show"), "unavailable");
            compare(keys.request("toggle"), "unavailable");
            compare(keys.request("hide"), "hidden");
            verify(!keys.show());
            verify(!keys.shown && !keys.presented);
            verify(!keys.press("a"));
            compare(process.writes.length, 0);
            // A process slow to go away cannot talk its way back in.
            process.stdout.read(readyLine);
            compare(keys.phase, "unavailable");
            compare(keys.generation, 1);
        }

        function test_silent_helper_is_retried_a_few_times_then_left_alone() {
            const keys = makeState(true);
            const process = worker(keys);
            const backoff = part(keys, "touchKeyboardBackoff");
            const delays = [2000, 10000, 30000];
            for (let i = 0; i < delays.length; i++) {
                verify(process.running, "start " + (i + 1));
                compare(keys.generation, i + 1);
                // It exits without a word.
                process.running = false;
                tryCompare(keys, "attempt", i + 1);
                compare(keys.phase, "starting");
                verify(!keys.available);
                verify(backoff.running);
                compare(backoff.interval, delays[i]);
                verify(!process.running, "no restart before the wait is over");
                fire(keys, "touchKeyboardBackoff");
            }
            verify(process.running);
            compare(keys.generation, 4);
            // The last start stays up but never answers.
            fire(keys, "touchKeyboardStartup");
            compare(keys.phase, "unavailable");
            verify(!process.running);
            verify(!backoff.running);
            wait(0);
            compare(keys.phase, "unavailable");
            compare(keys.generation, 4);
            compare(keys.request("show"), "unavailable");
            compare(process.writes.length, 0);
        }

        function test_helper_that_dies_hides_the_keyboard_and_is_started_again() {
            const keys = readyState();
            const process = worker(keys);
            compare(keys.request("show"), "shown");
            verify(keys.press("ㅎ"));
            process.running = false;
            tryCompare(keys, "phase", "starting");
            verify(!keys.shown && !keys.available);
            compare(keys.composition.composing, "");
            compare(keys.request("show"), "unavailable");
            verify(!keys.press("ㅏ"));
            compare(process.writes.length, 1);
            verify(!process.running);
            fire(keys, "touchKeyboardBackoff");
            verify(process.running);
            announceReady(keys);
            verify(keys.available);
            verify(!keys.shown, "it does not come back up by itself");
            compare(keys.attempt, 1);
            fire(keys, "touchKeyboardStable");
            compare(keys.attempt, 0, "a helper that stayed up earns its restarts back");
        }

        function test_locked_session_hides_and_refuses_to_show() {
            const keys = readyState();
            compare(keys.request("toggle"), "shown");
            keys.sessionAllowed = false;
            verify(!keys.shown);
            compare(keys.request("show"), "locked");
            compare(keys.request("toggle"), "locked");
            verify(!keys.show());
            verify(!keys.presented);
            verify(!keys.press("a"));
            keys.sessionAllowed = true;
            verify(!keys.shown, "unlocking does not reopen it");
            compare(keys.request("toggle"), "shown");
            compare(keys.request("toggle"), "hidden");
            compare(keys.request("type"), "invalid-action");
            compare(worker(keys).writes.length, 0);
        }

        function test_composition_ends_when_hidden_or_another_app_comes_forward() {
            const keys = readyState();
            verify(keys.show());
            verify(keys.press("ㅎ"));
            keys.focusContext = "org.example.other";
            verify(keys.press("ㅏ"));
            verify(keys.press("ㅎ"));
            keys.hide();
            verify(keys.show());
            verify(keys.press("ㅏ"));
            // Without the commits these would have been replaced by 하.
            compare(worker(keys).writes.join(""), wire([edit(0, "ㅎ"), edit(0, "ㅏ"), edit(0, "ㅎ"), edit(0, "ㅏ")]));
        }

        function test_tapped_keys_reach_the_helper() {
            const panel = makePanel();
            const process = worker(panel.keys);
            tap(panel, "language");
            for (const name of ["ㅎ", "ㅏ", "ㄴ", "ㄱ", "ㅡ", "ㄹ", "delete"]) tap(panel, name);
            // The number layout ends the syllable; ㅏ afterwards starts a new one.
            tap(panel, "symbols");
            tap(panel, "1");
            tap(panel, "symbols");
            for (const name of ["ㅏ", "space", "accept", "tab", "escape", "left", "up", "down", "right",
                                "selectAll", "copy", "paste", "undo"])
                tap(panel, name);
            compare(process.writes.join(""), wire([
                edit(0, "ㅎ"), edit(1, "하"), edit(1, "한"), edit(0, "ㄱ"), edit(1, "그"), edit(1, "글"), edit(1, "그"),
                edit(0, "1"), edit(0, "ㅏ"), key("space"), key("Return"), key("Tab"), key("Escape"),
                key("Left"), key("Up"), key("Down"), key("Right"),
                key("a", ["ctrl"]), key("c", ["ctrl"]), key("v", ["ctrl"]), key("z", ["ctrl"])]));
            tap(panel, "hide");
            verify(!panel.keys.shown);
            verify(!panel.sheet.shown);
            verify(!part(panel, "touchKeyboardKeys").enabled, "a closed keyboard takes no keys");
            compare(process.writes.length, 21);
        }

        function test_shift_gives_one_capital_and_double_consonants() {
            const panel = makePanel();
            tap(panel, "shift");
            tap(panel, "A");
            tap(panel, "b");
            tap(panel, "language");
            tap(panel, "ㅇ");
            tap(panel, "ㅣ");
            tap(panel, "shift");
            tap(panel, "ㅆ");
            compare(worker(panel.keys).writes.join(""),
                    wire([edit(0, "A"), edit(0, "b"), edit(0, "ㅇ"), edit(1, "이"), edit(1, "있")]));
            verify(!part(panel, "touchKeyboardKeys").shifted, "shift lasts for one key");
            verify(findChild(panel, "touchKey-ㅅ"));
        }

        function test_every_key_is_a_named_touch_target_data() {
            return [{tag: "narrow", width: 360}, {tag: "wide", width: 900}];
        }
        function test_every_key_is_a_named_touch_target(data) {
            const panel = makePanel();
            panel.width = data.width;
            const grid = part(panel, "touchKeyboardKeys");
            for (const layout of ["english", "korean", "symbols", "more symbols"]) {
                if (layout === "korean") tap(panel, "language");
                if (layout === "symbols") tap(panel, "symbols");
                if (layout === "more symbols") tap(panel, "shift");
                waitForPolish(part(grid, "touchKey-hide").parent);
                verify(grid.keys.length > 30, layout);
                for (const name of grid.keys) {
                    const button = findChild(grid, "touchKey-" + name);
                    verify(button, layout + " " + name);
                    verify(button.width >= 48 && button.height >= 48, layout + " " + name);
                    verify(button.Accessible.name !== "", layout + " " + name);
                }
                // The band is as tall as the keys need, so none is cut off.
                compare(grid.height, grid.implicitHeight);
                compare(panel.height, grid.implicitHeight + 16);
            }
            compare(part(grid, "touchKey-selectAll").Accessible.name, "전체 선택");
            compare(part(grid, "touchKey-left").Accessible.name, "왼쪽 화살표");
            compare(part(grid, "touchKey-accept").Accessible.name, "Enter");
            compare(part(grid, "touchKey-hide").Accessible.name, "닫기");
            compare(part(panel, "touchKeyboardBand").Accessible.name, "화면 자판");
            compare(worker(panel.keys).writes.length, 0, "layout keys type nothing");
        }

        function test_held_delete_and_arrows_repeat() {
            const panel = makePanel();
            const process = worker(panel.keys);
            for (const name of ["delete", "left", "up", "down", "right"]) verify(part(panel, "touchKey-" + name).autoRepeat, name);
            for (const name of ["space", "accept", "a", "paste", "hide"]) verify(!part(panel, "touchKey-" + name).autoRepeat, name);
            const button = part(panel, "touchKey-delete");
            // The grid places its keys on the first polish; press only after that.
            waitForPolish(button.parent);
            mousePress(button);
            verify(button.pressed);
            for (let i = 0; i < 100 && process.writes.length < 3; i++) wait(50);
            verify(process.writes.length >= 3, "a held delete repeated " + process.writes.length + " time(s)");
            mouseRelease(button);
            verify(!button.pressed);
            verify(panel.keys.shown, "holding delete never closes the keyboard");
            for (const line of process.writes) compare(line, wire([key("BackSpace")]));
        }

        function test_show_and_hide_follow_the_motion_settings() {
            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: false,
                motionDistance: 12, motionStrength: 1, fades: true}));
            const panel = createTemporaryObject(panelComponent, root);
            verify(panel);
            announceReady(panel.keys);
            const pose = part(panel, "touchKeyboardMotion");
            const band = part(panel, "touchKeyboardBand");
            verify(!panel.sheet.settling);
            verify(panel.keys.show());
            verify(pose.running);
            verify(panel.sheet.settling);
            verify(band.mapToItem(panel, 0, 0).y > 0, "it rises from the bottom edge");
            tryCompare(pose, "running", false);
            fuzzyCompare(band.mapToItem(panel, 0, 0).y, 0, 0.01);
            compare(band.opacity, 1);
            panel.keys.hide();
            verify(panel.sheet.settling, "the window stays for the closing motion");
            verify(!part(panel, "touchKeyboardKeys").enabled);
            tryCompare(panel.sheet, "settling", false);

            config.applyOptions(config.normalized({animationsEnabled: true, reducedMotion: true}));
            verify(panel.keys.show());
            fuzzyCompare(band.mapToItem(panel, 0, 0).y, 0, 0.01, "reduced motion: no travel");
            tryCompare(panel.sheet, "settling", false);
            fuzzyCompare(band.mapToItem(panel, 0, 0).y, 0, 0.01);
            compare(band.opacity, 1);

            config.applyOptions(config.normalized({animationsEnabled: false}));
            panel.keys.hide();
            verify(!panel.sheet.settling, "motion off: closed at once");
            verify(panel.keys.show());
            verify(!panel.sheet.settling);
            compare(band.opacity, 1);
        }

        function settleSaves() {
            for (let i = 0; i < 4 && (config.pendingOptions || config.queuedOptions); i++) {
                if (config.pendingOptions) store.finishSave();
                wait(0);
            }
            compare(config.pendingOptions, null);
            compare(config.queuedOptions, null);
        }

        function test_setting_is_automatic_by_default_and_saved_by_its_controls() {
            compare(config.touchKeyboardMode, "auto", "on by itself where there is a touch screen");
            compare(config.touchKeyboardAutoShow, true);
            compare(config.touchKeyboardEnabled, false, "the older switch means always on");
            const page = createTemporaryObject(settingsComponent, root);
            verify(page);
            page.appearance.selectedSection = "behavior";
            const selector = part(page.appearance, "touchKeyboardModeSelector");
            const follow = part(page.appearance, "touchKeyboardAutoShowToggle");
            compare(selector.label, "화면 자판");
            compare(selector.current, "auto");
            compare(selector.options.map(option => option[0]).join(","), "auto,on,off");
            compare(follow.text, "글 입력란을 누르면 자동으로 띄우기");
            compare(follow.current, true);
            verify(follow.enabled);
            verify(follow.height >= 48);

            selector.chosen("on");
            compare(config.editingOptions.touchKeyboardMode, "on");
            compare(selector.current, "on");
            settleSaves();
            compare(config.touchKeyboardMode, "on");
            compare(config.touchKeyboardEnabled, true);

            follow.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(config.editingOptions.touchKeyboardAutoShow, false);
            compare(follow.current, false);
            settleSaves();
            compare(config.touchKeyboardAutoShow, false);

            selector.chosen("off");
            settleSaves();
            compare(config.touchKeyboardMode, "off");
            compare(config.touchKeyboardEnabled, false);
            verify(!follow.enabled, "nothing to open while the keyboard is off");
            compare(config.touchKeyboardAutoShow, false, "the choice is kept for when it is on again");

            selector.chosen("auto");
            settleSaves();
            compare(config.touchKeyboardMode, "auto");
            verify(follow.enabled);
        }

        function test_lock_screen_keyboard_still_edits_its_own_field() {
            const lock = createTemporaryObject(lockComponent, root);
            verify(lock);
            for (const spy of [pressedSpy, layoutSpy, acceptedSpy, dismissedSpy]) spy.target = lock.pad;
            verify(!lock.pad.appMode);
            for (const name of ["tab", "escape", "left", "up", "down", "right", "selectAll", "copy", "paste", "undo"])
                verify(!findChild(lock.pad, "touchKey-" + name), name + " is for apps only");
            compare(part(lock.pad, "touchKey-accept").text, "확인");
            compare(part(lock.pad, "touchKey-shift").Accessible.name, "Shift");
            verify(!part(lock.pad, "touchKey-delete").autoRepeat);
            tap(lock, "shift");
            tap(lock, "A");
            tap(lock, "x");
            tap(lock, "delete");
            tap(lock, "language");
            for (const name of ["ㅎ", "ㅏ", "ㄴ", "ㄱ", "ㅡ", "ㄹ"]) tap(lock, name);
            compare(lock.field.text, "A한글");
            tap(lock, "delete");
            compare(lock.field.text, "A한그");
            tap(lock, "space");
            tap(lock, "symbols");
            tap(lock, "1");
            compare(lock.field.text, "A한그 1");
            compare(acceptedSpy.count, 0);
            tap(lock, "accept");
            compare(acceptedSpy.count, 1);
            compare(lock.field.text, "A한그 1", "confirming leaves the field to its owner");
            tap(lock, "hide");
            compare(dismissedSpy.count, 1);
            compare(pressedSpy.count, 0, "nothing is reported for an app");
            compare(layoutSpy.count, 0);
            // Without a field the lock keyboard has nothing to edit and stays quiet.
            lock.pad.field = null;
            tap(lock, "2");
            compare(lock.field.text, "A한그 1");
            compare(pressedSpy.count, 0);
        }
    }
}
