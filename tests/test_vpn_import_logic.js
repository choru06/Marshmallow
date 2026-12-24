// SPDX-License-Identifier: MIT
const assert = require("node:assert/strict");
const {test} = require("node:test");
const load = require("./qml_js_loader");

const logic = load("VpnImportLogic.js");
const plain = value => JSON.parse(JSON.stringify(value));
const UUID = "0B3E1C2A-1D2F-4E5A-8B6C-7D8E9F0A1B2C";

test("the type follows the extension only where it is unambiguous", () => {
    assert.equal(logic.inferKind("/home/u/내려받기/office.ovpn"), "openvpn");
    assert.equal(logic.inferKind("/home/u/Office.OVPN"), "openvpn");
    assert.equal(logic.inferKind("/home/u/wg0.conf"), "", ".conf can be OpenVPN or WireGuard");
    assert.equal(logic.inferKind("/home/u/client.CONF"), "");
    for (const path of ["/home/u/office.txt", "/home/u/.ovpn", "/home/u/.conf", "/home/u/ovpn", "", null])
        assert.equal(logic.inferKind(path), null, String(path));
    assert.equal(logic.fileName("/a/b/wg0.conf"), "wg0.conf");
    assert.equal(logic.kindLabel("openvpn"), "OpenVPN");
    assert.equal(logic.kindLabel("wireguard"), "WireGuard");
});

test("a WireGuard file is named after a valid interface, as nmcli needs", () => {
    for (const name of ["wg0.conf", "wg-home.conf", "a.conf", "123456789012345.conf"])
        assert.ok(logic.wireguardName(name), name);
    for (const name of ["wg0.ovpn", ".conf", "1234567890123456.conf", "w g.conf", "wg:0.conf", "집.conf", "wg0.CONF", "..conf"])
        assert.ok(!logic.wireguardName(name), name);
    assert.ok(logic.kindAccepts("wireguard", "/x/wg0.conf"));
    assert.ok(!logic.kindAccepts("wireguard", "/x/my-very-long-tunnel.conf"));
    assert.ok(logic.kindAccepts("openvpn", "/x/my-very-long-tunnel.conf"));
    assert.ok(logic.kindAccepts("openvpn", "/x/회사.ovpn"));
    assert.ok(!logic.kindAccepts("openvpn", "/x/회사.txt"));
    assert.ok(!logic.kindAccepts("vpnc", "/x/a.conf"));
});

test("commands are fixed verbs with one absolute path argument", () => {
    assert.deepEqual(plain(logic.checkCommand("/d")), ["/d", "--helper", "vpn-import-check"]);
    assert.deepEqual(plain(logic.pickCommand("/d")), ["/d", "--helper", "vpn-pick-file"]);
    assert.deepEqual(plain(logic.importCommand("/d", "openvpn", "/home/u/my office.ovpn")),
                     ["/d", "--helper", "vpn-import", "openvpn", "/home/u/my office.ovpn"]);
    assert.deepEqual(plain(logic.importCommand("/d", "wireguard", "/home/u/wg0.conf")),
                     ["/d", "--helper", "vpn-import", "wireguard", "/home/u/wg0.conf"]);
    assert.equal(logic.checkCommand(""), null);
    assert.equal(logic.pickCommand(""), null);
    for (const [kind, path] of [["vpnc", "/a.conf"], ["openvpn", "relative.ovpn"], ["openvpn", "/a\nb.ovpn"],
                                ["openvpn", "/a\u202eb.ovpn"], ["openvpn", "/dir/"], ["openvpn", "/" + "a".repeat(4096)]])
        assert.equal(logic.importCommand("/d", kind, path), null, JSON.stringify([kind, path]));
    assert.equal(logic.importCommand("", "openvpn", "/a.ovpn"), null);
});

