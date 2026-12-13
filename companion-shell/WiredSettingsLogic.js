// SPDX-License-Identifier: MIT
.pragma library
.import "NetworkObservation.js" as Observation

// Wired IPv4/DNS form rules. They match wired_settings.rs, which checks the
// request again before NetworkManager sees it; the codes are the same.
var MAX_DNS = 3;

function octets(text) {
    if (typeof text !== "string" || !/^(?:0|[1-9]\d{0,2})(?:\.(?:0|[1-9]\d{0,2})){3}$/.test(text)) return null;
    const parts = text.split(".").map(Number);
    return parts.every(part => part <= 255) ? parts : null;
}
function number(parts) { return ((parts[0] << 24) >>> 0) + (parts[1] << 16) + (parts[2] << 8) + parts[3]; }
function ipv4(text) { return octets(text) !== null; }

// An address a host can use on its own interface.
function hostAddress(text) {
    const p = octets(text);
    if (p === null) return false;
    const n = number(p);
    return n !== 0 && p[0] !== 127 && !(p[0] >= 224) && !(p[0] === 169 && p[1] === 254);
}
// A resolver may be local (127.0.0.53) but never "any", a group or broadcast.
function dnsAddress(text) {
    const p = octets(text);
    return p !== null && number(p) !== 0 && p[0] < 224;
}
function mask(prefix) { return prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0; }
function sameSubnet(left, right, prefix) {
    const m = mask(prefix);
    return ((number(octets(left)) & m) >>> 0) === ((number(octets(right)) & m) >>> 0);
}

// "24", "/24" or a netmask such as "255.255.255.0".
function parsePrefix(text) {
    const value = typeof text === "string" ? text.trim() : "";
    const bare = value.startsWith("/") ? value.slice(1) : value;
    if (/^(?:[1-9]|[12]\d|3[0-2])$/.test(bare)) return Number(bare);
    const p = octets(value);
    if (p === null) return null;
    const n = number(p);
    for (let prefix = 1; prefix <= 32; ++prefix) if (mask(prefix) === n) return prefix;
    return null;
}

function checkManual(address, prefix, gateway) {
    if (!Number.isInteger(prefix) || prefix < 1 || prefix > 32) return "invalid-prefix";
    if (!hostAddress(address)) return "invalid-address";
    if (prefix <= 30) {
        const host = (number(octets(address)) & ~mask(prefix)) >>> 0;
        if (host === 0 || host === ((~mask(prefix)) >>> 0)) return "invalid-address";
    }
    if (gateway !== "") {
        if (!hostAddress(gateway) || gateway === address) return "invalid-gateway";
        if (prefix <= 30 && !sameSubnet(address, gateway, prefix)) return "gateway-outside-subnet";
    }
    return "";
}

// Commas, spaces or new lines separate DNS servers.
function splitDns(text) {
    return (typeof text === "string" ? text : "").split(/[\s,]+/).filter(part => part !== "");
}
function checkDns(list, required) {
    if (list.length > MAX_DNS) return "too-many-dns";
    if (required && list.length === 0) return "dns-required";
    if (list.some(server => !dnsAddress(server))) return "invalid-dns";
    if (list.some((server, i) => list.indexOf(server) !== i)) return "duplicate-dns";
    return "";
}

