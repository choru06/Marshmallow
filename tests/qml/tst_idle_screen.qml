// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 380
    height: 900
    Shell.Config { id: config }
    Component {
        id: stateFixture
        Standalone.IdleScreenState {
            monitorSource: Qt.resolvedUrl("AutoLockMonitorFixture.qml")
            executable: "fixture-daemon"
            theme: config
        }
    }
    Component {
        id: veilFixture
        Standalone.IdleDimVeil { width: 200; height: 120; theme: config }
    }
    QtObject {
        id: policyStub
        property bool available: true
        property bool inhibited: false
        property bool outputPowerAvailable: true
        property bool screenOff: false
        property bool veiled: false
        property int lockMinutes: 15
        property string message: ""
        property var profile: ({source: "ac", dim: 5, off: 10})
        property string summary: "5분 뒤 어둡게 → 10분 뒤 화면 끄기 → 15분 뒤 잠금"
    }
    Component {
        id: cardFixture
        Shell.IdleScreenCard { width: 340; theme: config; policy: policyStub }
    }
    Component {
        id: bareCardFixture
        Shell.IdleScreenCard { width: 340; theme: config; policy: null }
    }

    TestCase {
        name: "IdleScreen"
        when: windowShown

        function init() {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsWritable = true;
            config.applyOptions(config.normalized({idleDimAcMinutes:5, idleOffAcMinutes:10,
                idleDimBatteryMinutes:2, idleOffBatteryMinutes:5, animationsEnabled:true, reducedMotion:false}));
            policyStub.outputPowerAvailable = true;
            policyStub.inhibited = false;
        }
        function monitor(state, name) {
            const loader = findChild(state, name);
            verify(loader !== null, name);
            return loader.item;
        }
        function active(state) {
            state.lifecycle = {active:true, preparingForSleep:false, lockedHint:false};
            state.protocolAvailable = true;
            tryVerify(() => state.watching);
        }
        function finishRequest(request, value) {
            const worker = findChild(request, "bridgeWorker");
            verify(worker.running);
            worker.stdout.text = JSON.stringify(value);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(value.ok ? 0 : 1, 0);
            tryVerify(() => !request.running);
            wait(0);
        }
        function idleFor(state, stage) {
            const grace = findChild(state, stage === "dim" ? "idleDimGrace" : "idleOffGrace");
            verify(grace.running, stage + " grace armed");
            grace.triggered();
            monitor(state, stage === "dim" ? "idleDimMonitor" : "idleOffMonitor").isIdle = true;
        }

        function test_dim_then_screen_off_and_wake_on_input() {
            const state = createTemporaryObject(stateFixture, root);
            state.outputPowerAvailable = true;
            active(state);
            const dim = monitor(state, "idleDimMonitor");
            const off = monitor(state, "idleOffMonitor");
            compare(dim.timeout, 300);
            compare(off.timeout, 600);
            verify(dim.enabled && off.enabled);
            compare(state.phase, "awake");
            verify(!state.veiled);
            // A notification seen before its own timeout passed is ignored.
            dim.isIdle = true;
            compare(state.phase, "awake");
            findChild(state, "idleDimGrace").triggered();
            compare(state.phase, "dim");
            verify(state.veiled);
            const power = findChild(state, "idleOutputPower");
            verify(!power.running, "dimming never touches display power");
            idleFor(state, "off");
            compare(state.phase, "off");
            tryVerify(() => power.running);
            const worker = findChild(power, "bridgeWorker");
            compare(worker.command, ["fixture-daemon", "--output-power", "off"]);
            finishRequest(power, {version:1, kind:"output-power", mode:"off", ok:true, outputs:1, changed:1, failed:0});
            verify(state.screenOff && state.owesWake);
            verify(!power.running, "no repeated request while still idle");
            // Input: the compositor already powered the outputs on; both
            // monitors resume and this shell sends its one owed "on".
            off.isIdle = false;
            dim.isIdle = false;
            compare(state.phase, "awake");
            verify(!state.veiled);
            tryVerify(() => power.running);
            compare(findChild(power, "bridgeWorker").command, ["fixture-daemon", "--output-power", "on"]);
            finishRequest(power, {version:1, kind:"output-power", mode:"on", ok:true, outputs:1, changed:0, failed:0});
            verify(!state.screenOff && !state.owesWake);
            wait(0);
            verify(!power.running);
        }

        function test_refused_screen_off_keeps_the_dim_and_is_not_retried() {
            const state = createTemporaryObject(stateFixture, root);
            state.outputPowerAvailable = true;
            active(state);
            idleFor(state, "dim");
            idleFor(state, "off");
            const power = findChild(state, "idleOutputPower");
            tryVerify(() => power.running);
            finishRequest(power, {version:1, kind:"output-power", mode:"off", ok:false, error:"failed", outputs:2, changed:1, failed:1});
            verify(state.veiled, "the veil still dims a screen that stayed lit");
            verify(!state.screenOff);
            verify(state.message.includes("어둡게만"));
            wait(0);
            verify(!power.running, "one attempt per idle period");
            // A head may still be dark: the period's end owes an "on".
            monitor(state, "idleOffMonitor").isIdle = false;
            monitor(state, "idleDimMonitor").isIdle = false;
            tryVerify(() => power.running);
            compare(findChild(power, "bridgeWorker").command[2], "on");
            finishRequest(power, {version:1, kind:"output-power", mode:"on", ok:true, outputs:2, changed:1, failed:0});
        }

        function test_keep_awake_and_session_changes_hold_every_stage() {
            const state = createTemporaryObject(stateFixture, root);
            state.outputPowerAvailable = true;
            active(state);
            idleFor(state, "dim");
            verify(state.veiled);
            // A system keep-awake lease the compositor cannot see.
            state.inhibited = true;
            verify(!state.watching);
            verify(!state.veiled);
            verify(!monitor(state, "idleDimMonitor").enabled && !monitor(state, "idleOffMonitor").enabled);
            verify(!findChild(state, "idleDimGrace").running);
            state.inhibited = false;
            verify(state.watching);
            compare(state.phase, "awake", "a fresh period after keep-awake ends");
            verify(findChild(state, "idleDimGrace").running);
            // An inactive or sleeping session never dims or powers off.
            state.lifecycle = {active:false, preparingForSleep:false, lockedHint:false};
            verify(!state.watching);
            state.lifecycle = {active:true, preparingForSleep:true, lockedHint:false};
            verify(!state.watching);
            state.lifecycle = {active:true, preparingForSleep:false, lockedHint:true};
            verify(state.watching, "the lock screen may still dim and go dark");
            // Without ext-idle-notify there is nothing to watch.
            state.protocolAvailable = false;
            verify(!state.available && !state.watching);
        }

        function test_power_source_switch_and_unsupported_screen_off() {
            const state = createTemporaryObject(stateFixture, root);
            state.outputPowerAvailable = false;
            active(state);
            const dim = monitor(state, "idleDimMonitor");
            const off = monitor(state, "idleOffMonitor");
            compare(state.plan.off, 0);
            verify(state.plan.offUnsupported);
            verify(dim.enabled && !off.enabled, "no screen-off stage without output power control");
            compare(state.summary, "5분 뒤 어둡게");
            state.onBattery = true;
            compare(state.profile.source, "battery");
            compare(dim.timeout, 120);
            verify(findChild(state, "idleDimGrace").running, "the switch starts a fresh period");
            state.outputPowerAvailable = true;
            verify(off.enabled);
            compare(off.timeout, 300);
            compare(state.summary, "2분 뒤 어둡게 → 5분 뒤 화면 끄기");
            state.lockMinutes = 5;
            compare(state.summary, "2분 뒤 어둡게 → 5분 뒤 화면 끄기 → 5분 뒤 잠금");
            // 안 함 for both stages on battery: nothing is watched there.
            config.applyOptions(config.normalized({idleDimAcMinutes:5, idleOffAcMinutes:10,
                idleDimBatteryMinutes:0, idleOffBatteryMinutes:0}));
            verify(!state.watching);
            verify(!dim.enabled && !off.enabled);
            state.onBattery = false;
            verify(state.watching);
        }

        function test_veil_eases_in_and_vanishes_at_once() {
            const veil = createTemporaryObject(veilFixture, root);
            compare(veil.opacity, 0);
            verify(!veil.visible);
            verify(!veil.enabled && !veil.activeFocusOnTab);
            compare(veil.fadeIn, 1500);
            veil.shown = true;
            tryVerify(() => veil.opacity > 0 && veil.visible);
            tryVerify(() => veil.opacity === 1, 3000);
            compare(findChild(veil, "idleDimShade").opacity, veil.depth);
            veil.shown = false;
            compare(veil.opacity, 0, "input removes the dim in the same frame");
            verify(!veil.visible);
            config.reducedMotion = true;
            compare(veil.fadeIn, 200);
            veil.shown = true;
            tryVerify(() => veil.opacity === 1, 1000);
            veil.shown = false;
            compare(veil.opacity, 0);
            config.reducedMotion = false;
        }

        function test_card_saves_each_source_and_explains_limits() {
            const card = createTemporaryObject(cardFixture, root);
            verify(card !== null);
            const status = findChild(card, "idleScreenStatus");
            verify(status.text.includes("5분 뒤 어둡게"));
            for (const name of ["idleDim_ac", "idleOff_ac", "idleDim_battery", "idleOff_battery"]) {
                const choice = findChild(card, name);
                verify(choice !== null && choice.visible, name);
                verify(choice.height >= 48, name);
            }
            compare(findChild(card, "idleDim_battery").currentValue, 2);
            compare(findChild(card, "idleOrder_ac").text, "5분 뒤 어둡게 → 10분 뒤 화면 끄기 → 15분 뒤 잠금");
            verify(!findChild(card, "idleOffReason").visible);
            // Keyboard reaches the choices.
            const dimAc = findChild(card, "idleDim_ac");
            dimAc.forceActiveFocus(Qt.TabFocusReason);
            verify(dimAc.activeFocus);
            const store = findChild(config, "settingsStore");
            verify(card.choose("battery", "off", 15));
            verify(card.pendingKey !== "" && !card.canEdit);
            verify(!card.choose("ac", "dim", 1), "one save at a time");
            store.finishSave();
            tryVerify(() => card.pendingKey === "" && config.idleOffBatteryMinutes === 15);
            compare(findChild(card, "idleOff_battery").currentValue, 15);
            compare(card.saveMessage, "");
            compare(config.idleOffAcMinutes, 10, "the other source is untouched");
            // Dim at or after off: shown as skipped, never rejected.
            verify(card.choose("ac", "dim", 30));
            store.finishSave();
            tryVerify(() => config.idleDimAcMinutes === 30);
            compare(findChild(card, "idleOrder_ac").text, "10분 뒤 화면 끄기 → 15분 뒤 잠금");
            verify(!card.choose("ac", "dim", 3), "only offered minutes");
            verify(card.choose("ac", "off", 0));
            store.failSave();
            tryVerify(() => card.pendingKey === "");
            verify(card.saveMessage.includes("저장하지 못했습니다"));
            compare(config.idleOffAcMinutes, 10);
            // The store reloads after a failed write; let it settle.
            tryVerify(() => config.recoveringStore !== true);
            // Without output power control the off choice is hidden, with a reason.
            policyStub.outputPowerAvailable = false;
            verify(!findChild(card, "idleOff_ac").visible);
            verify(!findChild(card, "idleOff_battery").visible);
            verify(findChild(card, "idleOffReason").visible);
            policyStub.inhibited = true;
            verify(status.text.includes("화면 켜 두기"));
            config.settingsWritable = false;
            verify(!card.canEdit);
            verify(!card.choose("ac", "dim", 1));
        }

        function test_card_outside_the_marshmallow_compositor_says_why() {
            const card = createTemporaryObject(bareCardFixture, root);
            const status = findChild(card, "idleScreenStatus");
            verify(status.text.includes("마시멜로 컴포지터"));
            verify(!findChild(card, "idleDim_ac").visible);
            verify(!findChild(card, "idleOffReason").visible);
            verify(!card.choose("ac", "dim", 1));
        }
    }
}