test("replies are decoded strictly", () => {
    assert.equal(logic.decodeCheck({ok: true, value: {schemaVersion: 1, nmcli: true}}), true);
    assert.equal(logic.decodeCheck({ok: true, value: {schemaVersion: 1, nmcli: false}}), false);
    assert.equal(logic.decodeCheck({ok: true, value: {schemaVersion: 2, nmcli: true}}), null);
    assert.equal(logic.decodeCheck({ok: false, error: "process-exit"}), null);
    assert.equal(logic.decodeCheck(null), null);

    assert.deepEqual(plain(logic.decodePick({ok: true, value: {schemaVersion: 1, path: "/h/a.ovpn", cancelled: false}})), {path: "/h/a.ovpn"});
    assert.deepEqual(plain(logic.decodePick({ok: true, value: {schemaVersion: 1, path: null, cancelled: true}})), {cancelled: true});
    assert.deepEqual(plain(logic.decodePick({ok: false, error: "picker-unavailable"})), {error: "picker-unavailable"});
    assert.deepEqual(plain(logic.decodePick({ok: true, value: {schemaVersion: 1, path: "rel.ovpn"}})), {error: "picker-failed"});
    assert.deepEqual(plain(logic.decodePick({ok: false, error: "timeout"})), {error: "timeout"});

    assert.deepEqual(plain(logic.decodeImport({ok: true, value: {schemaVersion: 1, uuid: UUID, kind: "wireguard",
        autoconnect: false, stoppedActivation: true}})),
        {ok: true, uuid: UUID.toLowerCase(), kind: "wireguard", stopped: true, autoconnectOff: true});
    assert.deepEqual(plain(logic.decodeImport({ok: true, value: {schemaVersion: 1, uuid: UUID, kind: "openvpn",
        autoconnect: null, stoppedActivation: null}})),
        {ok: true, uuid: UUID.toLowerCase(), kind: "openvpn", stopped: false, autoconnectOff: false});
    assert.deepEqual(plain(logic.decodeImport({ok: false, error: "import-too-large", message: "…"})), {ok: false, error: "import-too-large"});
    assert.deepEqual(plain(logic.decodeImport({ok: true, value: {schemaVersion: 1, uuid: "--help", kind: "openvpn"}})),
                     {ok: false, error: "invalid-response"});
    assert.deepEqual(plain(logic.decodeImport({ok: true, value: {schemaVersion: 1, uuid: UUID, kind: "vpnc"}})),
                     {ok: false, error: "invalid-response"});
});

test("every daemon refusal has its own Korean message", () => {
    const codes = ["import-too-large", "import-not-file", "import-path", "import-file-name", "import-kind", "plugin-missing",
                   "nmcli-missing", "import-invalid", "import-failed", "import-unconfirmed", "unavailable",
                   "picker-unavailable", "picker-failed", "timeout", "unsupported-file"];
    const fallback = logic.errorMessage("something-else");
    assert.match(fallback, /가져오지 못했습니다/);
    const seen = new Set();
    for (const code of codes) {
        const text = logic.errorMessage(code);
        assert.notEqual(text, fallback, code);
        assert.match(text, /[가-힣]/, code);
        assert.ok(!seen.has(text), "distinct message for " + code);
        seen.add(text);
    }
    assert.match(logic.errorMessage("import-too-large"), /1MiB/);
    assert.match(logic.errorMessage("import-not-file"), /일반 파일/);
    assert.match(logic.errorMessage("import-file-name"), /15자/);
    assert.match(logic.errorMessage("plugin-missing"), /플러그인/);
    assert.match(logic.errorMessage("nmcli-missing"), /nmcli/);
    assert.equal(logic.errorMessage("__proto__"), fallback);
});

test("success says what happened, a stopped activation, and that secrets come at the first connect", () => {
    const plainImport = {ok: true, uuid: UUID, kind: "openvpn", stopped: false, autoconnectOff: true};
    const text = logic.successMessage("사무실", plainImport);
    assert.match(text, /^‘사무실’ 프로필을 가져왔습니다\./);
    assert.match(text, /처음 연결할 때 사용자 이름이나 암호를 물어볼 수 있습니다\./);
    assert.ok(!text.includes("중지"));
    const stopped = logic.successMessage("wg0.conf", Object.assign({}, plainImport, {stopped: true}));
    assert.match(stopped, /NetworkManager가 바로 연결을 시작해서 중지했습니다\./);
    assert.match(logic.successMessage("", plainImport), /^VPN 프로필을 가져왔습니다\./);
});

test("the new profile is found by its UUID in either form", () => {
    const rows = [{uuid: "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", name: "다른 VPN"}, {uuid: UUID.toLowerCase(), name: "사무실"}];
    assert.equal(logic.profileFor(rows, UUID).name, "사무실");
    assert.equal(logic.profileFor(rows, UUID.replace(/-/g, "")).name, "사무실");
    assert.equal(logic.profileFor(rows, "ffffffff-ffff-4fff-8fff-ffffffffffff"), null);
    assert.equal(logic.profileFor(null, UUID), null);
    assert.equal(logic.profileFor(rows, ""), null);
});
