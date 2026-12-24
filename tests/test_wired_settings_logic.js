// SPDX-License-Identifier: MIT
const test = require("node:test");
const assert = require("node:assert/strict");
const W = require("./qml_js_loader")("WiredSettingsLogic.js");
W.qsTranslate = (context, text) => text;
const plain = value => JSON.parse(JSON.stringify(value));

const UUID = "0f6c1b52-3a5e-4d0e-9c1e-7a1b2c3d4e5f";
function snapshot(overrides) {
    return Object.assign({
        networkManager: true, editable: true, reason: "",
        device: {interface: "enp3s0", state: "activated", carrier: true},
        profile: {uuid: UUID, name: "유선 연결 1"},
        ipv4: {method: "auto", addresses: [], gateway: null, dns: [], ignoreAutoDns: false,
               current: {addresses: [{address: "192.0.2.10", prefix: 24}], gateway: "192.0.2.1", dns: ["192.0.2.1"]}},
        ipv6: {method: "auto", current: {addresses: [{address: "2001:db8::10", prefix: 64}], gateway: "fe80::1", dns: []}},
    }, overrides);
}

test("addresses follow the daemon's rules", () => {
    for (const good of ["192.168.0.20", "10.0.0.1", "0.0.0.1", "223.255.255.254"]) assert.equal(W.ipv4(good), true, good);
    for (const bad of ["", "1.2.3", "1.2.3.4.5", "01.2.3.4", "256.1.1.1", " 1.2.3.4", "1.2.3.4\n", "１.2.3.4", "1..2.3"])
        assert.equal(W.ipv4(bad), false, JSON.stringify(bad));
    for (const host of ["0.0.0.0", "127.0.0.1", "169.254.1.1", "224.0.0.1", "255.255.255.255", "240.0.0.1"])
        assert.equal(W.hostAddress(host), false, host);
    assert.equal(W.dnsAddress("127.0.0.53"), true);
    assert.equal(W.dnsAddress("0.0.0.0"), false);
    assert.equal(W.dnsAddress("224.0.0.251"), false);
});

test("prefixes accept a number, a slash or a netmask", () => {
    assert.equal(W.parsePrefix("24"), 24);
    assert.equal(W.parsePrefix(" /16 "), 16);
    assert.equal(W.parsePrefix("255.255.255.0"), 24);
    assert.equal(W.parsePrefix("255.255.255.255"), 32);
    for (const bad of ["", "0", "33", "024", "255.0.255.0", "abc", "/"]) assert.equal(W.parsePrefix(bad), null, bad);
});

test("manual settings reject network, broadcast and foreign gateways", () => {
    assert.equal(W.checkManual("192.168.0.20", 24, "192.168.0.1"), "");
    assert.equal(W.checkManual("192.168.0.20", 24, ""), "");
    assert.equal(W.checkManual("192.168.0.0", 24, ""), "invalid-address");
    assert.equal(W.checkManual("192.168.0.255", 24, ""), "invalid-address");
    assert.equal(W.checkManual("192.168.0.20", 24, "192.168.0.20"), "invalid-gateway");
    assert.equal(W.checkManual("192.168.0.20", 24, "192.168.1.1"), "gateway-outside-subnet");
    // Point-to-point links often route through an on-link gateway outside the prefix.
    assert.equal(W.checkManual("203.0.113.7", 32, "203.0.113.1"), "");
    assert.equal(W.checkManual("203.0.113.6", 31, ""), "");
});

test("DNS lists are short, distinct and valid", () => {
    assert.deepEqual(plain(W.splitDns(" 1.1.1.1, 9.9.9.9\n8.8.8.8 ")), ["1.1.1.1", "9.9.9.9", "8.8.8.8"]);
    assert.equal(W.checkDns(["1.1.1.1", "9.9.9.9", "8.8.8.8"], true), "");
    assert.equal(W.checkDns(["1.1.1.1", "9.9.9.9", "8.8.8.8", "8.8.4.4"], false), "too-many-dns");
    assert.equal(W.checkDns([], true), "dns-required");
    assert.equal(W.checkDns([], false), "");
    assert.equal(W.checkDns(["1.1.1"], false), "invalid-dns");
    assert.equal(W.checkDns(["1.1.1.1", "1.1.1.1"], false), "duplicate-dns");
});

