// SPDX-License-Identifier: MIT
.pragma library

// Importing an OpenVPN or WireGuard file from the control center's VPN card
// (VpnImportRow.qml). The daemon checks the file again (`--helper vpn-import`);
// these checks only let the row choose a type and explain a refusal. Nothing
// here reads the file: the daemon passes its path to nmcli.

const hiddenCharacters = /[\u0000-\u001f\u007f-\u009f\u00ad\u061c\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/;
const kinds = ["openvpn", "wireguard"];

function fileName(path) {
    if (typeof path !== "string") return "";
    const at = path.lastIndexOf("/");
    return at < 0 ? path : path.slice(at + 1);
}

// An absolute path the daemon accepts as text (it resolves and checks the file).
function validPath(path) {
    return typeof path === "string" && path.startsWith("/") && path.length <= 4096
        && !hiddenCharacters.test(path) && fileName(path) !== "";
}

// nmcli names a WireGuard interface after the file: `NAME.conf`, NAME 1 to 15
// printable ASCII bytes without `/` or `:`.
function wireguardName(name) {
    if (typeof name !== "string" || !name.endsWith(".conf")) return false;
    const stem = name.slice(0, -5);
    return stem.length >= 1 && stem.length <= 15 && stem !== "." && stem !== ".."
        && /^[\x21-\x7e]+$/.test(stem) && !/[/:]/.test(stem);
}

// "openvpn" for .ovpn; "" for .conf, which may be either; null otherwise.
function inferKind(path) {
    const name = fileName(path);
    const lower = name.toLowerCase();
    if (name.length > 5 && lower.endsWith(".ovpn")) return "openvpn";
    if (name.length > 5 && lower.endsWith(".conf")) return "";
    return null;
}

// Whether the daemon would accept this file name for this kind.
function kindAccepts(kind, path) {
    const name = fileName(path);
    if (kind === "wireguard") return wireguardName(name);
    return kind === "openvpn" && inferKind(path) !== null;
}

function kindLabel(kind) {
    return kind === "openvpn" ? "OpenVPN" : kind === "wireguard" ? "WireGuard" : "VPN";
}

function checkCommand(daemon) {
    return typeof daemon === "string" && daemon !== "" ? [daemon, "--helper", "vpn-import-check"] : null;
}
function pickCommand(daemon) {
    return typeof daemon === "string" && daemon !== "" ? [daemon, "--helper", "vpn-pick-file"] : null;
}
// Fixed verbs and one absolute path as its own argument; never a shell line.
function importCommand(daemon, kind, path) {
    if (typeof daemon !== "string" || daemon === "" || !kinds.includes(kind) || !validPath(path)) return null;
    return [daemon, "--helper", "vpn-import", kind, path];
}

function value(result) {
    return !!result && result.ok === true && !!result.value && typeof result.value === "object"
        && !Array.isArray(result.value) && result.value.schemaVersion === 1 ? result.value : null;
}

// true when nmcli is installed, false when not, null when unknown.
function decodeCheck(result) {
    const found = value(result);
    return found && typeof found.nmcli === "boolean" ? found.nmcli : null;
}

// {path}, {cancelled: true} or {error}.
function decodePick(result) {
    const found = value(result);
    if (found && found.cancelled === true) return {cancelled: true};
    if (found && validPath(found.path)) return {path: found.path};
    return {error: result && result.ok === false && typeof result.error === "string" ? result.error : "picker-failed"};
}

const uuidPattern = /^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$|^[0-9a-fA-F]{32}$/;

// {ok, uuid, kind, stopped, autoconnectOff} or {ok: false, error}.
function decodeImport(result) {
    const found = value(result);
    if (found && typeof found.uuid === "string" && uuidPattern.test(found.uuid) && kinds.includes(found.kind))
        return {ok: true, uuid: found.uuid.toLowerCase(), kind: found.kind, stopped: found.stoppedActivation === true,
                autoconnectOff: found.autoconnect === false};
    if (result && result.ok === false && typeof result.error === "string" && result.error !== "")
        return {ok: false, error: result.error};
    return {ok: false, error: "invalid-response"};
}

const messages = {
    "import-too-large": "파일이 너무 큽니다. VPN 프로필은 1MiB 이하의 파일만 가져올 수 있습니다.",
    "import-not-file": "일반 파일이 아닙니다. 폴더나 장치가 아닌 VPN 프로필 파일을 선택하세요.",
    "import-path": "선택한 파일을 읽을 수 없습니다. 파일 위치와 권한을 확인하세요.",
    "import-file-name": "WireGuard 파일 이름은 영문·숫자 15자 이하의 인터페이스 이름에 .conf를 붙여야 합니다(예: wg0.conf). 파일 이름을 바꾼 뒤 다시 가져오세요.",
    "import-kind": "OpenVPN(.ovpn, .conf) 또는 WireGuard(.conf) 파일만 가져올 수 있습니다.",
    "plugin-missing": "OpenVPN용 NetworkManager 플러그인이 설치되어 있지 않습니다. 배포판에서 NetworkManager OpenVPN 플러그인을 설치한 뒤 다시 가져오세요.",
    "nmcli-missing": "nmcli를 찾지 못해 가져올 수 없습니다. NetworkManager 명령줄 도구를 설치하세요.",
    "import-invalid": "파일 내용을 VPN 프로필로 읽지 못했습니다. 고른 종류가 맞는지 확인하세요.",
    "import-failed": "NetworkManager가 VPN 프로필을 가져오지 못했습니다.",
    "import-unconfirmed": "가져오기 결과를 확인하지 못했습니다. 잠시 뒤 VPN 목록을 확인하세요.",
    unavailable: "NetworkManager에 연결하지 못했습니다. 서비스 상태를 확인한 뒤 다시 시도하세요.",
    "picker-unavailable": "파일 선택 창을 열 수 없습니다. XDG 데스크톱 포털이나 Zenity를 설치하세요.",
    "picker-failed": "파일 선택 창에서 결과를 받지 못했습니다. 다시 시도하세요.",
    timeout: "응답이 너무 늦어 중단했습니다. 잠시 뒤 VPN 목록을 확인하세요.",
    "unsupported-file": "OpenVPN은 .ovpn 또는 .conf, WireGuard는 .conf 파일을 선택하세요."
};

function errorMessage(code) {
    return Object.prototype.hasOwnProperty.call(messages, code) ? messages[code] : "VPN 프로필을 가져오지 못했습니다.";
}

// What happened, then what comes next: secrets are asked at the first connect.
function successMessage(name, decoded) {
    const what = typeof name === "string" && name !== "" ? "‘" + name + "’ 프로필을 가져왔습니다." : "VPN 프로필을 가져왔습니다.";
    const parts = [what];
    if (decoded && decoded.stopped) parts.push("NetworkManager가 바로 연결을 시작해서 중지했습니다.");
    parts.push("처음 연결할 때 사용자 이름이나 암호를 물어볼 수 있습니다.");
    return parts.join(" ");
}

function profileFor(rows, uuid) {
    if (!Array.isArray(rows) || typeof uuid !== "string" || uuid === "") return null;
    const wanted = uuid.toLowerCase().replace(/-/g, "");
    return rows.find(row => !!row && typeof row.uuid === "string" && row.uuid.toLowerCase().replace(/-/g, "") === wanted) || null;
}