// The request the daemon takes, or the first problem with the form.
function buildRequest(snapshot, form) {
    if (!snapshot || snapshot.editable !== true || !snapshot.device || !snapshot.profile)
        return {request: null, error: "not-connected"};
    const mode = form.mode;
    const dns = splitDns(form.dns);
    const base = {interface: snapshot.device.interface, uuid: snapshot.profile.uuid, mode: mode,
                  address: "", prefix: null, gateway: "", dns: []};
    if (mode === "auto") return {request: base, error: ""};
    if (mode === "auto-dns") {
        const problem = checkDns(dns, true);
        return problem ? {request: null, error: problem} : {request: Object.assign(base, {dns: dns}), error: ""};
    }
    if (mode !== "manual") return {request: null, error: "invalid-request"};
    const address = (form.address || "").trim(), gateway = (form.gateway || "").trim();
    if (!ipv4(address)) return {request: null, error: "invalid-address"};
    const prefix = parsePrefix(form.prefix);
    if (prefix === null) return {request: null, error: "invalid-prefix"};
    if (gateway !== "" && !ipv4(gateway)) return {request: null, error: "invalid-gateway"};
    const problem = checkManual(address, prefix, gateway) || checkDns(dns, false);
    if (problem) return {request: null, error: problem};
    return {request: Object.assign(base, {address: address, prefix: prefix, gateway: gateway, dns: dns}), error: ""};
}

// The form a profile starts from: what it is configured with now.
function formFrom(snapshot) {
    const ipv4 = snapshot && snapshot.ipv4;
    if (!ipv4) return {mode: "auto", address: "", prefix: "24", gateway: "", dns: ""};
    const first = ipv4.addresses.length ? ipv4.addresses[0] : null;
    const mode = ipv4.method === "manual" ? "manual" : ipv4.ignoreAutoDns && ipv4.dns.length ? "auto-dns" : "auto";
    return {mode: mode, address: first ? first.address : "", prefix: first ? String(first.prefix) : "24",
            gateway: ipv4.gateway || "", dns: ipv4.dns.join(", ")};
}

function plainText(value, limit) {
    return typeof value === "string" && value.length <= limit
        && !/[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]/.test(value);
}
function addressList(value, family) {
    if (!Array.isArray(value) || value.length > 32) return null;
    for (const row of value) {
        if (!row || !Observation.validIp(row.address, family, false) || !Number.isInteger(row.prefix)
                || row.prefix < 0 || row.prefix > (family === 4 ? 32 : 128)) return null;
    }
    return value.map(row => ({address: row.address, prefix: row.prefix}));
}
function serverList(value, family) {
    if (!Array.isArray(value) || value.length > 32 || !value.every(server => Observation.validIp(server, family, false))) return null;
    return value.slice();
}
function gatewayValue(value, family) {
    if (value === null || value === undefined) return null;
    return Observation.validIp(value, family, false) ? value : undefined;
}
function current(value, family) {
    if (!value || typeof value !== "object") return null;
    const addresses = addressList(value.addresses, family);
    const dns = serverList(value.dns, family);
    const gateway = gatewayValue(value.gateway, family);
    if (addresses === null || dns === null || gateway === undefined) return null;
    return {addresses: addresses, gateway: gateway, dns: dns};
}
var METHODS = ["auto", "manual", "disabled", "link-local", "shared", "ignore", "other"];
var STATES = ["unmanaged", "unavailable", "disconnected", "connecting", "activated", "deactivating", "failed", "unknown"];
var REASONS = ["", "no-network-manager", "no-wired-device", "not-connected", "unsupported-profile"];

