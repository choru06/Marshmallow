// SPDX-License-Identifier: MIT
.pragma library

// What the guide says about typing Korean. Everything is decided from one
// reply of `marshmallow-daemon --helper hangul-input status|add|restore|start`
// (standalone/rust/src/hangul_input.rs). A reply that is missing, malformed
// or at odds with itself says nothing: no state is guessed here.

const engine = "hangul";
const maxIds = 128;
const maxKeys = 8;
const states = ["ready", "engine-missing", "framework-missing", "other-framework", "unknown"];
// Read from QML and the tests, so this one and `start` are `var`.
var blank = {title: "", body: "", note: "", action: "", actionLabel: "", actionName: ""};

function plainObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}

function validId(id) {
    return typeof id === "string" && /^[A-Za-z0-9_.+-]{1,128}$/.test(id);
}

// A group name is the user's own text: bounded and printable, nothing more.
function validGroup(name) {
    if (typeof name !== "string" || /[\u0000-\u001f]/.test(name)) return false;
    const length = Array.from(name).length;
    return length >= 1 && length <= 256;
}

function validIds(ids) {
    if (!Array.isArray(ids) || ids.length > maxIds) return false;
    for (let i = 0; i < ids.length; ++i)
        if (!validId(ids[i]) || ids.indexOf(ids[i]) !== i) return false;
    return true;
}

const keyNames = {
    "Control": "Ctrl", "Control_L": "왼쪽 Ctrl", "Control_R": "오른쪽 Ctrl",
    "Shift_L": "왼쪽 Shift", "Shift_R": "오른쪽 Shift",
    "Alt_L": "왼쪽 Alt", "Alt_R": "오른쪽 Alt",
    "Super_L": "왼쪽 Super", "Super_R": "오른쪽 Super",
    "space": "Space", "Hangul": "한/영", "Hangul_Hanja": "한자", "Zenkaku_Hankaku": "반각/전각"
};

function keyName(name) {
    if (Object.prototype.hasOwnProperty.call(keyNames, name)) return keyNames[name];
    return name.length === 1 ? name.toUpperCase() : name;
}

// fcitx5's own key names ("Control+space") as the names printed on keys.
// Anything the helper could not have reported leaves the keys unsaid.
function keyCaps(keys) {
    if (!Array.isArray(keys) || keys.length < 1 || keys.length > maxKeys) return [];
    const caps = [];
    for (let i = 0; i < keys.length; ++i) {
        const key = keys[i];
        if (typeof key !== "string" || !/^[A-Za-z0-9_+]{1,48}$/.test(key)) return [];
        const parts = key.split("+");
        if (parts.some(part => part === "")) return [];
        const cap = parts.map(keyName).join("+");
        if (caps.indexOf(cap) < 0) caps.push(cap);
    }
    return caps;
}

// One `status` report as the guide uses it, or null.
function status(value) {
    if (!plainObject(value) || value.schema !== 1 || states.indexOf(value.state) < 0) return null;
    const grouped = value.group !== null && value.group !== undefined;
    if (grouped && (!validGroup(value.group) || !validIds(value.ids))) return null;
    const ids = grouped ? value.ids.slice() : null;
    const configured = grouped && ids.indexOf(engine) >= 0;
    // The state has to agree with the list it came with.
    const listed = value.state === "ready" || value.state === "engine-missing";
    if (listed !== grouped || (grouped && configured !== (value.state === "ready"))) return null;
    const available = value.available === true ? true : value.available === false ? false : null;
    return {
        state: value.state,
        installed: value.installed === true,
        available: available,
        canAdd: value.canAdd === true && value.state === "engine-missing" && available === true && ids.length > 0,
        group: grouped ? value.group : null,
        ids: ids,
        keys: keyCaps(value.toggleKeys)
    };
}

// The list a tap was made on, as `add` and `restore` want it described.
function described(group, ids) {
    return validGroup(group) && validIds(ids) ? {group: group, ids: ids.slice()} : null;
}

function expected(seen) {
    const list = seen ? described(seen.group, seen.ids) : null;
    return list ? JSON.stringify(list) : null;
}

// argv for one request, or null when it cannot be asked.
function command(daemon, verb, list) {
    if (typeof daemon !== "string" || daemon === "" || daemon.indexOf("\0") >= 0) return null;
    if (verb === "status") return [daemon, "--helper", "hangul-input", "status"];
    if (verb === "start") return list === null || list === undefined ? [daemon, "--helper", "hangul-input", "start"] : null;
    if ((verb !== "add" && verb !== "restore") || typeof list !== "string" || list === "") return null;
    return [daemon, "--helper", "hangul-input", verb, list];
}

