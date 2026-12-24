// SPDX-License-Identifier: MIT
.pragma library

// Settings → 계정 (marshmallow-daemon --helper accounts / account-tools).
// The daemon reads AccountsService and logind; this file only checks its
// reply and words it. Nothing here changes a password or an account: those
// stay with the host tools, which ask for authentication themselves.

var hiddenText = /[\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/;

function count(value, limit) {
    return Number.isSafeInteger(value) && value >= 0 && value <= limit;
}
function plainText(value, most) {
    return typeof value === "string" && value.length <= most && !hiddenText.test(value);
}
// Lengths count UTF-16 units: the daemon caps characters (256 and 128).
function loginName(value) {
    return typeof value === "string" && value.length >= 1 && value.length <= 512
        && value.indexOf("/") < 0 && !/\s/.test(value) && !hiddenText.test(value);
}

// One row of `accounts`, or null for anything the daemon would not send.
function userRow(row, sessionsKnown) {
    if (!row || typeof row !== "object" || Array.isArray(row)) return null;
    if (!count(row.uid, 4294967295) || !loginName(row.name) || !plainText(row.realName, 256)) return null;
    for (const key of ["admin", "locked", "current", "lastAdmin"])
        if (typeof row[key] !== "boolean") return null;
    if (row.lastAdmin && !row.admin) return null;
    // Unknown (null) is not zero: logind may not have answered.
    if (sessionsKnown ? !count(row.sessions, 256) : row.sessions !== null) return null;
    return {uid: row.uid, name: row.name, realName: row.realName.trim(), admin: row.admin,
            locked: row.locked, current: row.current, lastAdmin: row.lastAdmin, sessions: row.sessions};
}

// The `accounts` value reduced to what the card shows: the current user and,
// for everyone else, only how many have a session running. No other name
// leaves this function.
function observed(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (typeof value.sessionsKnown !== "boolean" || !Array.isArray(value.users) || value.users.length > 256
            || !count(value.adminCount, 256)) return null;
    const rows = [];
    for (let i = 0; i < value.users.length; ++i) {
        const row = userRow(value.users[i], value.sessionsKnown);
        if (!row) return null;
        rows.push(row);
    }
    const current = rows.filter(row => row.current);
    if (current.length > 1 || rows.filter(row => row.admin).length !== value.adminCount) return null;
    const me = current.length === 1 ? current[0] : null;
    if (value.currentUser !== (me ? me.name : null)) return null;
    const others = rows.filter(row => !row.current);
    return {
        current: me,
        sessionsKnown: value.sessionsKnown,
        // People, not sessions: one user with two logins counts once.
        othersSignedIn: value.sessionsKnown ? others.filter(row => row.sessions > 0).length : null,
        otherAccounts: others.length
    };
}

function displayName(user) {
    if (!user) return "";
    return user.realName && user.realName !== user.name ? user.realName + " (" + user.name + ")" : user.name;
}

function typeText(user) {
    if (!user) return "";
    return user.admin ? "관리자" : "표준 사용자";
}

function lastAdminText(user) {
    return user && user.lastAdmin
        ? "이 계정은 마지막 관리자입니다. 관리자 권한을 해제하거나 계정을 잠그면 이 기기를 관리할 사람이 없습니다."
        : "";
}

function othersText(snapshot) {
    if (!snapshot) return "";
    if (!snapshot.sessionsKnown) return "다른 사용자의 로그인 상태를 확인하지 못했습니다. 사용자 관리 전에 다른 사용자가 로그인해 있지 않은지 확인하세요.";
    if (snapshot.othersSignedIn === 0) return "로그인해 있는 다른 사용자가 없습니다.";
    return "다른 사용자 " + snapshot.othersSignedIn + "명이 로그인해 있습니다. 그 사용자의 계정을 바꾸기 전에 로그아웃하도록 알려 주세요.";
}

function failureText(error, message) {
    if (error === "accounts-unavailable")
        return "계정 서비스(AccountsService)가 없어 계정 정보를 표시할 수 없습니다.";
    if (error === "accounts-unconfirmed" && plainText(message, 200) && message !== "") return message;
    if (error === "timeout") return "계정 정보 확인이 제때 끝나지 않았습니다. 다시 확인하세요.";
    return "계정 정보를 확인하지 못했습니다. 다시 확인하세요.";
}

// ---- host tools -------------------------------------------------------------

var tasks = ["password", "users"];

// The `account-tools` value, or null.
function tools(value) {
    if (!value || typeof value !== "object" || !Array.isArray(value.tools) || value.tools.length > 16) return null;
    const rows = [];
    for (const tool of value.tools) {
        if (!tool || typeof tool !== "object" || !/^[a-z0-9-]{1,32}$/.test(String(tool.id))
                || typeof tool.terminal !== "boolean" || typeof tool.available !== "boolean"
                || !Array.isArray(tool.command) || tool.command.length < 1 || tool.command.length > 8
                || !tool.command.every(arg => typeof arg === "string" && /^[A-Za-z0-9_.-]{1,64}$/.test(arg))
                || !Array.isArray(tool.tasks) || !tool.tasks.every(task => tasks.indexOf(task) >= 0)) return null;
        rows.push({id: tool.id, command: tool.command.slice(), tasks: tool.tasks.slice(),
                   terminal: tool.terminal, available: tool.available});
    }
    return rows;
}

function baseName(path) {
    const text = String(path || "");
    return text.slice(text.lastIndexOf("/") + 1);
}

// A desktop entry runs exactly this command: same program, same arguments,
// not in a terminal. The shell opens host tools only through such an entry.
function entryRuns(entry, command) {
    if (!entry || entry.runInTerminal === true || !entry.command || typeof entry.command.length !== "number") return false;
    const argv = Array.from(entry.command);
    if (argv.length !== command.length || baseName(argv[0]) !== command[0]) return false;
    if (argv[0].indexOf("/") >= 0 && !argv[0].startsWith("/")) return false;
    for (let i = 1; i < argv.length; ++i)
        if (argv[i] !== command[i]) return false;
    return true;
}

// The first listed, installed, windowed tool for `task` that a desktop entry
// launches, as {tool, entry}; null when there is none.
function toolFor(task, rows, entries) {
    if (!rows || !entries || typeof entries.length !== "number") return null;
    for (const tool of rows) {
        if (!tool.available || tool.terminal || tool.tasks.indexOf(task) < 0) continue;
        for (let i = 0; i < entries.length && i < 10000; ++i)
            if (entryRuns(entries[i], tool.command)) return {tool: tool, entry: entries[i]};
    }
    return null;
}

function terminalOnly(task, rows) {
    return !!rows && rows.some(tool => tool.available && tool.terminal && tool.tasks.indexOf(task) >= 0);
}

// Why a button is absent; empty when it can be shown.
function missingText(task, rows, entries) {
    if (rows === null) return "도구 목록을 확인하지 못했습니다. 다시 확인하세요.";
    if (toolFor(task, rows, entries)) return "";
    if (task === "password")
        return terminalOnly(task, rows)
            ? "암호 변경 창을 여는 도구가 없습니다. 터미널에서 passwd 명령으로 변경할 수 있습니다."
            : "암호 변경 도구를 찾지 못했습니다. 배포판 설정에서 변경하세요.";
    return "사용자 관리 도구를 찾지 못했습니다. 배포판 설정에서 관리하세요.";
}

function openedText(task) {
    return task === "password"
        ? "암호 변경 도구를 열었습니다. 암호는 그 도구에서 변경하세요."
        : "사용자 관리 도구를 열었습니다. 사용자 추가·삭제는 그 도구에서 관리자 인증 후 진행합니다.";
}
