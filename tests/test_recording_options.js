// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const O = require("./qml_js_loader")("RecordingOptions.js");
const plain = value => JSON.parse(JSON.stringify(value));

// The shape portal_record.recording_plan() prints with --plan --json.
function reply(overrides = {}, audio = {}) {
    return {ok: true, value: Object.assign({
        audio: Object.assign({available: true, reason: null, choices: ["none", "mic", "system", "both"], default: "none",
            mic: "USB 마이크", system: "내장 스피커"}, audio),
        resolution: null, resolutionKnownAfterSelection: true, sourceTypes: ["monitor", "window"],
        folder: "/home/u/Videos/Recordings", freeBytes: 50 * 1024 ** 3, assumedVideoBitrate: 4000000,
        estimatedSeconds: {none: 1800, mic: 1800, system: 1800, both: 1800},
        limits: {maxSeconds: 1800, maxBytes: 2147483648, reserveBytes: 268435456}
    }, overrides)};
}

test("choices become exact portal_record arguments; defaults add none", () => {
    assert.deepEqual(plain(O.commandArgs({})), []);
    assert.deepEqual(plain(O.commandArgs({audio: "none", target: "monitor", multiple: false})), []);
    assert.deepEqual(plain(O.commandArgs({audio: "mic"})), ["--audio", "mic"]);
    assert.deepEqual(plain(O.commandArgs({audio: "system", target: "window"})), ["--audio", "system", "--types", "window"]);
    assert.deepEqual(plain(O.commandArgs({audio: "both", target: "window", multiple: true})),
        ["--audio", "both", "--types", "window", "--multiple"]);
    for (const bad of [null, "mic", {audio: "loud"}, {audio: "--multiple"}, {target: "virtual"},
                       {target: "monitor,window"}, {multiple: "yes"}, {audio: "Mic"}])
        assert.equal(O.commandArgs(bad), null, JSON.stringify(bad));
    assert.equal(O.audioChoice("both"), "both");
    assert.equal(O.audioChoice("__proto__"), "none");
    assert.equal(O.targetChoice("window"), "window");
    assert.equal(O.targetChoice(undefined), "monitor");
});

test("the plan line names time and sound", () => {
    const plan = O.readPlan(reply({estimatedSeconds: {none: 1800, mic: 1500, system: 600, both: 59}}));
    assert.equal(O.planLine(plan, "none"), "최대 30분(녹화 제한) 녹화 가능 · 소리 없음");
    assert.equal(O.planLine(plan, "mic"), "약 25분 녹화 가능 · 마이크 포함");
    assert.equal(O.planLine(plan, "system"), "약 10분 녹화 가능 · 시스템 소리 포함");
    assert.equal(O.planLine(plan, "both"), "약 59초 녹화 가능 · 마이크·시스템 소리 포함");
    assert.equal(O.planLine(null, "mic", "loading"), "녹화 가능 시간을 확인하고 있습니다.");
    assert.equal(O.planLine(null, "mic", "failed"), "녹화 가능 시간을 확인하지 못했습니다 · 마이크 포함");
    const longer = O.readPlan(reply({estimatedSeconds: {none: 9000}, limits: {maxSeconds: 4 * 3600}}, {choices: ["none"], available: false, reason: "wpctl-missing"}));
    assert.equal(O.planLine(longer, "none"), "약 2시간 30분 녹화 가능 · 소리 없음");
    assert.equal(O.durationText(3600), "약 1시간");
    const full = O.readPlan(reply({estimatedSeconds: {none: 0, mic: 0, system: 0, both: 0}}));
    assert.equal(O.planLine(full, "none"), "저장 공간이 부족해 녹화할 수 없습니다.");
    const unknown = O.readPlan(reply({freeBytes: null, estimatedSeconds: {none: null, mic: null, system: null, both: null}}));
    assert.equal(O.planLine(unknown, "system"), "저장 공간을 확인하지 못해 녹화 가능 시간을 모릅니다 · 시스템 소리 포함");
});

test("plans are validated, and only offered sound and targets are choices", () => {
    assert.equal(O.readPlan({ok: false}), null);
    assert.equal(O.readPlan({ok: true, value: {}}), null);
    assert.equal(O.readPlan(null), null);
    const partial = O.readPlan(reply({sourceTypes: ["monitor"]}, {choices: ["none", "system", "loud"], mic: null}));
    assert.deepEqual(plain(partial.choices), ["none", "system"]);
    assert.deepEqual(plain(O.audioOptions(partial)), [["none", "없음"], ["system", "시스템 소리"]]);
    assert.deepEqual(plain(O.targetOptions(partial)), [["monitor", "화면"]]);
    assert.equal(O.audioAvailable(partial, "mic"), false);
    assert.equal(O.audioAvailable(null, "mic"), true);
    // Before a plan, or when the portal could not be asked, window stays on offer.
    assert.deepEqual(plain(O.audioOptions(null)).map(o => o[0]), ["none", "mic", "system", "both"]);
    assert.deepEqual(plain(O.targetOptions(null)).map(o => o[0]), ["monitor", "window"]);
    assert.deepEqual(plain(O.targetOptions(O.readPlan(reply({sourceTypes: null})))).map(o => o[0]), ["monitor", "window"]);
    const labelled = O.readPlan(reply({}, {mic: "Mic\u0007 one\n", system: "  "}));
    assert.equal(labelled.mic, "Mic one");
    assert.equal(labelled.system, null);
    assert.equal(O.deviceLine(labelled, "both"), "마이크: Mic one · 출력: 확인 불가");
    assert.equal(O.deviceLine(labelled, "none"), "");
});