var start = {status: null, undo: null, failure: "", restored: false, look: false};

// The status a refusal carries, so the guide can show what is true now.
function carried(result) {
    return plainObject(result) && plainObject(result.value) ? status(result.value.status) : null;
}

// "되돌리기" stays only while the list is still the one it would undo.
function keptUndo(undo, seen) {
    return undo && seen.state === "ready" && seen.group === undo.group
        && seen.ids.length === undo.ids.length + 1 && seen.ids[seen.ids.length - 1] === engine
        && undo.ids.every((id, index) => seen.ids[index] === id) ? undo : null;
}

function known(seen, undo, failure, restored, look) {
    return {status: seen, undo: undo, failure: failure, restored: restored, look: look};
}

// What is known after one request answered with `result` ({ok, value} or
// {ok: false, error, value?}). `kind` is "status" (the guide looked by
// itself), "check" (the user asked to look), "add", "restore", "start"
// (switch fcitx5 on), or "after" (the look that follows a change whose
// refusal did not say what is true). `look` asks for that follow-up.
// `failure` is the code of the one line under the card; after a start that
// worked it is "hangul-started", which is news and not a failure.
function reduce(before, kind, result) {
    before = before || start;
    const ok = plainObject(result) && result.ok === true && plainObject(result.value);
    const code = plainObject(result) && typeof result.error === "string" ? result.error : "";
    if (kind === "status" || kind === "check" || kind === "after") {
        const seen = ok ? status(result.value) : null;
        if (!seen) {
            // Only a look the user asked for says that it failed.
            return known(before.status, before.undo, kind === "check" && before.status ? "check-failed" : before.failure,
                         kind === "check" ? false : before.restored, false);
        }
        // A refusal is still worth its line while the state it left is the same,
        // and so is the news of a start whose list could only be read now.
        const failure = kind === "after" && before.status && (before.status.state === seen.state
            || (before.failure === "hangul-started" && seen.state !== "framework-missing")) ? before.failure : "";
        return known(seen, keptUndo(before.undo, seen), failure, false, false);
    }
    if (kind !== "add" && kind !== "restore" && kind !== "start") return before;
    const seen = ok ? status(result.value.status) : null;
    if (kind === "start") {
        if (seen) {
            // It is up, or it already was. A list that cannot be read yet is looked at once more.
            const news = result.value.started === true && seen.state !== "framework-missing" ? "hangul-started" : "";
            return known(seen, null, news, false, seen.state === "unknown");
        }
        const refused = !ok && code.indexOf("hangul-") === 0 ? code : "hangul-unconfirmed";
        const left = carried(result);
        return known(left || before.status, null, refused, false, left === null);
    }
    if (seen) {
        if (kind === "restore") return known(seen, null, "", seen.state === "engine-missing", false);
        const undo = result.value.added === true && plainObject(result.value.undo)
            ? described(result.value.undo.group, result.value.undo.ids) : null;
        return known(seen, undo, "", false, false);
    }
    // A reply that is not the helper's own refusal says only that nothing is confirmed.
    const failure = !ok && code.indexOf("hangul-") === 0 ? code : "hangul-unconfirmed";
    const now = carried(result);
    // A list that changed since is the user's: there is nothing left to undo.
    const undo = kind === "restore" && failure !== "hangul-changed" && (!now || keptUndo(before.undo, now)) ? before.undo : null;
    return known(now || before.status, undo, failure, false, now === null);
}

// The sentence for a refusal. Texts are kept here, never taken from a reply.
function failureText(code) {
    switch (code) {
    case "": return "";
    case "check-failed": return "지금은 확인하지 못했어요. 잠시 뒤 다시 확인해 주세요.";
    case "hangul-changed": return "그 사이 입력기 목록이 바뀌어서 그대로 두었어요.";
    case "hangul-not-addable": return "이 입력기 목록에는 자동으로 추가할 수 없어요. Fcitx5 설정에서 직접 추가해 주세요.";
    case "hangul-write": return "입력기 목록을 바꾸지 못했어요. Fcitx5 설정에서 직접 바꿔 주세요.";
    case "hangul-unconfirmed": return "바뀌었는지 확인하지 못했어요.";
    case "hangul-started":
        return "Fcitx5를 켰어요. 이미 열려 있던 앱은 다시 열어야 한글을 입력할 수 있어요. 다음에 로그인할 때는 자동으로 켜지지 않을 수 있어요.";
    case "hangul-start": return "Fcitx5를 켜지 못했어요. 로그아웃했다가 다시 로그인해 보세요.";
    // The state shown with it already says these.
    case "hangul-engine-missing":
    case "hangul-other-framework":
    case "hangul-not-installed":
    case "hangul-framework": return "";
    default: return "지금은 바꾸지 못했어요. 잠시 뒤 다시 해 보세요.";
    }
}

