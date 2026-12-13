// SPDX-License-Identifier: MIT
// The Marshmallow compositor's reduced-motion override follows the shell's
// motion settings. The process layer is doubled: no compositor is ever asked.
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 320
    height: 240
    Shell.Config { id: config }
    // A settings object whose file has not been read yet.
    QtObject {
        id: unread
        property bool settingsLoaded: false
        property bool animationsEnabled: true
        property bool reducedMotion: true
    }
    // Counts finished requests: "running" turns true again as soon as a
    // follow-up request starts, so it cannot tell that an answer arrived.
    SignalSpy { id: answered; signalName: "finished" }
    Component {
        id: syncFactory
        Standalone.ReducedMotionSync {
            theme: config; standalone: true; compositor: "marshmallow"
            program: "/test-bin/marshmallow-compositor"
        }
    }

    TestCase {
        name: "ReducedMotionSync"
        when: windowShown

        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            unread.settingsLoaded = false;
            choose(true, false);
        }
        function cleanup() { answered.target = null; }
        function choose(animationsEnabled, reducedMotion) {
            config.applyOptions(config.normalized({animationsEnabled: animationsEnabled, reducedMotion: reducedMotion}));
        }
        function make(properties) {
            const sync = createTemporaryObject(syncFactory, root, properties || {});
            verify(sync !== null);
            answered.target = bridge(sync);
            answered.clear();
            return sync;
        }
        function bridge(sync) {
            const found = findChild(sync, "reducedMotionRequest");
            verify(found !== null);
            return found;
        }
        function worker(sync) {
            const found = findChild(bridge(sync), "bridgeWorker");
            verify(found !== null);
            return found;
        }
        // The request number `serial` is running and asks for `action`.
        function expectRequest(sync, serial, action) {
            tryCompare(bridge(sync), "serial", serial);
            verify(bridge(sync).running);
            compare(worker(sync).command, ["/test-bin/marshmallow-compositor", "msg", "action", action]);
            compare(sync.sending, action);
        }
        // Answer the way `marshmallow-compositor msg` prints the reply.
        function reply(sync, result) {
            const before = answered.count;
            const process = worker(sync);
            process.stdout.text = JSON.stringify(result) + "\n";
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            tryCompare(answered, "count", before + 1);
        }
        function confirm(sync, action) {
            reply(sync, {ok: true, message: action});
            compare(sync.applied, action);
        }
        // No further request starts: the count stays where it is.
        function expectQuiet(sync, serial) {
            wait(60);
            compare(bridge(sync).serial, serial);
            verify(!bridge(sync).running);
            verify(!sync.waiting);
        }

        function test_startup_asks_for_reduced_motion_when_the_setting_is_on() {
            choose(true, true);
            const sync = make();
            compare(sync.wanted, "reduced-motion-on");
            expectRequest(sync, 1, "reduced-motion-on");
            confirm(sync, "reduced-motion-on");
            expectQuiet(sync, 1);
        }

        function test_startup_asks_for_reduced_motion_when_animations_are_off() {
            choose(false, false);
            const sync = make();
            expectRequest(sync, 1, "reduced-motion-on");
            confirm(sync, "reduced-motion-on");
            expectQuiet(sync, 1);
        }

        function test_startup_restores_motion_when_both_settings_allow_it() {
            const sync = make();
            compare(sync.wanted, "reduced-motion-off");
            expectRequest(sync, 1, "reduced-motion-off");
            confirm(sync, "reduced-motion-off");
            expectQuiet(sync, 1);
        }

        function test_a_changed_setting_is_sent_once() {
            const sync = make();
            expectRequest(sync, 1, "reduced-motion-off");
            confirm(sync, "reduced-motion-off");

            choose(true, true);
            expectRequest(sync, 2, "reduced-motion-on");
            confirm(sync, "reduced-motion-on");

            // Animations off as well: the answer is the same, so nothing is sent.
            choose(false, true);
            expectQuiet(sync, 2);
            // One reason replaced by the other in a single change.
            choose(false, false);
            expectQuiet(sync, 2);

            choose(true, false);
            expectRequest(sync, 3, "reduced-motion-off");
            confirm(sync, "reduced-motion-off");
            expectQuiet(sync, 3);
        }

        function test_a_change_during_a_request_follows_it() {
            const sync = make();
            expectRequest(sync, 1, "reduced-motion-off");
            choose(true, true);
            wait(0);
            // The running request is left alone.
            compare(bridge(sync).serial, 1);
            compare(worker(sync).command[3], "reduced-motion-off");
            confirm(sync, "reduced-motion-off");
            expectRequest(sync, 2, "reduced-motion-on");
            confirm(sync, "reduced-motion-on");
            expectQuiet(sync, 2);
        }

        function test_other_sessions_are_never_asked_data() {
            return [
                {tag: "plasma", standalone: false, compositor: ""},
                {tag: "not standalone", standalone: false, compositor: "marshmallow"},
                {tag: "kwin", standalone: true, compositor: "kwin"},
                {tag: "hyprland", standalone: true, compositor: "hyprland"},
                {tag: "niri", standalone: true, compositor: "niri"},
                {tag: "unknown", standalone: true, compositor: ""}
            ];
        }
        function test_other_sessions_are_never_asked(data) {
            choose(true, true);
            const sync = make({standalone: data.standalone, compositor: data.compositor});
            verify(!sync.supported);
            compare(sync.wanted, "");
            expectQuiet(sync, 0);
            choose(true, false);
            choose(false, false);
            expectQuiet(sync, 0);
            compare(worker(sync).command.length, 0);
        }

        function test_nothing_is_asked_before_the_settings_are_read() {
            const sync = make({theme: unread});
            compare(sync.wanted, "");
            expectQuiet(sync, 0);
            unread.settingsLoaded = true;
            expectRequest(sync, 1, "reduced-motion-on");
            confirm(sync, "reduced-motion-on");
            expectQuiet(sync, 1);
        }

        function test_a_refused_request_is_retried_then_left_until_the_next_change() {
            choose(true, true);
            const sync = make({retryDelaysMs: [20, 20]});
            expectRequest(sync, 1, "reduced-motion-on");
            // The compositor refuses actions while the session is locked.
            reply(sync, {ok: false, error: "compositor is locked"});
            compare(sync.applied, "");
            compare(sync.failures, 1);
            verify(!sync.stalled);
            verify(sync.waiting);
            compare(findChild(sync, "reducedMotionRetry").interval, 20);
            expectRequest(sync, 2, "reduced-motion-on");
            verify(!sync.waiting);
            reply(sync, {ok: false, error: "compositor is locked"});
            expectRequest(sync, 3, "reduced-motion-on");
            reply(sync, {ok: false, error: "compositor is locked"});
            tryCompare(sync, "stalled", true);
            expectQuiet(sync, 3);

            choose(true, false);
            expectRequest(sync, 4, "reduced-motion-off");
            confirm(sync, "reduced-motion-off");
            verify(!sync.stalled);
            compare(sync.failures, 0);
            expectQuiet(sync, 4);
        }

        function test_a_retry_that_succeeds_ends_the_round() {
            const sync = make({retryDelaysMs: [20, 20]});
            expectRequest(sync, 1, "reduced-motion-off");
            reply(sync, {ok: false, error: "compositor is locked"});
            expectRequest(sync, 2, "reduced-motion-off");
            confirm(sync, "reduced-motion-off");
            compare(sync.failures, 0);
            expectQuiet(sync, 2);
        }

        function test_a_compositor_that_cannot_be_reached_fails_quietly() {
            choose(true, true);
            const sync = make({retryDelaysMs: []});
            expectRequest(sync, 1, "reduced-motion-on");
            // The program is missing: the process stops without an exit report.
            worker(sync).running = false;
            tryCompare(answered, "count", 1);
            tryCompare(sync, "stalled", true);
            compare(sync.applied, "");
            expectQuiet(sync, 1);

            // A connection error: no reply and a failing exit status.
            choose(true, false);
            expectRequest(sync, 2, "reduced-motion-off");
            const process = worker(sync);
            process.stdout.text = "";
            process.stdout.streamFinished();
            process.running = false;
            process.exited(1, 0);
            tryCompare(answered, "count", 2);
            tryCompare(sync, "stalled", true);
            compare(sync.applied, "");
            expectQuiet(sync, 2);
        }

        function test_an_answer_for_another_action_is_not_a_confirmation() {
            choose(true, true);
            const sync = make({retryDelaysMs: []});
            expectRequest(sync, 1, "reduced-motion-on");
            reply(sync, {ok: true, message: "reduced-motion-off"});
            tryCompare(sync, "stalled", true);
            compare(sync.applied, "");
        }
    }
}
