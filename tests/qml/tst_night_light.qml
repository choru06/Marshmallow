// SPDX-License-Identifier: MIT
// Night light state and settings with the process layer doubled: no helper,
// hyprctl or probe ever runs, and nothing touches the real display.
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 720
    height: 1000
    property var detachedCommands: []
    Shell.Config { id: config }
    Component {
        id: stateFactory
        Standalone.NightLightState {
            theme: config; standalone: true; compositor: "hyprland"
            runDetached: command => root.detachedCommands = root.detachedCommands.concat([command])
        }
    }
    Component {
        id: settingsFactory
        Shell.FocusScrollView {
            width: 640
            height: 960
            property alias page: page
            Standalone.NightLightSettings { id: page; width: 620; theme: config }
        }
    }

    TestCase {
        name: "NightLight"
        when: windowShown

        function init() {
            root.detachedCommands = [];
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false}));
        }
        function make(properties) {
            const state = createTemporaryObject(stateFactory, root, properties || {});
            verify(state !== null);
            return state;
        }
        function proc(state, name) {
            const found = findChild(state, name);
            verify(found !== null, name);
            return found;
        }
        // Answer the probe the way python3 -c probeScript would.
        function answerProbe(state, flags) {
            const prober = proc(state, "nightLightProbe");
            compare(prober.command.slice(0, 3), ["python3", "-B", "-c"]);
            compare(prober.command.slice(4), ["hyprsunset", "hyprctl", "gammastep", "wlsunset"]);
            prober.stdout.text = JSON.stringify(flags) + "\n";
            prober.stdout.streamFinished();
            finish(prober, 0);
        }
        function finish(process, code) {
            process.exited(code, 0);
            process.running = false;
            wait(0);
        }
        function enable(values) {
            config.applyOptions(config.normalized(Object.assign({nightLightEnabled: true, nightLightTemperature: 4000}, values || {})));
        }

        function test_probe_picks_hyprsunset_and_reports_missing_helpers() {
            const state = make();
            compare(state.choice.pending, true);
            compare(state.statusText, "확인 중…");
            answerProbe(state, [true, true, false, false]);
            compare(state.backend, "hyprsunset");
            compare(state.liveAdjust, true);
            verify(!state.hidden);

            const bare = make({compositor: "niri"});
            answerProbe(bare, [true, true, false, false]);
            verify(!bare.supported, "hyprsunset does not drive niri");
            compare(bare.statusText, "도우미 없음");
            verify(bare.detailText.indexOf("gammastep 또는 wlsunset") >= 0, bare.detailText);
            enable();
            compare(bare.toggle(), "settings", "the tile opens the explanation");
            verify(!proc(bare, "nightLightHelper").running, "nothing is started");
            verify(!proc(bare, "nightLightControl").running);

            const broken = make({compositor: "labwc"});
            const prober = proc(broken, "nightLightProbe");
            prober.stdout.text = "not json";
            prober.stdout.streamFinished();
            finish(prober, 0);
            compare(broken.installed, null);
            verify(broken.detailText.indexOf("확인하지 못했") >= 0);
        }

        function test_probe_timeout_retires_late_output_before_retry() {
            const state = make();
            const prober = proc(state, "nightLightProbe");
            verify(prober.running);
            verify(!state.probe());
            state.probeTimedOut();
            compare(state.installed, null);
            compare(prober.sentSignals, [9]);
            verify(!state.probe());
            prober.stdout.text = "[true,true,false,false]";
            prober.stdout.streamFinished();
            finish(prober, 0);
            compare(state.installed, null);
            verify(state.probe());
            answerProbe(state, [false, false, true, false]);
            compare(state.backend, "gammastep");
        }

        function test_probe_output_requires_successful_exit() {
            const state = make();
            const prober = proc(state, "nightLightProbe");
            prober.stdout.text = "[true,true,false,false]";
            prober.stdout.streamFinished();
            verify(state.choice.pending);
            verify(!state.probe());
            finish(prober, 1);
            compare(state.installed, null);
            verify(!state.supported);
            verify(state.probe());
            answerProbe(state, [true, true, false, false]);
            compare(state.backend, "hyprsunset");
        }

        function test_plasma_and_kwin_are_left_alone() {
            for (const properties of [{standalone: false}, {compositor: "kwin"}]) {
                enable();
                const state = make(properties);
                verify(state.hidden);
                compare(state.statusText, "");
                compare(proc(state, "nightLightProbe").command.length, 0, "no probe at all");
                compare(state.toggle(), "");
                verify(!proc(state, "nightLightHelper").running);
            }
        }

        function test_exited_external_attach_retires_before_temperature_reconcile() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            enable();
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            tryCompare(control, "running", true);
            control.exited(0, 0);
            control.running = false;
            // Do not yield to finishControl's deferred callback yet.
            enable({nightLightTemperature: 3000});
            state.reconcile();
            verify(!helper.running);
            compare(control.purpose, "attach");
            tryCompare(control, "running", true);
            compare(control.command, ["hyprctl", "hyprsunset", "temperature", "3000"]);
            finish(control, 0);
            compare(state.applied, 3000);
            verify(state.external);
            verify(!helper.running);
        }

        function test_shutdown_during_control_publication_does_not_launch() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const cancel = () => { if (control.purpose !== "") state.shutdown(); };
            control.purposeChanged.connect(cancel);
            enable();
            tryVerify(() => state.destroying);
            wait(0);
            control.purposeChanged.disconnect(cancel);
            verify(!control.running);
            compare(control.purpose, "");
            compare(state.applied, 0);
            compare(root.detachedCommands, []);
        }

        function test_control_launch_observer_can_disable_before_dispatch() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            let cancelled = false;
            let launches = 0;
            const record = () => { if (control.running) ++launches; };
            const cancel = () => {
                if (control.purpose !== "attach" || cancelled) return;
                cancelled = true;
                config.applyOptions(config.normalized({nightLightEnabled: false}));
                state.reconcile();
            };
            control.runningChanged.connect(record);
            control.purposeChanged.connect(cancel);
            try {
                enable();
                tryVerify(() => cancelled);
                tryCompare(state, "phase", "off");
                wait(0);
                compare(launches, 0);
                verify(!control.running);
                verify(!helper.running);
                verify(!state.attachTried);
                compare(control.purpose, "");
                compare(state.applied, 0);
            } finally {
                control.purposeChanged.disconnect(cancel);
                control.runningChanged.disconnect(record);
            }
        }

        function test_control_launch_observer_can_retarget_external_attach() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            let retargeted = false;
            const launched = [];
            const record = () => { if (control.running) launched.push(control.command.slice()); };
            const retarget = () => {
                if (control.purpose !== "attach" || retargeted) return;
                retargeted = true;
                enable({nightLightTemperature: 3000});
                state.reconcile();
            };
            control.runningChanged.connect(record);
            control.purposeChanged.connect(retarget);
            try {
                enable();
                tryVerify(() => retargeted);
                tryCompare(control, "running", true);
                compare(launched, [["hyprctl", "hyprsunset", "temperature", "3000"]]);
                compare(control.purpose, "attach");
                verify(!helper.running);
                finish(control, 0);
                compare(state.applied, 3000);
                verify(state.external);
                verify(!helper.running);
            } finally {
                control.purposeChanged.disconnect(retarget);
                control.runningChanged.disconnect(record);
            }
        }

        function test_cancelled_live_write_does_not_retire_owned_helper() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            enable();
            tryCompare(control, "running", true);
            finish(control, 1);
            tryCompare(helper, "running", true);
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            let reverted = false;
            let launches = 0;
            const record = () => { if (control.running) ++launches; };
            const revert = () => {
                if (control.purpose !== "set" || reverted) return;
                reverted = true;
                enable();
                state.reconcile();
            };
            control.runningChanged.connect(record);
            control.purposeChanged.connect(revert);
            try {
                enable({nightLightTemperature: 3000});
                tryVerify(() => reverted);
                tryCompare(control, "purpose", "");
                wait(0);
                compare(launches, 0);
                verify(!control.running);
                verify(helper.running);
                compare(helper.sentSignals, []);
                verify(!state.controlBroken);
                compare(state.applied, 4000);
                compare(state.phase, "on");
            } finally {
                control.purposeChanged.disconnect(revert);
                control.runningChanged.disconnect(record);
            }
        }

        function test_own_hyprsunset_starts_adjusts_and_stops() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            enable();
            // An already running hyprsunset is tried first; none answers here.
            tryCompare(control, "running", true);
            compare(control.command, ["hyprctl", "hyprsunset", "temperature", "4000"]);
            finish(control, 1);
            tryCompare(helper, "running", true);
            compare(helper.command, ["hyprsunset", "-t", "4000"]);
            compare(state.phase, "starting");
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            compare(state.applied, 4000);
            verify(!state.external);
            compare(state.statusText, "켜짐 · 4000K");
            // A warmer value goes through hyprctl to the same helper.
            config.applyOptions(config.normalized({nightLightEnabled: true, nightLightTemperature: 3000}));
            tryCompare(control, "running", true);
            compare(control.command, ["hyprctl", "hyprsunset", "temperature", "3000"]);
            finish(control, 0);
            compare(state.applied, 3000);
            compare(helper.sentSignals.length, 0, "no restart for a live change");
            // Off: the helper is ended, which gives the display back.
            config.applyOptions(config.normalized({nightLightEnabled: false}));
            tryCompare(helper, "sentSignals", [15]);
            helper.running = false;
            tryCompare(state, "phase", "off");
            compare(state.applied, 0);
        }

        function test_owned_control_result_after_helper_exit_data() {
            return [
                {tag: "control_callback_first", retireFirst: false, code: 0},
                {tag: "helper_callback_first", retireFirst: true, code: 0},
                {tag: "failed_control", retireFirst: true, code: 1}
            ];
        }

        function test_owned_control_result_after_helper_exit(data) {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            const retry = proc(state, "nightLightRetry");
            enable();
            tryCompare(control, "running", true);
            finish(control, 1);
            tryCompare(helper, "running", true);
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            enable({nightLightTemperature: 3000});
            tryCompare(control, "running", true);

            if (data.retireFirst) {
                helper.running = false;
                tryCompare(retry, "running", true);
                finish(control, data.code);
            } else {
                // Both exits are observed before their deferred callbacks.
                control.exited(data.code, 0);
                control.running = false;
                helper.running = false;
            }
            tryCompare(retry, "running", true);
            tryCompare(control, "purpose", "");
            compare(state.external, false);
            compare(state.applied, 0);
            compare(state.failures, 1);
            verify(state.attachTried);
            retry.stop();
            state.reconcile();
            tryCompare(helper, "running", true);
            compare(helper.command, ["hyprsunset", "-t", "3000"]);
            verify(!control.running);
        }

        function test_terminal_helper_crash_during_control_publication_keeps_failure_visible() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            const retry = proc(state, "nightLightRetry");
            enable();
            tryCompare(control, "running", true);
            finish(control, 1);
            tryCompare(helper, "running", true);
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            state.failures = 4;
            const retire = () => {
                if (control.purpose === "set") {
                    helper.running = false;
                    state.helperExited();
                }
            };
            control.purposeChanged.connect(retire);
            try {
                enable({nightLightTemperature: 3000});
                state.reconcile();
                tryVerify(() => state.gaveUp);
                tryCompare(control, "purpose", "");
                compare(state.failures, 5);
                compare(state.phase, "failed");
                compare(state.statusText, "도우미 오류");
                verify(!retry.running);
                verify(!helper.running);
                verify(!control.running);
                compare(state.applied, 0);
                verify(!state.external);
            } finally {
                control.purposeChanged.disconnect(retire);
            }
        }

        function test_failed_live_write_restarts_even_at_startup_temperature() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            const helper = proc(state, "nightLightHelper");
            enable();
            tryCompare(control, "running", true);
            finish(control, 1);
            tryCompare(helper, "running", true);
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            compare(state.applied, 4000);
            enable({nightLightTemperature: 3000});
            tryCompare(control, "running", true);
            finish(control, 0);
            compare(state.applied, 3000);

            // Returning to the original launch value still needs a restart
            // when hyprctl fails: the running filter is no longer 4000K.
            enable();
            tryCompare(control, "running", true);
            finish(control, 1);
            tryCompare(helper, "sentSignals", [15]);
            verify(state.controlBroken);
            helper.running = false;
            tryCompare(helper, "running", true);
            compare(helper.command, ["hyprsunset", "-t", "4000"]);
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            compare(state.applied, 4000);
            compare(state.failures, 0);
            verify(!control.running);
            state.shutdown();
            compare(root.detachedCommands, [["hyprctl", "hyprsunset", "identity"]]);
            compare(helper.sentSignals, [15, 15]);
            compare(state.applied, 0);
        }

        function test_disabling_cancels_retry_and_failure_state() {
            for (const failed of [false, true]) {
                const state = make({compositor: "niri", autoProbe: false,
                    installed: ({hyprsunset: false, hyprctl: false, gammastep: true, wlsunset: false})});
                const helper = proc(state, "nightLightHelper");
                const retry = proc(state, "nightLightRetry");
                enable();
                tryCompare(helper, "running", true);
                if (failed) state.failures = 4;
                helper.running = false;
                tryVerify(() => failed ? state.gaveUp : retry.running);
                config.applyOptions(config.normalized({nightLightEnabled: false}));
                tryCompare(state, "phase", "off");
                verify(!retry.running);
                verify(!state.gaveUp);
                compare(state.failures, 0);
                compare(state.message, "");
                compare(state.applied, 0);
                verify(!helper.running);
                state.shutdown();
            }
        }

        function test_an_existing_hyprsunset_is_reused_and_reset_on_exit() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            enable({nightLightTemperature: 3500});
            tryCompare(control, "running", true);
            finish(control, 0);
            verify(state.external);
            compare(state.applied, 3500);
            verify(!proc(state, "nightLightHelper").running, "never a second instance");
            let detached = [];
            state.runDetached = command => detached.push(command);
            state.shutdown();
            compare(detached, [["hyprctl", "hyprsunset", "identity"]]);
            compare(state.applied, 0);
        }

        function test_shutdown_before_external_control_completion_resets_filter() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            enable();
            tryCompare(control, "running", true);
            control.exited(0, 0);
            control.running = false;
            // The queued finishControl has not yet published external/applied.
            compare(state.applied, 0);
            state.shutdown();
            wait(0);
            compare(root.detachedCommands, [["hyprctl", "hyprsunset", "identity"]]);
            compare(state.applied, 0);
            compare(state.phase, "off");
            compare(control.purpose, "");
        }

        function test_shutdown_during_external_control_publication_resets_filter() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            enable();
            tryCompare(control, "running", true);
            const close = () => { if (state.external) state.shutdown(); };
            state.externalChanged.connect(close);
            try {
                finish(control, 0);
                verify(state.destroying);
                compare(root.detachedCommands, [["hyprctl", "hyprsunset", "identity"]]);
                compare(state.applied, 0);
                compare(state.phase, "off");
                compare(control.purpose, "");
            } finally { state.externalChanged.disconnect(close); }
        }

        function test_turning_off_an_external_hyprsunset_sends_identity() {
            const state = make();
            answerProbe(state, [true, true, false, false]);
            const control = proc(state, "nightLightControl");
            enable();
            tryCompare(control, "running", true);
            finish(control, 0);
            config.applyOptions(config.normalized({nightLightEnabled: false}));
            tryCompare(control, "running", true);
            compare(control.command, ["hyprctl", "hyprsunset", "identity"]);
            finish(control, 0);
            compare(state.applied, 0);
            compare(state.phase, "off");
        }

        function test_restart_only_helpers_get_a_new_value_by_restarting() {
            const state = make({compositor: "niri"});
            answerProbe(state, [false, false, true, true]);
            compare(state.backend, "gammastep");
            verify(!state.liveAdjust);
            const helper = proc(state, "nightLightHelper");
            enable({nightLightTemperature: 3500});
            tryCompare(helper, "running", true);
            compare(helper.command, ["gammastep", "-m", "wayland", "-l", "0:0", "-t", "3500:3500", "-r"]);
            verify(!proc(state, "nightLightControl").running, "hyprctl is Hyprland-only");
            helper.started();
            tryCompare(state, "phase", "on", 4000);
            config.applyOptions(config.normalized({nightLightEnabled: true, nightLightTemperature: 2800}));
            tryCompare(helper, "sentSignals", [15]);
            helper.running = false;
            tryCompare(helper, "running", true);
            compare(helper.command[6], "2800:2800");
            // The expected restart is not counted as a crash.
            compare(state.failures, 0);
        }

        function test_exited_helper_is_not_restarted_before_retirement() {
            const state = make({compositor: "niri", autoProbe: false,
                installed: ({hyprsunset: false, hyprctl: false, gammastep: true, wlsunset: false})});
            const helper = proc(state, "nightLightHelper");
            const retry = proc(state, "nightLightRetry");
            enable();
            tryCompare(helper, "running", true);
            helper.running = false;
            state.reconcile();
            verify(!helper.running);
            tryCompare(retry, "running", true);
            compare(state.failures, 1);
            verify(!helper.running);
            state.helperExited();
            compare(state.failures, 1);
        }

        function test_helper_launch_observer_can_disable_filter_before_dispatch() {
            const state = make({compositor: "niri", autoProbe: false,
                installed: ({hyprsunset: false, hyprctl: false, gammastep: true, wlsunset: false})});
            const helper = proc(state, "nightLightHelper");
            let cancelled = false;
            const cancel = () => {
                if (state.phase === "starting" && !cancelled) {
                    cancelled = true;
                    config.applyOptions(config.normalized({nightLightEnabled: false}));
                    state.reconcile();
                }
            };
            state.phaseChanged.connect(cancel);
            try {
                enable();
                tryVerify(() => cancelled);
                tryCompare(state, "phase", "off");
                verify(!helper.running);
                compare(helper.sentSignals.length, 0);
            } finally { state.phaseChanged.disconnect(cancel); }
        }

        function test_pre_pid_helper_cancel_and_control_timeout_never_signal_group() {
            const state = make({compositor: "niri", autoProbe: false,
                installed: ({hyprsunset:false, hyprctl:false, gammastep:true, wlsunset:false})});
            enable();
            const helper=proc(state,"nightLightHelper");
            tryCompare(helper,"running",true);
            helper.processId=0;
            state.stopHelper();
            compare(helper.sentSignals,[]);
            verify(!helper.running);
            state.shutdown();
            const other=make({autoProbe:false,
                installed: ({hyprsunset:true, hyprctl:true, gammastep:false, wlsunset:false})});
            const control=proc(other,"nightLightControl");
            tryCompare(control,"running",true);
            control.processId=0;
            other.controlTimedOut();
            compare(control.sentSignals,[]);
            verify(!control.running);
            other.shutdown();
        }

        function test_late_started_helper_uses_reserved_stop_signal() {
            const state=make({compositor:"niri",autoProbe:false,
                installed:({hyprsunset:false,hyprctl:false,gammastep:true,wlsunset:false})});
            enable();
            const helper=proc(state,"nightLightHelper");
            tryCompare(helper,"running",true);
            state.helperStopping=true;
            state.helperGate.stopSignal=9;
            helper.started();
            compare(helper.sentSignals,[9]);
            helper.running=false;
            state.shutdown();
        }

        function test_delayed_helper_start_owns_the_entire_stability_interval() {
            const state = make({compositor: "niri", autoProbe: false,
                installed: ({hyprsunset:false, hyprctl:false, gammastep:true, wlsunset:false})});
            const helper = proc(state, "nightLightHelper");
            const settle = proc(state, "nightLightSettle");
            enable();
            tryCompare(helper, "running", true);
            compare(settle.interval, 8000);
            // A QProcess may be Starting while running is already true.
            wait(1700);
            verify(!state.helperReady);
            compare(state.applied, 0);
            compare(state.phase, "starting");
            helper.started();
            compare(settle.interval, 1500);
            verify(!state.helperReady);
            tryCompare(state, "phase", "on", 4000);
            compare(state.applied, 4000);
            verify(state.helperReady);
        }

        function test_helper_start_timeout_never_claims_filter_and_kills_late_child() {
            const state = make({compositor: "niri", autoProbe: false,
                installed: ({hyprsunset:false, hyprctl:false, gammastep:true, wlsunset:false})});
            const helper = proc(state, "nightLightHelper");
            const retry = proc(state, "nightLightRetry");
            enable();
            tryCompare(helper, "running", true);
            helper.processId = 0;
            state.settleHelper();
            verify(!state.helperReady);
            compare(state.applied, 0);
            compare(helper.sentSignals, []);
            // Model a QProcess that starts before termination is observed.
            helper.running = true;
            helper.processId = 1234;
            helper.started();
            compare(helper.sentSignals, [9]);
            helper.running = false;
            tryCompare(retry, "running", true);
            compare(state.failures, 1);
            verify(!state.helperReady);
        }

        function test_crashing_helper_backs_off_then_gives_up_visibly() {
            const state = make({compositor: "wayfire"});
            answerProbe(state, [false, false, false, true]);
            const helper = proc(state, "nightLightHelper");
            const retry = proc(state, "nightLightRetry");
            enable();
            tryCompare(helper, "running", true);
            compare(helper.command[0], "wlsunset");
            const delays = [];
            for (let attempt = 1; attempt <= 4; ++attempt) {
                helper.running = false;
                tryCompare(retry, "running", true);
                delays.push(retry.interval);
                compare(state.failures, attempt);
                verify(state.message.indexOf("다시 시작") >= 0);
                retry.stop();
                state.reconcile();
                tryCompare(helper, "running", true);
            }
            compare(delays, [2000, 4000, 8000, 16000]);
            helper.running = false;
            tryCompare(state, "phase", "failed");
            verify(state.gaveUp);
            verify(!retry.running, "no endless respawn");
            compare(state.statusText, "도우미 오류");
            verify(state.message.indexOf("wlsunset") >= 0);
            wait(50);
            verify(!helper.running);
            compare(state.toggle(), "settings");
            // One explicit retry starts again from a clean count.
            state.retry();
            tryCompare(helper, "running", true);
            compare(state.failures, 0);
            verify(!state.gaveUp);
        }

        function test_tile_tap_overrides_a_schedule_until_its_next_edge() {
            const state = make({compositor: "niri"});
            answerProbe(state, [false, false, true, false]);
            // A window that contains "now" whatever the time of the test run.
            const minute = new Date().getHours() * 60 + new Date().getMinutes();
            enable({nightLightSchedule: "custom", nightLightStartMinute: (minute + 1380) % 1440, nightLightEndMinute: (minute + 60) % 1440});
            verify(state.on);
            compare(state.toggle(), "");
            verify(state.override !== null);
            compare(state.override.on, false);
            verify(!state.on);
            compare(state.plan.reason, "override");
            verify(state.statusText.indexOf("까지") >= 0, state.statusText);
            compare(state.toggle(), "");
            compare(state.override, null, "a second tap returns to the schedule");
            verify(state.on);
            // Changing the schedule drops a stale tap.
            state.toggle();
            config.applyOptions(config.normalized({nightLightEnabled: true, nightLightSchedule: "custom",
                nightLightStartMinute: (minute + 1320) % 1440, nightLightEndMinute: (minute + 60) % 1440}));
            compare(state.override, null);
        }

        function test_tile_uses_the_schedule_at_tap_time_not_the_last_clock_tick() {
            const state = make({compositor: "niri"});
            answerProbe(state, [false, false, true, false]);
            const stamp = new Date();
            const minute = stamp.getHours() * 60 + stamp.getMinutes();
            // Current time is well inside a 2-hour window. The deliberately
            // stale clock sample is outside it, as after a delayed timer.
            enable({nightLightSchedule: "custom", nightLightStartMinute: (minute + 1380) % 1440,
                nightLightEndMinute: (minute + 60) % 1440});
            const stale = new Date(stamp);
            stale.setHours(stale.getHours() - 3);
            state.now = stale.getTime();
            verify(!state.plan.wanted);
            compare(state.toggle(), "");
            verify(state.override !== null);
            compare(state.override.on, false);
            verify(state.override.until > state.now);
            verify(!state.on);

            // A previously active override has expired since the last tick.
            // Tapping now must create a new override, not clear the old one.
            state.now = stale.getTime();
            state.override = {on:true, until:stamp.getTime() - 60000};
            compare(state.plan.reason, "override");
            compare(state.toggle(), "");
            verify(state.override !== null);
            compare(state.override.on, false);
            verify(state.override.until > state.now);
        }

        function test_disabling_schedule_retires_temporary_override() {
            const state = make({compositor: "niri"});
            answerProbe(state, [false, false, true, false]);
            const minute = new Date().getHours() * 60 + new Date().getMinutes();
            const options = {nightLightSchedule: "custom", nightLightStartMinute: (minute + 1380) % 1440,
                nightLightEndMinute: (minute + 60) % 1440};
            enable(options);
            verify(state.on);
            state.toggle();
            verify(state.override !== null);
            verify(!state.on);
            config.applyOptions(config.normalized(Object.assign({}, options, {nightLightEnabled: false})));
            compare(state.override, null, "disabling retires the temporary choice");
            verify(!state.on);
            enable(options);
            verify(state.on, "reenabling follows the saved schedule, not an old tap");
            compare(state.plan.reason, "schedule");
            // Editing temperature while enabled does not retire a current tap.
            state.toggle();
            const activeOverride = state.override;
            enable(Object.assign({}, options, {nightLightTemperature: 3200}));
            compare(state.override, activeOverride);
            verify(!state.on);
        }

        function test_settings_page_writes_choices_and_explains() {
            const state = make({compositor: "niri"});
            answerProbe(state, [false, false, true, false]);
            const view = createTemporaryObject(settingsFactory, root);
            const page = view.page;
            page.nightLight = state;
            verify(!findChild(page, "nightLightNotice").visible);
            const toggle = findChild(page, "nightLightEnabledToggle");
            verify(toggle.width >= 48 && toggle.height >= 48);
            mouseClick(toggle);
            tryVerify(() => config.editingOptions.nightLightEnabled === true);
            const label = findChild(page, "nightLightWarmthLabel");
            compare(label.text, "4000K · 노을빛");
            const swatch = findChild(page, "nightLightSwatch");
            const neutral = String(swatch.color);
            config.setOption("nightLightTemperature", 2600);
            tryCompare(label, "text", "2600K · 촛불처럼 아주 따뜻함");
            verify(String(swatch.color) !== neutral);

            const chooser = findChild(page, "nightLightScheduleChooser");
            chooser.chosen("custom");
            tryVerify(() => config.editingOptions.nightLightSchedule === "custom");
            verify(findChild(page, "nightLightCustomTimes").visible);
            config.setOptions({nightLightStartMinute: 22 * 60, nightLightEndMinute: 6 * 60 + 30});
            tryCompare(findChild(page, "nightLightScheduleSummary"), "text", "22:00부터 다음 날 06:30까지 적용됩니다.");
            const startRow = findChild(page, "nightLightStartTitle").parent.parent;
            compare(startRow.valueLabel(1320), "22:00", "times read as a clock, not minutes");

            chooser.chosen("sun");
            tryVerify(() => config.editingOptions.nightLightSchedule === "sun");
            verify(!findChild(page, "nightLightCustomTimes").visible);
            const choose = findChild(page, "nightLightChooseLocation");
            verify(choose.visible, "no weather location yet");
            verify(findChild(page, "nightLightScheduleSummary").text.indexOf("지역이 필요") >= 0);
            const asked = signalSpy.createObject(root, {target: page, signalName: "openWeatherSettings"});
            mouseClick(choose);
            compare(asked.count, 1);
            config.setOptions({weatherLocationName: "서울", weatherLatitude: 37.5665, weatherLongitude: 126.978});
            tryVerify(() => findChild(page, "nightLightScheduleSummary").text.indexOf("서울 기준 · 오늘 해질녘") === 0);
            verify(!choose.visible);
            verify(findChild(page, "nightLightRampNote").text.indexOf("gammastep") >= 0);
        }

        function test_precise_schedule_input_validates_and_applies_together() {
            config.applyOptions(config.normalized({nightLightSchedule:"custom"}));
            const view = createTemporaryObject(settingsFactory, root);
            const page = view.page;
            const start = findChild(page, "nightLightStartText");
            const end = findChild(page, "nightLightEndText");
            const apply = findChild(page, "nightLightApplyTimes");
            verify(!apply.enabled);
            start.text = "22:07";
            end.text = "06:60";
            verify(!apply.enabled);
            verify(findChild(page, "nightLightTimeInputError").visible);
            compare(config.editingOptions.nightLightStartMinute, 1260);
            end.text = "06:43";
            verify(apply.enabled);
            tryVerify(() => apply.height >= 48);
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryVerify(() => config.editingOptions.nightLightStartMinute === 1327
                && config.editingOptions.nightLightEndMinute === 403);
            compare(start.text, "");
            compare(end.text, "");
            tryCompare(findChild(page, "nightLightScheduleSummary"), "text", "22:07부터 다음 날 06:43까지 적용됩니다.");
            end.text = "23:59";
            apply.clicked();
            tryVerify(() => config.editingOptions.nightLightEndMinute === 1439);
            compare(config.editingOptions.nightLightStartMinute, 1327);
            start.text = "21:01";
            findChild(page, "nightLightScheduleChooser").chosen("sun");
            tryCompare(start, "text", "");
            verify(!findChild(page, "nightLightPreciseTimes").visible);
        }

        function test_settings_page_offers_a_recheck_when_no_helper_is_installed() {
            const state = make({compositor: "labwc"});
            answerProbe(state, [false, false, false, false]);
            const view = createTemporaryObject(settingsFactory, root);
            view.page.nightLight = state;
            const notice = findChild(view.page, "nightLightNotice");
            verify(notice.visible);
            verify(findChild(view.page, "nightLightNoticeText").text.indexOf("gammastep 또는 wlsunset") >= 0);
            const recheck = findChild(view.page, "nightLightRetry");
            compare(recheck.text, "다시 확인");
            verify(recheck.height >= 48);
            mouseClick(recheck);
            compare(state.choice.pending, true, "probes again");
            answerProbe(state, [false, false, false, true]);
            verify(state.supported);
            tryVerify(() => !notice.visible);
        }
    }
    Component { id: signalSpy; SignalSpy {} }
}
