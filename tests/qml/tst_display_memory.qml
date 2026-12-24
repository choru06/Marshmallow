// SPDX-License-Identifier: MIT
// Display settings remembered per monitor, with the helper doubled: no
// marshmallow-daemon or wlr-randr runs, and nothing touches a real display.
import QtQuick
import QtTest
import "../../companion-shell" as Shell
import "../../companion-shell/standalone" as Standalone

Item {
    id: root
    width: 420
    height: 600
    Shell.Config { id: config }
    Component {
        id: memoryFactory
        Standalone.DisplayMemoryState { theme: config; settleMs: 10; command: ["fixture-daemon", "--outputctl"] }
    }

    readonly property var panel: ({name: "eDP-1", scale: 1.5, rotation: "normal", make: "BOE", model: "0x0BCA",
        mode: "2256x1504@59.999001", modes: ["2256x1504@59.999001"], position: "0x0"})
    readonly property var dell: ({name: "DP-2", scale: 1, rotation: "normal", make: "Dell Inc.", model: "DELL U2720Q",
        serial: "ABC123", mode: "1920x1080@60.000000", modes: ["3840x2160@59.997002", "1920x1080@60.000000"], position: "1504x0"})
    // Confirmed earlier: 4K at 200 %, to the right of the laptop panel.
    readonly property var dellEntry: ({make: "Dell Inc.", model: "DELL U2720Q", serial: "ABC123",
        mode: "3840x2160@59.997002", scale: 2, rotation: "normal",
        place: {side: "right", anchor: JSON.stringify(["connector", "BOE", "0x0BCA", "eDP-1", "1e1750b4"])}})

    TestCase {
        name: "DisplayMemory"
        when: windowShown
        readonly property var store: findChild(config, "settingsStore")

        function init() {
            tryCompare(config, "settingsLoaded", true);
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({animationsEnabled: false, displayMemory: [root.dellEntry]}));
        }
        function make(names) {
            const memory = createTemporaryObject(memoryFactory, root, {screenNames: names});
            verify(memory !== null);
            return memory;
        }
        function preview(outputs) {
            return {canApply: true, canChangeMode: true, canArrange: true, expectedState: "e".repeat(64), outputs: outputs};
        }
        function finishProbe(memory, value) {
            const probe = findChild(memory, "displayMemoryProbe");
            tryVerify(() => probe.running, 2000);
            const worker = findChild(probe, "bridgeWorker");
            compare(worker.command.slice(-2), ["--outputctl", "--preview"]);
            worker.stdout.text = JSON.stringify({ok: true, value: value});
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !probe.running);
            wait(0);
        }
        function end(worker, last) {
            worker.stdout.read(JSON.stringify({event: last}));
            worker.running = false;
            worker.exited(0, 0);
            wait(0);
        }

        function test_remembered_monitor_is_restored_when_it_appears_with_a_notice_and_revert() {
            const memory = make(["eDP-1"]);
            const restored = [], ended = [];
            memory.restored.connect(output => restored.push(output));
            memory.restoreEnded.connect((output, kept) => ended.push([output, kept]));
            // Session start: the panel has nothing remembered.
            finishProbe(memory, preview([root.panel]));
            const worker = findChild(memory, "displayMemoryApply");
            verify(!worker.running);
            // The monitor is plugged in.
            memory.screenNames = ["eDP-1", "DP-2"];
            finishProbe(memory, preview([root.panel, root.dell]));
            tryVerify(() => worker.running);
            compare(worker.command, ["fixture-daemon", "--outputctl", "--expected-state", "e".repeat(64), "--apply", "--gui-confirm",
                "--restore", "--output", "DP-2", "--mode", "3840x2160@59.997002", "--scale", "2"]);
            verify(memory.busy);
            // A pending event for another change is answered with REVERT.
            worker.stdout.read(JSON.stringify({event: "pending", seconds: 15, restore: true, output: "DP-2", transform: "normal", scale: 1}));
            compare(worker.writes, ["REVERT\n"]);
            verify(!memory.noticeActive);
            compare(restored, []);
            end(worker, "reverted");
            // Refused before anything was offered: it ends quietly.
            compare(ended, []);
            verify(!memory.busy);
            // Unplug and plug again: the notice offers "되돌리기" for 15 seconds.
            memory.screenNames = ["eDP-1"];
            memory.screenNames = ["eDP-1", "DP-2"];
            finishProbe(memory, preview([root.panel, root.dell]));
            tryVerify(() => worker.running);
            const before = worker.writes.length;
            worker.stdout.read(JSON.stringify({event: "pending", seconds: 15, restore: true, output: "DP-2", transform: "normal",
                scale: 2, mode: "3840x2160@59.997002"}));
            compare(restored, ["DP-2"]);
            verify(memory.noticeActive);
            compare(memory.noticeOutput, "DP-2");
            verify(memory.revert());
            compare(worker.writes.slice(before), ["REVERT\n"]);
            verify(!memory.noticeActive);
            verify(!memory.revert());
            end(worker, "reverted");
            compare(ended, [["DP-2", false]]);
            // Without an answer the helper keeps the settings.
            memory.screenNames = ["eDP-1"];
            memory.screenNames = ["eDP-1", "DP-2"];
            finishProbe(memory, preview([root.panel, root.dell]));
            tryVerify(() => worker.running);
            worker.stdout.read(JSON.stringify({event: "pending", seconds: 15, restore: true, output: "DP-2", transform: "normal",
                scale: 2, mode: "3840x2160@59.997002"}));
            verify(memory.noticeActive);
            end(worker, "kept");
            compare(ended[1], ["DP-2", true]);
            verify(!memory.noticeActive);
            // A monitor that stays connected is never touched again.
            memory.screenNames = ["eDP-1", "DP-2"];
            wait(50);
            verify(!findChild(memory, "displayMemoryProbe").running);
            verify(!worker.running);
        }

        function test_a_mode_no_longer_advertised_or_memory_off_leaves_the_monitor_alone() {
            const memory = make(["eDP-1", "DP-2"]);
            finishProbe(memory, preview([root.panel, Object.assign({}, root.dell, {modes: ["1920x1080@60.000000"]})]));
            const worker = findChild(memory, "displayMemoryApply");
            wait(50);
            verify(!worker.running);
            config.applyOptions(config.normalized({animationsEnabled: false, displayMemory: [root.dellEntry], displayMemoryEnabled: false}));
            memory.screenNames = ["eDP-1"];
            memory.screenNames = ["eDP-1", "DP-2"];
            wait(50);
            verify(!findChild(memory, "displayMemoryProbe").running);
            verify(!memory.remember("DP-2"));
            verify(!memory.remembered(root.dell));
        }

        function test_remember_and_forget_write_the_settings_once_identity_is_unique() {
            config.applyOptions(config.normalized({animationsEnabled: false, displayMemory: []}));
            const memory = make([]);
            const answers = [];
            memory.rememberFinished.connect((output, ok, message) => answers.push([output, ok, message]));
            verify(memory.remember("DP-2"));
            finishProbe(memory, preview([root.panel, Object.assign({}, root.dell, {scale: 1.5})]));
            tryVerify(() => config.pendingOptions !== null);
            store.finishSave();
            tryVerify(() => config.displayMemory.length === 1);
            compare(config.displayMemory[0].serial, "ABC123");
            compare(config.displayMemory[0].scale, 1.5);
            compare(config.displayMemory[0].place.side, "right");
            compare(answers.length, 1);
            compare(answers[0][0], "DP-2");
            verify(answers[0][1]);
            verify(answers[0][2].includes("기억했습니다"));
            verify(memory.remembered(root.dell));
            // Two of the same monitor: nothing is remembered, and the user is told.
            tryVerify(() => config.pendingOptions === null);
            verify(memory.remember("DP-2"));
            finishProbe(memory, preview([root.panel, root.dell, Object.assign({}, root.dell, {name: "DP-3", position: "3424x0"})]));
            tryVerify(() => answers.length === 2);
            verify(!answers[1][1]);
            verify(answers[1][2].includes("둘 이상"));
            compare(config.pendingOptions, null);
            // Forget removes it.
            verify(memory.forget(root.dell));
            tryVerify(() => config.pendingOptions !== null);
            store.finishSave();
            tryVerify(() => config.displayMemory.length === 0);
            verify(!memory.remembered(root.dell));
            verify(!memory.forget(root.dell));
        }
    }
}