// Only a reply of the expected shape reaches the screen.
function validatedSnapshot(value) {
    if (!value || typeof value !== "object" || Array.isArray(value) || typeof value.networkManager !== "boolean"
            || typeof value.editable !== "boolean" || !REASONS.includes(value.reason)) return null;
    const result = {networkManager: value.networkManager, editable: value.editable, reason: value.reason,
                    device: null, profile: null, ipv4: null, ipv6: null};
    if (value.device !== null) {
        const d = value.device;
        if (!d || !plainText(d.interface, 15) || !d.interface || !STATES.includes(d.state)
                || ![true, false, null].includes(d.carrier)) return null;
        result.device = {interface: d.interface, state: d.state, carrier: d.carrier};
    }
    if (value.profile !== null) {
        const p = value.profile;
        if (!p || !plainText(p.name, 256) || typeof p.uuid !== "string"
                || !/^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})?$/i.test(p.uuid)) return null;
        result.profile = {uuid: p.uuid, name: p.name};
        const v4 = value.ipv4, v6 = value.ipv6;
        if (!v4 || !METHODS.includes(v4.method) || typeof v4.ignoreAutoDns !== "boolean") return null;
        const addresses = addressList(v4.addresses, 4), dns = serverList(v4.dns, 4), gateway = gatewayValue(v4.gateway, 4);
        const now4 = current(v4.current, 4);
        if (addresses === null || dns === null || gateway === undefined || now4 === null) return null;
        result.ipv4 = {method: v4.method, addresses: addresses, gateway: gateway, dns: dns,
                       ignoreAutoDns: v4.ignoreAutoDns, current: now4};
        if (!v6 || !METHODS.includes(v6.method)) return null;
        const now6 = current(v6.current, 6);
        if (now6 === null) return null;
        result.ipv6 = {method: v6.method, current: now6};
    }
    if (result.editable && (result.device === null || result.profile === null || !result.profile.uuid)) return null;
    return result;
}

