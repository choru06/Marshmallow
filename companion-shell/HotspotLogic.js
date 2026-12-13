// SPDX-License-Identifier: MIT
.pragma library

// Wi-Fi hotspot card (HotspotCard.qml). The daemon validates everything
// again; these checks only let the form explain a problem before sending.
// No function here keeps, logs or copies a password.

function utf8Length(text) {
    let length = 0;
    for (const character of String(text)) {
        const code = character.codePointAt(0);
        length += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    }
    return length;
}

// Control, invisible format and bidi characters, as the daemon refuses them.
const hiddenCharacters = /[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/;

// An SSID: 1 to 32 UTF-8 bytes, not only spaces.
function nameProblem(name) {
    if (typeof name !== "string" || name.trim() === "") return "name-empty";
    if (hiddenCharacters.test(name)) return "name-invalid";
    return utf8Length(name) > 32 ? "name-long" : "";
}

// A WPA passphrase: 8 to 63 printable ASCII characters. Empty keeps the
// saved password, so it is only allowed once a profile exists.
function passwordProblem(password, saved) {
    if (typeof password !== "string") return "password-invalid";
    if (password === "") return saved === true ? "" : "password-required";
    if (!/^[\x20-\x7e]*$/.test(password)) return "password-invalid";
    if (password.length < 8) return "password-short";
    return password.length > 63 ? "password-long" : "";
}

const problems = {
    "name-empty": "핫스팟 이름을 입력하세요.",
    "name-long": "핫스팟 이름이 너무 깁니다. 영문 32자, 한글 10자 안으로 줄이세요.",
    "name-invalid": "핫스팟 이름에 쓸 수 없는 문자가 있습니다.",
    "password-required": "핫스팟 암호를 입력하세요.",
    "password-short": "암호는 8자 이상이어야 합니다.",
    "password-long": "암호는 63자 이하여야 합니다.",
    "password-invalid": "암호에는 영문, 숫자, 기호와 공백만 쓸 수 있습니다."
};
function problemMessage(code) {
    return Object.prototype.hasOwnProperty.call(problems, code) ? problems[code] : "";
}

// The request body, or null. Only ever passed to the daemon's private
// environment for one start request.
function payload(name, password, saved) {
    if (nameProblem(name) !== "" || passwordProblem(password, saved) !== "") return null;
    return JSON.stringify({name: name, password: password});
}

const reasons = {
    "no-device": "Wi-Fi 장치를 찾을 수 없어 핫스팟을 만들 수 없습니다.",
    "ap-unsupported": "이 컴퓨터의 Wi-Fi 장치는 핫스팟(AP 모드)을 지원하지 않습니다.",
    "wifi-off": "Wi-Fi가 꺼져 있습니다. Wi-Fi를 켠 뒤 핫스팟을 시작하세요."
};

// A daemon status reply, checked field by field; null when malformed.
function status(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    for (const key of ["supported", "active", "activating", "saved", "disconnects"])
        if (typeof value[key] !== "boolean") return null;
    if (typeof value.reason !== "string" || typeof value.name !== "string" || typeof value.current !== "string") return null;
    if (value.supported !== (value.reason === "")) return null;
    const suggested = typeof value.suggestedPassword === "string" && passwordProblem(value.suggestedPassword, false) === ""
        ? value.suggestedPassword : "";
    return {supported: value.supported, reason: value.reason, active: value.active, activating: value.activating,
            saved: value.saved, name: value.name, disconnects: value.disconnects, current: value.current,
            suggestedPassword: value.saved ? "" : suggested};
}

function reasonText(state) {
    if (!state || state.supported) return "";
    return Object.prototype.hasOwnProperty.call(reasons, state.reason) ? reasons[state.reason]
        : "핫스팟을 사용할 수 없습니다.";
}

// One line under the heading.
function summary(state, busy) {
    if (busy === "start") return "핫스팟을 켜는 중…";
    if (busy === "stop") return "핫스팟을 끄는 중…";
    if (!state) return busy === "status" ? "상태를 확인하는 중…" : "상태를 확인하지 못했습니다";
    if (state.active) return "켜짐 · ‘" + state.name + "’";
    if (state.activating) return "켜는 중 · ‘" + state.name + "’";
    return state.supported ? "꺼짐" : "사용할 수 없음";
}

// Said before the user starts, never after.
function warning(state) {
    if (!state || !state.disconnects || state.active) return "";
    const current = state.current !== "" ? "‘" + state.current + "’ " : "";
    return "이 Wi-Fi 장치는 연결과 핫스팟을 함께 할 수 없습니다. 핫스팟을 켜면 지금 연결된 Wi-Fi "
        + current + "연결이 끊어지고, 핫스팟을 끄면 저장된 Wi-Fi에 다시 연결됩니다.";
}

const failures = {
    timeout: "핫스팟 요청이 끝나지 않았습니다. 상태를 다시 확인하세요.",
    "process-exit": "핫스팟 도우미가 응답하지 않았습니다. 다시 시도하세요.",
    "invalid-response": "핫스팟 상태를 읽지 못했습니다. 다시 시도하세요."
};

// The daemon's own message for a known refusal, else a plain fallback.
// Never retried automatically: the user presses the button again.
function failure(result) {
    if (result && typeof result.message === "string" && result.message !== "") return result.message;
    const code = result && typeof result.error === "string" ? result.error : "";
    return Object.prototype.hasOwnProperty.call(failures, code) ? failures[code] : "핫스팟 요청을 완료하지 못했습니다.";
}

// A denied or dismissed authorization: say so, and do not retry.
function denied(result) {
    return !!result && result.error === "not-authorized";
}