test("requests carry exactly what the daemon parses", () => {
    const s = snapshot();
    assert.deepEqual(plain(W.buildRequest(s, {mode: "auto", address: "10.0.0.5", prefix: "8", gateway: "x", dns: "junk"})), {
        request: {interface: "enp3s0", uuid: UUID, mode: "auto", address: "", prefix: null, gateway: "", dns: []}, error: ""});
    assert.deepEqual(plain(W.buildRequest(s, {mode: "auto-dns", address: "", prefix: "", gateway: "", dns: "1.1.1.1, 9.9.9.9"})).request,
        {interface: "enp3s0", uuid: UUID, mode: "auto-dns", address: "", prefix: null, gateway: "", dns: ["1.1.1.1", "9.9.9.9"]});
    assert.equal(W.buildRequest(s, {mode: "auto-dns", dns: ""}).error, "dns-required");
    assert.deepEqual(plain(W.buildRequest(s, {mode: "manual", address: " 192.0.2.50 ", prefix: "255.255.255.0", gateway: "192.0.2.1", dns: "192.0.2.1"})).request,
        {interface: "enp3s0", uuid: UUID, mode: "manual", address: "192.0.2.50", prefix: 24, gateway: "192.0.2.1", dns: ["192.0.2.1"]});
    assert.equal(W.buildRequest(s, {mode: "manual", address: "192.0.2", prefix: "24", gateway: "", dns: ""}).error, "invalid-address");
    assert.equal(W.buildRequest(s, {mode: "manual", address: "192.0.2.50", prefix: "40", gateway: "", dns: ""}).error, "invalid-prefix");
    assert.equal(W.buildRequest(s, {mode: "manual", address: "192.0.2.50", prefix: "24", gateway: "gw", dns: ""}).error, "invalid-gateway");
    assert.equal(W.buildRequest(s, {mode: "manual", address: "192.0.2.50", prefix: "24", gateway: "198.51.100.1", dns: ""}).error, "gateway-outside-subnet");
    assert.equal(W.buildRequest(s, {mode: "manual", address: "192.0.2.50", prefix: "24", gateway: "", dns: "1.1.1.1 2.2.2.2 3.3.3.3 4.4.4.4"}).error, "too-many-dns");
    assert.equal(W.buildRequest(s, {mode: "other"}).error, "invalid-request");
    assert.equal(W.buildRequest(snapshot({editable: false, reason: "not-connected"}), {mode: "auto"}).error, "not-connected");
    assert.equal(W.buildRequest(null, {mode: "auto"}).error, "not-connected");
});

test("the form starts from the saved profile", () => {
    assert.deepEqual(plain(W.formFrom(snapshot())), {mode: "auto", address: "", prefix: "24", gateway: "", dns: ""});
    const dns = snapshot({ipv4: Object.assign({}, snapshot().ipv4, {ignoreAutoDns: true, dns: ["1.1.1.1", "9.9.9.9"]})});
    assert.deepEqual(plain(W.formFrom(dns)), {mode: "auto-dns", address: "", prefix: "24", gateway: "", dns: "1.1.1.1, 9.9.9.9"});
    const manual = snapshot({ipv4: Object.assign({}, snapshot().ipv4, {method: "manual",
        addresses: [{address: "192.0.2.50", prefix: 25}], gateway: "192.0.2.1", dns: ["192.0.2.1"]})});
    assert.deepEqual(plain(W.formFrom(manual)), {mode: "manual", address: "192.0.2.50", prefix: "25", gateway: "192.0.2.1", dns: "192.0.2.1"});
});