function stateLabel(device) {
    if (!device) return "";
    if (device.carrier === false) return qsTranslate("WiredSettingsCard", "케이블 연결 안 됨");
    switch (device.state) {
    case "activated": return qsTranslate("WiredSettingsCard", "연결됨");
    case "connecting": return qsTranslate("WiredSettingsCard", "연결하는 중");
    case "disconnected": return qsTranslate("WiredSettingsCard", "연결 안 됨");
    case "unavailable": return qsTranslate("WiredSettingsCard", "사용할 수 없음");
    case "unmanaged": return qsTranslate("WiredSettingsCard", "NetworkManager가 관리하지 않음");
    case "deactivating": return qsTranslate("WiredSettingsCard", "연결을 끊는 중");
    case "failed": return qsTranslate("WiredSettingsCard", "연결 실패");
    default: return qsTranslate("WiredSettingsCard", "상태 알 수 없음");
    }
}
function methodLabel(method, ignoreAutoDns) {
    switch (method) {
    case "auto": return ignoreAutoDns ? qsTranslate("WiredSettingsCard", "자동 주소 + 직접 DNS") : qsTranslate("WiredSettingsCard", "자동 (DHCP)");
    case "manual": return qsTranslate("WiredSettingsCard", "수동");
    case "disabled": return qsTranslate("WiredSettingsCard", "사용 안 함");
    case "link-local": return qsTranslate("WiredSettingsCard", "링크 로컬만");
    case "shared": return qsTranslate("WiredSettingsCard", "다른 기기와 공유");
    case "ignore": return qsTranslate("WiredSettingsCard", "설정 안 함");
    default: return qsTranslate("WiredSettingsCard", "기타");
    }
}
function modeNote(mode) {
    switch (mode) {
    case "auto": return qsTranslate("WiredSettingsCard", "주소와 DNS를 공유기(DHCP)에서 받습니다.");
    case "auto-dns": return qsTranslate("WiredSettingsCard", "주소는 공유기(DHCP)에서 받고 DNS만 직접 지정합니다.");
    default: return qsTranslate("WiredSettingsCard", "주소, 서브넷, 게이트웨이, DNS를 직접 입력합니다. 서브넷은 24나 255.255.255.0처럼 씁니다.");
    }
}
function reasonText(reason) {
    switch (reason) {
    case "no-network-manager": return qsTranslate("WiredSettingsCard", "NetworkManager가 실행 중이 아니어서 유선 설정을 볼 수 없습니다.");
    case "no-wired-device": return qsTranslate("WiredSettingsCard", "유선 네트워크 장치가 없습니다.");
    case "not-connected": return qsTranslate("WiredSettingsCard", "유선 연결이 활성화되어 있어야 바꿀 수 있습니다. 케이블을 확인하세요.");
    case "unsupported-profile": return qsTranslate("WiredSettingsCard", "이 유선 연결(802.1X 인증 등)은 여기서 바꿀 수 없습니다.");
    default: return "";
    }
}
function errorText(code) {
    switch (code) {
    case "invalid-address": return qsTranslate("WiredSettingsCard", "IP 주소를 확인하세요. 예: 192.168.0.20");
    case "invalid-prefix": return qsTranslate("WiredSettingsCard", "서브넷을 1~32 사이 숫자나 255.255.255.0 형식으로 입력하세요.");
    case "invalid-gateway": return qsTranslate("WiredSettingsCard", "게이트웨이 주소를 확인하세요.");
    case "gateway-outside-subnet": return qsTranslate("WiredSettingsCard", "게이트웨이는 같은 서브넷 안의 주소여야 합니다.");
    case "invalid-dns": return qsTranslate("WiredSettingsCard", "DNS 서버 주소를 확인하세요.");
    case "too-many-dns": return qsTranslate("WiredSettingsCard", "DNS 서버는 3개까지 입력할 수 있습니다.");
    case "duplicate-dns": return qsTranslate("WiredSettingsCard", "같은 DNS 서버를 두 번 입력했습니다.");
    case "dns-required": return qsTranslate("WiredSettingsCard", "직접 지정할 DNS 서버를 하나 이상 입력하세요.");
    case "denied": return qsTranslate("WiredSettingsCard", "권한이 없어 바꾸지 않았습니다. 설정은 그대로입니다.");
    case "cancelled": return qsTranslate("WiredSettingsCard", "인증을 취소해 바꾸지 않았습니다.");
    case "auth-timeout": return qsTranslate("WiredSettingsCard", "인증 응답이 없어 중단했습니다.");
    case "activation-failed": return qsTranslate("WiredSettingsCard", "새 설정으로 연결하지 못해 이전 설정으로 되돌렸습니다.");
    case "activation-denied": return qsTranslate("WiredSettingsCard", "다시 연결할 권한이 없어 이전 설정으로 되돌렸습니다.");
    case "no-address": return qsTranslate("WiredSettingsCard", "새 설정으로 IP 주소를 받지 못해 이전 설정으로 되돌렸습니다.");
    case "profile-changed": return qsTranslate("WiredSettingsCard", "유선 연결이 바뀌었습니다. 새로 확인한 뒤 다시 시도하세요.");
    case "not-connected": case "no-wired-device": case "no-network-manager": case "unsupported-profile": return reasonText(code);
    case "timeout": return qsTranslate("WiredSettingsCard", "확인이 없어 이전 설정으로 되돌렸습니다.");
    case "closed": return qsTranslate("WiredSettingsCard", "확인 화면이 닫혀 이전 설정으로 되돌렸습니다.");
    default: return qsTranslate("WiredSettingsCard", "유선 설정을 바꾸지 못했습니다. 새로 확인한 뒤 다시 시도하세요.");
    }
}
// The sentence for the helper's last line.
function resultText(line) {
    if (!line || typeof line !== "object") return errorText("");
    switch (line.result) {
    case "kept": return qsTranslate("WiredSettingsCard", "새 설정을 저장했습니다.");
    case "kept-unsaved": return qsTranslate("WiredSettingsCard", "새 설정은 적용됐지만 저장하지 못했습니다. 다시 시작하면 이전 설정으로 돌아갑니다.");
    case "revert-failed": return qsTranslate("WiredSettingsCard", "이전 설정으로 되돌리지 못했습니다. 저장된 설정은 그대로이므로 다시 시작하면 이전 설정이 적용됩니다.");
    case "reverted":
        if (line.ok === true && !line.error) return qsTranslate("WiredSettingsCard", "이전 설정으로 되돌렸습니다.");
        return errorText(line.error);
    case "unchanged":
        if (line.ok === true) return qsTranslate("WiredSettingsCard", "이미 같은 설정입니다.");
        return errorText(line.error);
    default: return errorText(line.error);
    }
}