function switchLine(keys) {
    return keys.length ? "한영 전환은 " + keys.join(" 또는 ") + " 키예요." : "";
}

// Many keyboards send Right Alt for their 한/영 key, and then fcitx5 never
// sees a Hangul key. The keyboard accessibility card has the switch for that
// (KeyboardAccessCard.qml, `right_alt_hangul`). It is pointed to when 한/영 is
// one of the switch keys, or when the keys are not known: fcitx5's own
// defaults include it.
var hangulKeyName = "한/영";
var hangulKeyHint = "한/영 키를 눌러도 바뀌지 않으면 설정의 키보드 접근성에서 ‘오른쪽 Alt를 한/영 키로 쓰기’를 켜 보세요.";
function hangulHint(keys) {
    return keys.length === 0 || keys.indexOf(hangulKeyName) >= 0 ? hangulKeyHint : "";
}

function sentence(first, second) { return second ? first + " " + second : first; }

function card(title, body, note, action) {
    const labels = {"add": "한글 입력 추가", "restore": "되돌리기", "check": "다시 확인", "start": "Fcitx5 켜기"};
    const names = {"add": "한글 입력 추가", "restore": "한글 입력 추가 되돌리기", "check": "한글 입력 다시 확인",
                   "start": "한글 입력기 Fcitx5 켜기"};
    return {title: title, body: body, note: note, action: action,
            actionLabel: action ? labels[action] : "", actionName: action ? names[action] : ""};
}

// What the guide shows: {title, body, note, action, actionLabel, actionName},
// or null when there is nothing worth saying.
function notice(state) {
    const seen = state ? state.status : null;
    if (!seen) return null;
    const note = failureText(state.failure || "");
    switch (seen.state) {
    case "ready":
        if (state.undo)
            return card("한글 입력을 추가했어요",
                        sentence(sentence("이제 한글을 입력할 수 있어요.", switchLine(seen.keys)), hangulHint(seen.keys)), note, "restore");
        return card("한글 입력이 준비되어 있어요",
                    sentence(sentence("한글을 입력할 수 있어요.", switchLine(seen.keys)), hangulHint(seen.keys)), note, "");
    case "engine-missing":
        if (seen.canAdd)
            return card("한글 입력이 아직 없어요", state.restored
                ? "원래 목록으로 되돌렸어요. 한글 입력은 언제든 다시 추가할 수 있어요."
                : "입력기 목록 맨 뒤에 한글을 추가할 수 있어요. 지금 있는 입력기는 그대로 둬요.", note, "add");
        if (seen.available === false)
            return card("한글 입력 엔진이 설치되어 있지 않아요",
                        "fcitx5-hangul 패키지를 설치하고 다시 로그인한 뒤 확인해 주세요.", note, "check");
        return card("한글 입력이 아직 없어요", "Fcitx5 설정에서 한글을 직접 추가해 주세요.", note, "check");
    case "framework-missing":
        if (seen.installed)
            return card("입력기가 실행되고 있지 않아요",
                        "Fcitx5가 꺼져 있어서 한글을 입력할 수 없어요. 여기서 바로 켤 수 있어요.", note, "start");
        return card("한글 입력기가 설치되어 있지 않아요",
                    "한글을 입력하려면 Fcitx5와 한글 엔진(fcitx5-hangul)이 필요해요. 설치하고 다시 로그인한 뒤 확인해 주세요.", note, "check");
    case "other-framework":
        return card("다른 입력기를 쓰고 있어요", "한글 입력은 쓰고 있는 입력기의 설정에서 확인해 주세요.", note, "");
    default:
        // Nothing is known. Only a look the user asked for is worth a line.
        return note ? card("한글 입력", note, "", "check") : null;
    }
}
