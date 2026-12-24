// SPDX-License-Identifier: MIT
.pragma library

// Screen recording choices for portal_record.py and the words that describe
// them. Pure: RecordingState builds argv from these, RecordingSheet shows the
// `--plan --json` reply, and node tests check both without Qt.

var audioChoices = ["none", "mic", "system", "both"];
var targetChoices = ["monitor", "window"];
var audioNames = {none: "없음", mic: "마이크", system: "시스템 소리", both: "둘 다"};
var audioSummaries = {none: "소리 없음", mic: "마이크", system: "시스템 소리", both: "마이크·시스템 소리"};
var targetNames = {monitor: "화면", window: "창"};
// portal_record.AUDIO_REASONS, in shell wording.
var audioReasons = {
    "wpctl-missing": "WirePlumber(wpctl)가 없어 음원을 확인할 수 없습니다.",
    "gstreamer-audio-missing": "GStreamer 오디오 플러그인이 없어 음원을 확인할 수 없습니다.",
    "pulse-compat-missing": "PipeWire의 PulseAudio 호환 서버를 찾지 못해 음원을 확인할 수 없습니다.",
    "no-default-device": "기본 입력·출력 장치를 확인할 수 없습니다."
};

function own(object, key) {
    return !!object && typeof object === "object" && Object.prototype.hasOwnProperty.call(object, key);
}
function audioChoice(value) {
    return audioChoices.indexOf(value) >= 0 ? value : "none";
}
function targetChoice(value) {
    return targetChoices.indexOf(value) >= 0 ? value : "monitor";
}

// Extra portal_record.py arguments after --shell, or null for a value that is
// not one of the choices. Defaults add nothing, so a plain start stays the
// single silent monitor it always was.
function commandArgs(options) {
    if (!options || typeof options !== "object") return null;
    const audio = options.audio === undefined ? "none" : options.audio;
    const target = options.target === undefined ? "monitor" : options.target;
    const multiple = options.multiple === undefined ? false : options.multiple;
    if (audioChoices.indexOf(audio) < 0 || targetChoices.indexOf(target) < 0 || typeof multiple !== "boolean")
        return null;
    const args = [];
    if (audio !== "none") args.push("--audio", audio);
    if (target !== "monitor") args.push("--types", target);
    if (multiple) args.push("--multiple");
    return args;
}

// A validated copy of the `--plan --json` value, or null.
function readPlan(reply) {
    const value = reply && reply.ok === true ? reply.value : null;
    if (!value || typeof value !== "object" || !value.audio || typeof value.audio !== "object") return null;
    const audio = value.audio;
    const choices = Array.isArray(audio.choices)
        ? audioChoices.filter(choice => choice === "none" || audio.choices.indexOf(choice) >= 0) : ["none"];
    const label = text => typeof text === "string" && text.trim() !== "" ? text.replace(/[\x00-\x1f\x7f]/g, "").trim().slice(0, 128) : null;
    const seconds = {};
    for (const choice of choices) {
        const estimate = own(value.estimatedSeconds, choice) ? value.estimatedSeconds[choice] : null;
        seconds[choice] = Number.isSafeInteger(estimate) && estimate >= 0 ? estimate : null;
    }
    const maxSeconds = value.limits && Number.isSafeInteger(value.limits.maxSeconds) && value.limits.maxSeconds > 0
        ? value.limits.maxSeconds : 1800;
    return {
        available: audio.available === true && choices.length > 1,
        reason: typeof audio.reason === "string" ? audio.reason : null,
        choices: choices,
        mic: label(audio.mic),
        system: label(audio.system),
        // null: the portal could not be asked. [] would mean it offers nothing.
        sourceTypes: Array.isArray(value.sourceTypes)
            ? targetChoices.filter(type => value.sourceTypes.indexOf(type) >= 0) : null,
        freeBytes: Number.isSafeInteger(value.freeBytes) && value.freeBytes >= 0 ? value.freeBytes : null,
        estimatedSeconds: seconds,
        maxSeconds: maxSeconds
    };
}

function audioOptions(plan) {
    const choices = plan ? plan.choices : audioChoices;
    return choices.map(choice => [choice, audioNames[choice]]);
}
// Window recording is offered when the portal lists it, and also when it
// could not be asked; portal_record.py then refuses an unsupported type.
function targetOptions(plan) {
    const types = plan ? plan.sourceTypes : null;
    return targetChoices.filter(type => type === "monitor" || types === null || types.indexOf(type) >= 0)
        .map(type => [type, targetNames[type]]);
}
function audioAvailable(plan, audio) {
    return !plan || plan.choices.indexOf(audio) >= 0;
}

function durationText(seconds) {
    if (!Number.isSafeInteger(seconds) || seconds <= 0) return "";
    if (seconds < 60) return "약 " + seconds + "초";
    const minutes = Math.floor(seconds / 60);
    if (minutes < 60) return "약 " + minutes + "분";
    const hours = Math.floor(minutes / 60), rest = minutes % 60;
    return "약 " + hours + "시간" + (rest ? " " + rest + "분" : "");
}
function audioSuffix(audio) {
    audio = audioChoice(audio);
    return audio === "none" ? "소리 없음" : audioSummaries[audio] + " 포함";
}