test("only well-formed daemon replies reach the screen", () => {
    assert.deepEqual(plain(W.validatedSnapshot(snapshot())), plain(snapshot()));
    const absent = {networkManager: false, device: null, profile: null, editable: false, reason: "no-network-manager"};
    assert.equal(W.validatedSnapshot(absent).reason, "no-network-manager");
    const offline = {networkManager: true, device: {interface: "eth0", state: "unavailable", carrier: false},
                     profile: null, editable: false, reason: "not-connected"};
    assert.equal(W.validatedSnapshot(offline).device.carrier, false);
    const broken = [
        null, [], {},
        snapshot({reason: "other"}),
        snapshot({device: {interface: "eth‮0", state: "activated", carrier: true}}),
        snapshot({device: {interface: "a-very-long-interface", state: "activated", carrier: true}}),
        snapshot({device: {interface: "eth0", state: "up", carrier: true}}),
        snapshot({profile: {uuid: "not-a-uuid", name: "x"}}),
        snapshot({profile: {uuid: UUID, name: "a\nb"}}),
        snapshot({ipv4: Object.assign({}, snapshot().ipv4, {method: "static"})}),
        snapshot({ipv4: Object.assign({}, snapshot().ipv4, {dns: ["1.1.1.1; rm"]})}),
        snapshot({ipv4: Object.assign({}, snapshot().ipv4, {current: {addresses: [{address: "192.0.2.10", prefix: 40}], gateway: null, dns: []}})}),
        snapshot({ipv6: {method: "auto", current: {addresses: [{address: "192.0.2.1", prefix: 64}], gateway: null, dns: []}}}),
        snapshot({profile: {uuid: "", name: "x"}}),
    ];
    for (const value of broken) assert.equal(W.validatedSnapshot(value), null, JSON.stringify(value));
    // An unsupported profile has no usable UUID but is still shown.
    const unsupported = snapshot({editable: false, reason: "unsupported-profile", profile: {uuid: "", name: "회사 유선"}});
    assert.equal(W.validatedSnapshot(unsupported).reason, "unsupported-profile");
});

test("every outcome has a Korean sentence", () => {
    assert.equal(W.resultText({phase: "done", ok: true, result: "kept"}), "새 설정을 저장했습니다.");
    assert.equal(W.resultText({phase: "done", ok: true, result: "reverted", error: "timeout"}), "확인이 없어 이전 설정으로 되돌렸습니다.");
    assert.equal(W.resultText({phase: "done", ok: true, result: "reverted", error: ""}), "이전 설정으로 되돌렸습니다.");
    assert.equal(W.resultText({phase: "done", ok: false, result: "reverted", error: "activation-failed"}),
        "새 설정으로 연결하지 못해 이전 설정으로 되돌렸습니다.");
    assert.equal(W.resultText({phase: "done", ok: false, result: "unchanged", error: "denied"}), "권한이 없어 바꾸지 않았습니다. 설정은 그대로입니다.");
    assert.equal(W.resultText({phase: "done", ok: false, result: "unchanged", error: "cancelled"}), "인증을 취소해 바꾸지 않았습니다.");
    assert.equal(W.resultText({phase: "done", ok: true, result: "unchanged"}), "이미 같은 설정입니다.");
    assert.match(W.resultText({phase: "done", ok: false, result: "revert-failed", error: "no-address"}), /되돌리지 못했습니다/);
    assert.match(W.resultText(null), /바꾸지 못했습니다/);
    for (const code of ["invalid-address", "invalid-prefix", "invalid-gateway", "gateway-outside-subnet", "invalid-dns", "too-many-dns",
                        "duplicate-dns", "dns-required", "auth-timeout", "activation-denied", "no-address", "profile-changed", "closed"])
        assert.notEqual(W.errorText(code), W.errorText("unknown-code"), code);
    assert.equal(W.methodLabel("auto", true), "자동 주소 + 직접 DNS");
    assert.equal(W.methodLabel("manual", false), "수동");
    assert.equal(W.stateLabel({state: "activated", carrier: true}), "연결됨");
    assert.equal(W.stateLabel({state: "unavailable", carrier: false}), "케이블 연결 안 됨");
    for (const reason of ["no-network-manager", "no-wired-device", "not-connected", "unsupported-profile"]) assert.ok(W.reasonText(reason));
});
