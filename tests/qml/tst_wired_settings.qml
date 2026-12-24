// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 360
    height: 900
    EverydayTheme { id: sampleTheme }
    Component {
        id: component
        Shell.WiredSettingsCard { theme: sampleTheme; width: 340 }
    }
    TestCase {
        name: "WiredSettings"
        when: windowShown
        readonly property string daemon: "/usr/libexec/marshmallow-daemon"
        readonly property string uuid: "0f6c1b52-3a5e-4d0e-9c1e-7a1b2c3d4e5f"
        property var card
        property var request
        property var reader
        property var worker
        function snapshot(method, ignoreAutoDns, dns) {
            return {networkManager: true, editable: true, reason: "",
                    device: {interface: "enp3s0", state: "activated", carrier: true},
                    profile: {uuid: uuid, name: "유선 연결 1"},
                    ipv4: {method: method, addresses: method === "manual" ? [{address: "192.0.2.50", prefix: 24}] : [],
                           gateway: method === "manual" ? "192.0.2.1" : null, dns: dns, ignoreAutoDns: ignoreAutoDns,
                           current: {addresses: [{address: method === "manual" ? "192.0.2.50" : "192.0.2.10", prefix: 24}],
                                     gateway: "192.0.2.1", dns: dns.length ? dns : ["192.0.2.1"]}},
                    ipv6: {method: "auto", current: {addresses: [{address: "2001:db8::10", prefix: 64}], gateway: "fe80::1", dns: []}}};
        }
        function init() {
            failOnWarning(/.*/);
            card = createTemporaryObject(component, root);
            verify(card !== null);
            request = findChild(card, "wiredSettingsRequest");
            reader = findChild(request, "bridgeWorker");
            worker = findChild(card, "wiredSettingsWorker");
            card.daemon = daemon;
            card.requested = true;
        }
        function reply(payload) {
            compare(reader.command, [daemon, "--helper", "wired-settings", "read"]);
            reader.stdout.text = JSON.stringify(payload);
            reader.stdout.streamFinished();
            reader.running = false;
            reader.exited(0, 0);
            tryCompare(request, "running", false);
        }
        function line(value) { worker.stdout.read(JSON.stringify(value)); }
        function exitWorker() {
            worker.running = false;
            worker.exited(0, 0);
        }
        function field(name, text) {
            const item = findChild(card, name);
            verify(item.visible, name);
            item.text = text;
        }
        // The form opens from the button under the details.
        function edit() {
            const button = findChild(card, "wiredSettingsEdit");
            tryVerify(() => button.visible && button.enabled && button.height >= 48);
            mouseClick(button);
            tryVerify(() => findChild(card, "wiredSettingsEditor").visible);
            tryVerify(() => {
                const focused = root.Window.activeFocusItem;
                return findChild(card, "wiredSettingsMode").activeFocus
                    || (!!focused && String(focused.objectName).startsWith("segmentOption_"));
            });
        }
        function sent() {
            verify(worker.running);
            compare(worker.command.slice(0, 4), [daemon, "--helper", "wired-settings", "apply"]);
            return JSON.parse(worker.command[4]);
        }
        function applyButton() {
            const button = findChild(card, "wiredSettingsApply");
            tryVerify(() => button.visible && button.width >= 48 && button.height >= 48);
            return button;
        }

        function test_shows_connection_and_keeps_a_confirmed_manual_address() {
            reply({ok: true, value: snapshot("auto", false, [])});
            compare(findChild(card, "wiredSettingsStatus").text, "enp3s0 · 연결됨");
            compare(findChild(card, "wiredSettingsMethod").text, "IPv4 설정: 자동 (DHCP)");
            compare(findChild(card, "wiredSettingsAddresses").text, "현재 주소: 192.0.2.10/24");
            compare(findChild(card, "wiredSettingsDns").text, "DNS: 192.0.2.1");
            verify(findChild(card, "wiredSettingsIpv6").text.includes("2001:db8::10/64"));
            verify(card.visible);
            verify(!findChild(card, "wiredSettingsEditor").visible, "the form stays closed until asked for");
            edit();
            verify(!findChild(card, "wiredSettingsAddress").visible);
            card.mode = "manual";
            field("wiredSettingsAddress", "192.0.2.50");
            field("wiredSettingsPrefix", "255.255.255.0");
            field("wiredSettingsGateway", "192.0.2.1");
            field("wiredSettingsDnsField", "1.1.1.1, 9.9.9.9");
            const apply = applyButton();
            apply.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            compare(sent(), {interface: "enp3s0", uuid: uuid, mode: "manual", address: "192.0.2.50",
                             prefix: 24, gateway: "192.0.2.1", dns: ["1.1.1.1", "9.9.9.9"]});
            verify(!apply.enabled);
            line({phase: "authorizing"});
            verify(findChild(card, "wiredSettingsProgress").text.includes("권한"));
            line({phase: "verifying"});
            verify(findChild(card, "wiredSettingsProgress").text.includes("다시 연결"));
            line({phase: "confirm", ok: true, result: "", error: "", seconds: 20, value: snapshot("manual", false, ["1.1.1.1", "9.9.9.9"])});
            compare(card.phase, "confirm");
            verify(findChild(card, "wiredSettingsConfirmText").text.includes("20초"));
            const keep = findChild(card, "wiredSettingsKeep");
            tryVerify(() => keep.activeFocus && keep.width >= 48 && keep.height >= 48);
            verify(findChild(card, "wiredSettingsRevert").height >= 48);
            keyClick(Qt.Key_Return);
            compare(worker.writes, ["keep\n"]);
            compare(card.phase, "finishing");
            line({phase: "done", ok: true, result: "kept", error: "", value: snapshot("manual", false, ["1.1.1.1", "9.9.9.9"])});
            compare(card.phase, "");
            compare(findChild(card, "wiredSettingsMessage").text, "새 설정을 저장했습니다.");
            compare(findChild(card, "wiredSettingsMethod").text, "IPv4 설정: 수동");
            compare(card.mode, "manual");
            verify(!findChild(card, "wiredSettingsEditor").visible, "a kept change closes the form");
            tryVerify(() => findChild(card, "wiredSettingsEdit").activeFocus);
            exitWorker();
            wait(600);
            compare(findChild(card, "wiredSettingsMessage").text, "새 설정을 저장했습니다.");
        }

        function test_silence_reverts_auto_address_with_custom_dns() {
            reply({ok: true, value: snapshot("auto", false, [])});
            edit();
            card.mode = "auto-dns";
            verify(!findChild(card, "wiredSettingsAddress").visible);
            field("wiredSettingsDnsField", "9.9.9.9");
            applyButton().clicked();
            compare(sent(), {interface: "enp3s0", uuid: uuid, mode: "auto-dns", address: "",
                             prefix: null, gateway: "", dns: ["9.9.9.9"]});
            line({phase: "confirm", seconds: 2, value: snapshot("auto", true, ["9.9.9.9"])});
            compare(card.remaining, 2);
            const countdown = findChild(card, "wiredSettingsCountdown");
            countdown.triggered();
            compare(worker.writes.length, 0);
            countdown.triggered();
            compare(worker.writes, ["revert\n"]);
            line({phase: "done", ok: true, result: "reverted", error: "timeout", value: snapshot("auto", false, [])});
            compare(findChild(card, "wiredSettingsMessage").text, "확인이 없어 이전 설정으로 되돌렸습니다.");
            compare(card.mode, "auto");
        }

        function test_explicit_revert_and_failed_link_report_the_previous_settings() {
            reply({ok: true, value: snapshot("auto", false, [])});
            edit();
            card.mode = "manual";
            field("wiredSettingsAddress", "192.0.2.99");
            field("wiredSettingsPrefix", "24");
            field("wiredSettingsGateway", "");
            field("wiredSettingsDnsField", "");
            applyButton().clicked();
            line({phase: "authorizing"});
            line({phase: "verifying"});
            line({phase: "done", ok: false, result: "reverted", error: "no-address", value: snapshot("auto", false, [])});
            compare(card.phase, "");
            compare(findChild(card, "wiredSettingsMessage").text, "새 설정으로 IP 주소를 받지 못해 이전 설정으로 되돌렸습니다.");
            verify(findChild(card, "wiredSettingsEditor").visible, "a failed change keeps the form");
            exitWorker();
            wait(600);
            card.mode = "auto-dns";
            field("wiredSettingsDnsField", "1.1.1.1");
            applyButton().clicked();
            line({phase: "confirm", seconds: 20, value: snapshot("auto", true, ["1.1.1.1"])});
            findChild(card, "wiredSettingsRevert").clicked();
            compare(worker.writes, ["revert\n"]);
            line({phase: "done", ok: true, result: "reverted", error: "", value: snapshot("auto", false, [])});
            compare(findChild(card, "wiredSettingsMessage").text, "이전 설정으로 되돌렸습니다.");
        }

        function test_denied_and_cancelled_change_nothing_and_are_not_retried() {
            reply({ok: true, value: snapshot("auto", false, [])});
            edit();
            card.mode = "auto-dns";
            field("wiredSettingsDnsField", "1.1.1.1");
            applyButton().clicked();
            line({phase: "authorizing"});
            line({phase: "done", ok: false, result: "unchanged", error: "denied", value: snapshot("auto", false, [])});
            compare(findChild(card, "wiredSettingsMessage").text, "권한이 없어 바꾸지 않았습니다. 설정은 그대로입니다.");
            exitWorker();
            wait(600);
            verify(!worker.running);
            compare(worker.writes.length, 0);
            applyButton().clicked();
            line({phase: "done", ok: false, result: "unchanged", error: "cancelled", value: null});
            compare(findChild(card, "wiredSettingsMessage").text, "인증을 취소해 바꾸지 않았습니다.");
            // Without a value the card reads the connection again.
            tryVerify(() => request.running);
            reply({ok: true, value: snapshot("auto", false, [])});
            exitWorker();
            wait(600);
            compare(findChild(card, "wiredSettingsMessage").text, "인증을 취소해 바꾸지 않았습니다.");
        }

        function test_invalid_form_never_starts_the_helper() {
            reply({ok: true, value: snapshot("auto", false, [])});
            edit();
            card.mode = "manual";
            field("wiredSettingsAddress", "192.168.0.20");
            field("wiredSettingsPrefix", "24");
            field("wiredSettingsGateway", "10.0.0.1");
            applyButton().clicked();
            verify(!worker.running);
            compare(findChild(card, "wiredSettingsMessage").text, "게이트웨이는 같은 서브넷 안의 주소여야 합니다.");
            field("wiredSettingsGateway", "192.168.0.1");
            field("wiredSettingsDnsField", "1.1.1.1 2.2.2.2 3.3.3.3 4.4.4.4");
            applyButton().clicked();
            verify(!worker.running);
            compare(findChild(card, "wiredSettingsMessage").text, "DNS 서버는 3개까지 입력할 수 있습니다.");
        }

        function test_helper_that_stops_without_an_answer_is_reported() {
            reply({ok: true, value: snapshot("auto", false, [])});
            edit();
            card.mode = "auto-dns";
            field("wiredSettingsDnsField", "1.1.1.1");
            applyButton().clicked();
            line({phase: "authorizing"});
            worker.running = false;
            worker.exited(1, 0);
            tryCompare(card, "phase", "");
            verify(findChild(card, "wiredSettingsMessage").text.includes("바꾸지 못했습니다"));
        }

        function test_hidden_without_network_manager_or_wired_device() {
            reply({ok: true, value: {networkManager: false, device: null, profile: null, editable: false, reason: "no-network-manager"}});
            verify(!card.visible);
            verify(card.refresh());
            reply({ok: true, value: {networkManager: true, device: null, profile: null, editable: false, reason: "no-wired-device"}});
            verify(!card.visible);
            verify(card.refresh());
            reply({ok: true, value: {networkManager: true, device: {interface: "eth0", state: "unavailable", carrier: false},
                                     profile: null, editable: false, reason: "not-connected"}});
            verify(card.visible);
            compare(findChild(card, "wiredSettingsStatus").text, "eth0 · 케이블 연결 안 됨");
            verify(findChild(card, "wiredSettingsReason").text.includes("케이블"));
            verify(!findChild(card, "wiredSettingsEdit").visible);
            verify(!findChild(card, "wiredSettingsEditor").visible);
            verify(!findChild(card, "wiredSettingsDetails").visible);
            verify(card.refresh());
            reply({ok: true, value: {networkManager: true, device: "bad", profile: null, editable: false, reason: ""}});
            verify(!card.visible, "a reply of the wrong shape shows nothing");
            verify(card.refresh());
            reply({ok: false, error: "unavailable"});
            verify(!card.visible);
            card.requested = false;
            compare(card.snapshot, null);
            compare(findChild(card, "wiredSettingsMessage").text, "");
        }

        function test_no_daemon_or_closed_section_asks_nothing() {
            card.requested = false;
            card.daemon = "";
            const quiet = createTemporaryObject(component, root, {requested: true, daemon: ""});
            verify(quiet !== null);
            verify(!quiet.visible);
            verify(!findChild(findChild(quiet, "wiredSettingsRequest"), "bridgeWorker").running);
            // Both properties at creation: the read starts once, after completion.
            const early = createTemporaryObject(component, root, {requested: true, daemon: daemon});
            verify(early !== null);
            const process = findChild(findChild(early, "wiredSettingsRequest"), "bridgeWorker");
            tryVerify(() => process.running);
            compare(process.command, [daemon, "--helper", "wired-settings", "read"]);
        }
    }
}