test("what portal_record could not verify is said plainly", () => {
    const none = O.readPlan(reply({sourceTypes: null}, {available: false, reason: "no-default-device", choices: ["none"], mic: null, system: null}));
    assert.deepEqual(plain(O.planNotes(none, "mic")), [
        "지난번 소리 선택(마이크)을 지금은 쓸 수 없어 소리 없이 녹화합니다.",
        "기본 입력·출력 장치를 확인할 수 없습니다. 소리 없이 녹화할 수 있습니다.",
        "ScreenCast Portal을 확인하지 못해 창 녹화 지원 여부를 모릅니다."]);
    const micOnly = O.readPlan(reply({sourceTypes: ["monitor"]}, {choices: ["none", "mic"], system: null}));
    assert.deepEqual(plain(O.planNotes(micOnly, "mic")), [
        "기본 출력 장치를 확인할 수 없어 시스템 소리는 고를 수 없습니다.",
        "이 Portal은 창 녹화를 지원하지 않습니다."]);
    const noMixer = O.readPlan(reply({}, {choices: ["none", "mic", "system"]}));
    assert.deepEqual(plain(O.planNotes(noMixer, "both")), [
        "지난번 소리 선택(마이크·시스템 소리)을 지금은 쓸 수 없어 소리 없이 녹화합니다.",
        "두 음원을 섞는 GStreamer audiomixer가 없어 둘 다 녹음할 수는 없습니다."]);
    assert.deepEqual(plain(O.planNotes(O.readPlan(reply()), "both")), []);
    assert.deepEqual(plain(O.planNotes(null, "mic")), []);
    for (const reason of ["wpctl-missing", "gstreamer-audio-missing", "pulse-compat-missing"])
        assert.ok(O.planNotes(O.readPlan(reply({}, {available: false, reason, choices: ["none"]})), "none")[0]
            .endsWith("소리 없이 녹화할 수 있습니다."), reason);
});

test("summaries, progress and the result report", () => {
    assert.equal(O.summary({}), "화면 하나 · 소리 없음");
    assert.equal(O.summary({audio: "mic", target: "window", multiple: true}), "창 여러 개 · 마이크");
    assert.equal(O.selectingMessage({}), "녹화할 화면을 선택하세요. 소리는 녹음하지 않습니다.");
    assert.equal(O.selectingMessage({audio: "system", target: "window"}), "녹화할 창을 선택하세요. 시스템 소리를 함께 녹음합니다.");
    assert.equal(O.recordingMessage({}, []), "녹화 중 · 소리 없음");
    assert.equal(O.recordingMessage({audio: "mic"}, [{width: 1920, height: 1080}]), "녹화 중 · 마이크 · 1920×1080");
    assert.equal(O.streamsLabel([{width: 0, height: 5}]), "크기 미상");
    assert.equal(O.streamsLabel("1920"), "");
    const path = "/home/u/Videos/Recordings/marshmallow-20261224-101010-" + "a".repeat(32) + ".webm";
    assert.equal(O.resultText("saved", path, "", ""), "녹화를 저장했습니다: marshmallow-20261224-101010-" + "a".repeat(32) + ".webm");
    assert.equal(O.resultText("saved", path, "30분 녹화 제한에 도달하여", "").split(":")[0], "30분 녹화 제한에 도달하여 녹화를 저장했습니다");
    assert.equal(O.resultText("error", "", "", "소리가 기록되지 않아 저장하지 않았습니다."), "소리가 기록되지 않아 저장하지 않았습니다.");
    assert.equal(O.resultText("error", "", "", ""), "녹화를 저장하지 못했습니다.");
});

test("every reason portal_record.py reports has shell words", () => {
    const source = require("node:fs").readFileSync(require("node:path").join(__dirname, "../companion-shell/portal_record.py"), "utf8");
    const block = source.slice(source.indexOf("AUDIO_REASONS = {"), source.indexOf("}", source.indexOf("AUDIO_REASONS = {")));
    const keys = [...block.matchAll(/'([a-z-]+)':/g)].map(m => m[1]).sort();
    assert.ok(keys.length >= 4);
    assert.deepEqual(Object.keys(O.audioReasons).sort(), keys);
    const choices = source.match(/AUDIO_CHOICES = \(([^)]*)\)/)[1].match(/'(\w+)'/g).map(x => x.slice(1, -1));
    assert.deepEqual(plain(O.audioChoices), choices);
});
