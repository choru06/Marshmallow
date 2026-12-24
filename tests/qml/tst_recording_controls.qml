// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell
import "../../companion-shell" as Shell

Item {
    id: root
    width: 720
    height: 640
    Shell.Config { id: config }
    Shell.RecordingState { id: recording; allowed: true }
    Shell.RecordingSheet {
        id: sheet
        width: 360
        theme: config
        recording: recording
        visible: !recording.busy
    }
    Shell.RecordingChip {
        id: chip
        x: 400
        width: implicitWidth
        height: implicitHeight
        theme: config
        recording: recording
    }
    TestCase {
        name: "RecordingControls"
        when: windowShown

        function worker() { return findChild(recording, "recordingWorker"); }
        function line(value) { worker().stdout.read(JSON.stringify(value)); }
        function finish(code) {
            worker().running = false;
            worker().exited(code, 0);
            tryCompare(recording, "phase", "idle");
        }
        function planWorker() { return findChild(findChild(sheet, "recordingPlanRequest"), "bridgeWorker"); }
        function reply(value) {
            const process = planWorker();
            tryVerify(() => process.running);
            process.stdout.text = JSON.stringify(value);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(0, 0);
            tryVerify(() => !findChild(sheet, "recordingPlanRequest").running);
        }
        function plan(audio, overrides) {
            return {ok: true, value: Object.assign({
                audio: Object.assign({available: true, reason: null, choices: ["none", "mic", "system", "both"],
                    default: "none", mic: "USB 마이크", system: "내장 스피커"}, audio || {}),
                resolution: null, resolutionKnownAfterSelection: true, sourceTypes: ["monitor", "window"],
                folder: "/test-home/Videos/Recordings", freeBytes: 20 * 1024 * 1024 * 1024, assumedVideoBitrate: 4000000,
                estimatedSeconds: {none: 1800, mic: 1500, system: 1500, both: 1500},
                limits: {maxSeconds: 1800, maxBytes: 2147483648, reserveBytes: 268435456}
            }, overrides || {})};
        }
        function savedPath() {
            return "/test-home/Videos/Recordings/marshmallow-20261224-101010-" + "c".repeat(32) + ".webm";
        }
        function text(name) { return findChild(sheet, name).text; }
        function choose(name, index) {
            const option = findChild(findChild(sheet, name), "segmentOption_" + index);
            verify(!!option, name + " option " + index);
            tryVerify(() => option.visible && option.enabled && option.width > 0);
            verify(option.height >= 48);
            option.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
        }

        function drainPlan() {
            const process = planWorker();
            if (!process.running) return;
            process.stdout.text = JSON.stringify({ok: false});
            process.stdout.streamFinished();
            process.running = false;
            process.exited(1, 0);
            tryVerify(() => !findChild(sheet, "recordingPlanRequest").running);
        }
        function init() {
            failOnWarning(/.*/);
            drainPlan();
            tryCompare(config, "settingsLoaded", true);
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.applyOptions(config.normalized({recordingAudio: "none", animationsEnabled: false}));
            recording.allowed = true;
            recording.nativeMode = false;
            recording.audioChoice = "none";
            recording.targetKind = "monitor";
            recording.multipleSources = false;
            recording.recentRecordings = [];
            recording.lastPath = "";
            recording.lastResult = null;
            chip.resultTimeout = 12000;
            // Signals accumulate on the shared worker stand-in; count per test.
            worker().sentSignals = [];
            root.forceActiveFocus(Qt.OtherFocusReason);
            mouseMove(root, 5, root.height - 5);
            sheet.plan = null;
            sheet.planState = "idle";
            sheet.plannedAt = 0;
        }
        function cleanup() {
            drainPlan();
            if (recording.busy) {
                worker().running = false;
                worker().exited(1, 0);
                tryCompare(recording, "phase", "idle");
            }
            recording.lastResult = null;
        }

        function test_sheet_choices_become_portal_arguments_and_sound_is_remembered() {
            verify(sheet.refresh());
            verify(planWorker().command[2].endsWith("/portal_record.py"));
            compare(planWorker().command.slice(-2), ["--plan", "--json"]);
            compare(text("recordingPlanLine"), "녹화 가능 시간을 확인하고 있습니다.");
            reply(plan());
            compare(sheet.planState, "ready");
            compare(text("recordingPlanLine"), "최대 30분(녹화 제한) 녹화 가능 · 소리 없음");
            verify(!findChild(sheet, "recordingDeviceLine").visible);

            const store = findChild(config, "settingsStore");
            choose("recordingAudioChoice", 1);
            compare(recording.audioChoice, "mic");
            compare(config.editingOptions.recordingAudio, "mic");
            store.finishSave();
            tryCompare(config, "recordingAudio", "mic");
            compare(text("recordingPlanLine"), "약 25분 녹화 가능 · 마이크 포함");
            compare(text("recordingDeviceLine"), "마이크: USB 마이크");

            choose("recordingTargetChoice", 1);
            compare(recording.targetKind, "window");
            const many = findChild(sheet, "recordingMultipleToggle");
            verify(many.height >= 48);
            many.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(recording.multipleSources, true);
            compare(recording.optionSummary, "창 여러 개 · 마이크");

            verify(recording.start());
            compare(worker().command.slice(3), ["--shell", "--audio", "mic", "--types", "window", "--multiple"]);
            compare(recording.message, "녹화할 창을 선택하세요. 마이크 소리를 함께 녹음합니다.");
            // The sheet steps aside while a recording owns the choices.
            verify(!sheet.shown);
            verify(!sheet.chooseAudio("none"));
            compare(recording.audioChoice, "mic");
        }

        function test_remembered_sound_falls_back_plainly_when_unverified() {
            const store = findChild(config, "settingsStore");
            config.setOption("recordingAudio", "both");
            store.finishSave();
            tryCompare(config, "recordingAudio", "both");
            // The saved choice is the starting point before anything is checked.
            tryCompare(recording, "audioChoice", "both");
            verify(sheet.refresh());
            reply(plan({choices: ["none", "mic"], system: null}, {sourceTypes: null,
                estimatedSeconds: {none: 600, mic: 540}}));
            compare(recording.audioChoice, "none");
            compare(config.editingOptions.recordingAudio, "both", "a missing device today does not rewrite the setting");
            compare(sheet.audioOptions.map(option => option[0]), ["none", "mic"]);
            compare(sheet.targetOptions.map(option => option[0]), ["monitor", "window"]);
            compare(text("recordingPlanLine"), "약 10분 녹화 가능 · 소리 없음");
            compare(text("recordingPlanNote0"), "지난번 소리 선택(마이크·시스템 소리)을 지금은 쓸 수 없어 소리 없이 녹화합니다.");
            compare(text("recordingPlanNote1"), "기본 출력 장치를 확인할 수 없어 시스템 소리는 고를 수 없습니다.");
            compare(text("recordingPlanNote2"), "ScreenCast Portal을 확인하지 못해 창 녹화 지원 여부를 모릅니다.");
            verify(!sheet.chooseAudio("system"));

            // A failed plan says so instead of inventing a time.
            sheet.plannedAt = 0;
            verify(sheet.refresh());
            const process = planWorker();
            tryVerify(() => process.running);
            process.stdout.text = "";
            process.stdout.streamFinished();
            process.running = false;
            process.exited(1, 0);
            tryCompare(sheet, "planState", "failed");
            compare(text("recordingPlanLine"), "녹화 가능 시간을 확인하지 못했습니다 · 마이크·시스템 소리 포함");
        }

        function test_unsupported_window_target_hides_the_choice() {
            verify(sheet.refresh());
            recording.targetKind = "window";
            reply(plan({available: false, reason: "wpctl-missing", choices: ["none"], mic: null, system: null},
                {sourceTypes: ["monitor"]}));
            compare(recording.targetKind, "monitor");
            verify(!findChild(sheet, "recordingTargetChoice").visible);
            compare(text("recordingPlanNote0"), "WirePlumber(wpctl)가 없어 음원을 확인할 수 없습니다. 소리 없이 녹화할 수 있습니다.");
            compare(text("recordingPlanNote1"), "이 Portal은 창 녹화를 지원하지 않습니다.");
        }

        function test_stop_chip_shows_elapsed_and_stops_by_keyboard() {
            verify(!chip.visible);
            verify(recording.start());
            tryVerify(() => chip.visible);
            const stop = findChild(chip, "recordingStopButton");
            compare(stop.text, "취소");
            line({phase: "connecting", streams: [{width: 1920, height: 1080}]});
            line({phase: "recording"});
            compare(recording.message, "녹화 중 · 소리 없음 · 1920×1080");
            recording.elapsed = 83;
            compare(findChild(chip, "recordingElapsed").text, "01:23");
            compare(stop.text, "중지");
            compare(stop.Accessible.name, "녹화 중지, 01:23 경과");
            verify(stop.width >= 48);
            compare(stop.height, 48);
            stop.forceActiveFocus(Qt.TabFocusReason);
            verify(stop.activeFocus);
            keyClick(Qt.Key_Return);
            compare(recording.phase, "stopping");
            compare(worker().sentSignals.slice(-1)[0], 2);
            compare(findChild(chip, "recordingElapsed").text, "저장 중");
            verify(!stop.enabled);
            // The stop path is RecordingState's: a second press is refused there.
            keyClick(Qt.Key_Space);
            compare(worker().sentSignals.filter(number => number === 2).length, 1);

            line({phase: "stopping", reason: "manual"});
            line({phase: "saved", path: savedPath()});
            finish(0);
            const card = findChild(chip, "recordingResultCard");
            tryVerify(() => chip.visible && card.visible);
            compare(findChild(chip, "recordingResultText").text,
                "녹화를 저장했습니다: marshmallow-20261224-101010-" + "c".repeat(32) + ".webm");
            const folder = findChild(chip, "recordingOpenFolder");
            verify(folder.visible && folder.height >= 48);
            folder.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(Quickshell.testDetached.slice(-1)[0], ["xdg-open", "/test-home/Videos/Recordings"]);
            compare(recording.lastResult, null);
            tryVerify(() => !chip.visible);
        }

        function test_pointer_stop_and_failure_reason_with_close() {
            verify(recording.start());
            line({phase: "connecting"});
            line({phase: "recording"});
            const stop = findChild(chip, "recordingStopButton");
            tryVerify(() => stop.visible && stop.width > 0);
            mouseClick(stop);
            compare(recording.phase, "stopping");
            line({phase: "error", reason: "finalize-audio", message: "소리가 기록되지 않아 저장하지 않았습니다. 음원 장치를 확인하세요."});
            finish(1);
            tryVerify(() => findChild(chip, "recordingResultCard").visible);
            compare(findChild(chip, "recordingResultText").text, "소리가 기록되지 않아 저장하지 않았습니다. 음원 장치를 확인하세요.");
            verify(!findChild(chip, "recordingOpenFolder").visible);
            const close = findChild(chip, "recordingResultClose");
            verify(close.height >= 48);
            close.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Escape);
            compare(recording.lastResult, null);
        }

        function test_result_card_leaves_by_itself_and_cancel_leaves_none() {
            chip.resultTimeout = 50;
            verify(recording.start());
            line({phase: "error", message: "이미 다른 녹화가 진행 중입니다."});
            finish(1);
            tryVerify(() => chip.visible);
            // Not while someone is on it with the keyboard.
            const close = findChild(chip, "recordingResultClose");
            close.forceActiveFocus(Qt.TabFocusReason);
            wait(200);
            verify(recording.lastResult !== null);
            root.forceActiveFocus(Qt.OtherFocusReason);
            tryCompare(recording, "lastResult", null);
            tryVerify(() => !chip.visible);

            verify(recording.start());
            line({phase: "cancelled"});
            finish(0);
            compare(recording.lastResult, null);
            verify(!chip.visible);
        }
    }
}