// One line under the choices, e.g. "약 25분 녹화 가능 · 마이크 포함".
function planLine(plan, audio, state) {
    audio = audioChoice(audio);
    if (!plan) {
        if (state === "loading") return "녹화 가능 시간을 확인하고 있습니다.";
        return "녹화 가능 시간을 확인하지 못했습니다 · " + audioSuffix(audio);
    }
    if (plan.freeBytes === null)
        return "저장 공간을 확인하지 못해 녹화 가능 시간을 모릅니다 · " + audioSuffix(audio);
    const seconds = own(plan.estimatedSeconds, audio) ? plan.estimatedSeconds[audio] : null;
    if (seconds === null) return "녹화 가능 시간을 확인하지 못했습니다 · " + audioSuffix(audio);
    if (seconds <= 0) return "저장 공간이 부족해 녹화할 수 없습니다.";
    const limit = Math.floor(plan.maxSeconds / 60);
    const length = seconds >= plan.maxSeconds ? "최대 " + limit + "분(녹화 제한)" : durationText(seconds);
    return length + " 녹화 가능 · " + audioSuffix(audio);
}

// Default devices the chosen sound would use, e.g. "마이크: USB 마이크".
function deviceLine(plan, audio) {
    audio = audioChoice(audio);
    if (!plan || audio === "none") return "";
    const parts = [];
    if (audio === "mic" || audio === "both") parts.push("마이크: " + (plan.mic || "확인 불가"));
    if (audio === "system" || audio === "both") parts.push("출력: " + (plan.system || "확인 불가"));
    return parts.join(" · ");
}

// What portal_record.py could not check, in plain words. remembered is the
// saved sound choice when it is not on offer now.
function planNotes(plan, remembered) {
    const notes = [];
    if (!plan) return notes;
    if (remembered && remembered !== "none" && plan.choices.indexOf(remembered) < 0)
        notes.push("지난번 소리 선택(" + audioSummaries[remembered] + ")을 지금은 쓸 수 없어 소리 없이 녹화합니다.");
    if (!plan.available) {
        notes.push((audioReasons[plan.reason] || "음원을 확인할 수 없습니다.") + " 소리 없이 녹화할 수 있습니다.");
    } else {
        if (!plan.mic) notes.push("기본 마이크를 확인할 수 없습니다.");
        if (!plan.system) notes.push("기본 출력 장치를 확인할 수 없어 시스템 소리는 고를 수 없습니다.");
        if (plan.mic && plan.system && plan.choices.indexOf("both") < 0)
            notes.push("두 음원을 섞는 GStreamer audiomixer가 없어 둘 다 녹음할 수는 없습니다.");
    }
    if (plan.sourceTypes === null) notes.push("ScreenCast Portal을 확인하지 못해 창 녹화 지원 여부를 모릅니다.");
    else if (plan.sourceTypes.indexOf("window") < 0) notes.push("이 Portal은 창 녹화를 지원하지 않습니다.");
    return notes;
}

// The card's line before a recording starts, e.g. "창 · 마이크".
function summary(options) {
    const target = targetChoice(options && options.target);
    const audio = audioChoice(options && options.audio);
    const many = options && options.multiple === true;
    return targetNames[target] + (many ? " 여러 개" : " 하나") + " · " + audioSummaries[audio];
}
var audioRecorded = {mic: "마이크 소리를", system: "시스템 소리를", both: "마이크와 시스템 소리를"};
function selectingMessage(options) {
    const target = targetChoice(options && options.target);
    const audio = audioChoice(options && options.audio);
    return "녹화할 " + targetNames[target] + "을 선택하세요. "
        + (audio === "none" ? "소리는 녹음하지 않습니다." : audioRecorded[audio] + " 함께 녹음합니다.");
}
function recordingMessage(options, streams) {
    const audio = audioChoice(options && options.audio);
    const size = streamsLabel(streams);
    return "녹화 중 · " + audioSummaries[audio] + (size ? " · " + size : "");
}
// "1920×1080", "1920×1080 + 크기 미상" or "" from the connecting line.
function streamsLabel(streams) {
    if (!Array.isArray(streams) || streams.length === 0 || streams.length > 4) return "";
    const valid = value => Number.isSafeInteger(value) && value > 0 && value <= 16383;
    return streams.map(stream => stream && valid(stream.width) && valid(stream.height)
        ? stream.width + "×" + stream.height : "크기 미상").join(" + ");
}

function fileName(path) {
    return typeof path === "string" ? path.slice(path.lastIndexOf("/") + 1) : "";
}
// The top-bar report after a recording ends. kind is "saved" or "error".
function resultText(kind, path, limitPrefix, message) {
    if (kind === "saved") return (limitPrefix ? limitPrefix + " " : "") + "녹화를 저장했습니다: " + fileName(path);
    return typeof message === "string" && message !== "" ? message : "녹화를 저장하지 못했습니다.";
}
