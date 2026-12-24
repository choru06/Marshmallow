// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell
import "shell/VpnImportLogic.js" as Logic

Item {
    id: root
    width: 520
    height: 900

    EverydayTheme { id: sampleTheme }

    Component {
        id: rowComponent
        Shell.VpnImportRow {
            width: 480
            theme: sampleTheme
            daemon: "/test/marshmallow-daemon"
        }
    }

    TestCase {
        id: suite
        name: "VpnImportRow"
        when: windowShown
        property var row: null
        property var ready: []

        readonly property string uuid: "0b3e1c2a-1d2f-4e5a-8b6c-7d8e9f0a1b2c"
        readonly property var other: ({uuid: "a1b2c3d4-e5f6-4a7b-8c9d-0e1f2a3b4c5d", name: "집 WireGuard", kind: "wireguard", state: "inactive"})

        function init() {
            sampleTheme.motionEnabled = false;
            sampleTheme.reducedMotion = true;
            ready = [];
        }

        function create(properties) {
            row = createTemporaryObject(rowComponent, root, Object.assign({active: true}, properties || {}));
            verify(row !== null);
            row.profileReady.connect(uuid => { suite.ready = suite.ready.concat([uuid]); });
            return row;
        }
        function child(name) {
            const item = findChild(row, name);
            verify(item !== null, "Missing " + name);
            return item;
        }
        function worker() {
            const request = findChild(row, "vpnImportRequest");
            verify(request !== null);
            const process = findChild(request, "bridgeWorker");
            verify(process !== null);
            return process;
        }
        function command() {
            const value = worker().command;
            compare(value.slice(0, 2), ["/test/marshmallow-daemon", "--helper"]);
            return value.slice(2);
        }
        // A reply may start the next request at once (a picked .ovpn is imported).
        function finish(reply, code) {
            const process = worker();
            verify(process.running, "a request is running");
            const before = row.pending;
            verify(before !== "");
            process.stdout.text = JSON.stringify(reply);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(code || 0, 0);
            tryVerify(() => row.pending !== before);
        }
        // The row is shown once the daemon says nmcli is installed.
        function shown(properties) {
            create(properties);
            compare(command(), ["vpn-import-check"]);
            finish({ok: true, value: {schemaVersion: 1, nmcli: true}});
            verify(row.visible);
            waitForRendering(row);
        }
        function pickFile(path) {
            const pick = child("vpnImportPick");
            verify(pick.visible && pick.enabled);
            mouseClick(pick);
            compare(command(), ["vpn-pick-file"]);
            compare(pick.text, "파일 고르는 중…");
            verify(!pick.enabled, "one request at a time");
            finish({ok: true, value: {schemaVersion: 1, path: path, cancelled: false}});
        }
        function imported(kind, extra) {
            finish({ok: true, value: Object.assign({schemaVersion: 1, uuid: uuid, kind: kind, autoconnect: false,
                stoppedActivation: false}, extra || {})});
        }

        function test_nothing_is_asked_without_the_daemon_or_while_inactive() {
            const plain = createTemporaryObject(rowComponent, root, {daemon: "", active: true});
            verify(!plain.visible);
            compare(findChild(findChild(plain, "vpnImportRequest"), "bridgeWorker").running, false);
            create({active: false});
            verify(!row.visible);
            compare(worker().running, false, "no check before the card's place is showing");
            row.active = true;
            compare(command(), ["vpn-import-check"]);
        }

        function test_the_row_needs_nmcli() {
            create();
            compare(command(), ["vpn-import-check"]);
            verify(!row.visible, "hidden until the daemon answers");
            finish({ok: true, value: {schemaVersion: 1, nmcli: false}});
            verify(!row.visible, "hidden without nmcli");
            row.active = false;
            row.active = true;
            finish({ok: false, error: "process-exit"}, 1);
            verify(!row.visible, "an older daemon without the verb hides it");
            row.active = false;
            row.active = true;
            finish({ok: true, value: {schemaVersion: 1, nmcli: true}});
            verify(row.visible);
        }

        function test_an_empty_list_explains_and_offers_the_import() {
            shown({profiles: []});
            const empty = child("vpnImportEmpty");
            verify(empty.visible);
            verify(empty.text.indexOf("저장된 VPN 프로필이 없습니다") === 0, empty.text);
            const pick = child("vpnImportPick");
            verify(pick.visible);
            verify(pick.width >= 48 && pick.height >= 48);
            compare(pick.text, "VPN 프로필 가져오기…");
            row.profiles = [other];
            verify(!empty.visible, "no empty note beside saved profiles");
            verify(pick.visible);
        }

        function test_an_ovpn_file_is_imported_as_openvpn_and_its_row_is_focused() {
            shown({profiles: [other]});
            pickFile("/home/u/내려받기/사무실.ovpn");
            compare(command(), ["vpn-import", "openvpn", "/home/u/내려받기/사무실.ovpn"]);
            compare(child("vpnImportPick").text, "가져오는 중…");
            imported("openvpn");
            const message = child("vpnImportMessage");
            verify(message.visible);
            verify(message.text.indexOf("‘사무실.ovpn’ 프로필을 가져왔습니다.") === 0, message.text);
            verify(message.text.indexOf("처음 연결할 때 사용자 이름이나 암호를 물어볼 수 있습니다.") >= 0, message.text);
            verify(Qt.colorEqual(message.color, sampleTheme.ink));
            compare(ready, [], "waits for NetworkManager to list it");
            row.profiles = [other, {uuid: uuid, name: "사무실", kind: "openvpn", state: "inactive"}];
            compare(ready, [uuid]);
            verify(message.text.indexOf("‘사무실’ 프로필을 가져왔습니다.") === 0, message.text);
            compare(row.waitingUuid, "");
        }

        function test_a_profile_listed_before_the_reply_is_found_at_once() {
            shown();
            row.profiles = [other, {uuid: uuid.toUpperCase(), name: "Office", kind: "openvpn", state: "inactive"}];
            verify(Logic.profileFor(row.profiles, uuid) !== null, "the listed profile matches in either case");
            pickFile("/home/u/office.ovpn");
            compare(command(), ["vpn-import", "openvpn", "/home/u/office.ovpn"]);
            imported("openvpn");
            compare(row.message.indexOf("‘Office’ 프로필을 가져왔습니다."), 0, row.message);
            compare(row.waitingUuid, "");
            compare(ready, [uuid.toUpperCase()]);
        }

        function test_a_conf_file_asks_for_its_type_from_the_keyboard() {
            shown();
            pickFile("/home/u/wg0.conf");
            compare(worker().running, false, "nothing is imported before the type is chosen");
            const choice = child("vpnImportChoice");
            verify(choice.visible);
            verify(!child("vpnImportPick").visible);
            compare(child("vpnImportChoicePrompt").text, "‘wg0.conf’ 파일의 종류를 고르세요.");
            verify(!child("vpnImportWireGuardHint").visible);
            const openVpn = child("vpnImportOpenVpn");
            const wireGuard = child("vpnImportWireGuard");
            const cancel = child("vpnImportCancel");
            for (const button of [openVpn, wireGuard, cancel]) verify(button.width >= 48 && button.height >= 48);
            tryCompare(openVpn, "activeFocus", true);
            keyClick(Qt.Key_Tab);
            verify(wireGuard.activeFocus);
            keyClick(Qt.Key_Tab);
            verify(cancel.activeFocus);
            keyClick(Qt.Key_Escape);
            verify(!choice.visible);
            compare(row.chosenPath, "");
            tryCompare(child("vpnImportPick"), "activeFocus", true);
            compare(worker().running, false);

            pickFile("/home/u/wg0.conf");
            tryCompare(openVpn, "activeFocus", true);
            keyClick(Qt.Key_Tab);
            verify(wireGuard.activeFocus);
            keyClick(Qt.Key_Space);
            compare(command(), ["vpn-import", "wireguard", "/home/u/wg0.conf"]);
            verify(!choice.visible);
            imported("wireguard", {stoppedActivation: true});
            const text = child("vpnImportMessage").text;
            verify(text.indexOf("NetworkManager가 바로 연결을 시작해서 중지했습니다.") >= 0, text);
            verify(text.indexOf("처음 연결할 때") >= 0, text);
        }

        function test_a_long_conf_name_can_only_be_openvpn() {
            shown();
            pickFile("/home/u/my-office-tunnel.conf");
            const wireGuard = child("vpnImportWireGuard");
            verify(!wireGuard.enabled);
            compare(wireGuard.Accessible.description, Logic.errorMessage("import-file-name"));
            verify(child("vpnImportWireGuardHint").visible);
            verify(!row.choose("wireguard"));
            compare(worker().running, false);
            mouseClick(child("vpnImportOpenVpn"));
            compare(command(), ["vpn-import", "openvpn", "/home/u/my-office-tunnel.conf"]);
            imported("openvpn");
        }

        function test_each_refusal_is_explained_in_korean_data() {
            return [{tag: "too large", error: "import-too-large", part: "1MiB"},
                    {tag: "not a regular file", error: "import-not-file", part: "일반 파일이 아닙니다"},
                    {tag: "bad WireGuard name", error: "import-file-name", part: "15자"},
                    {tag: "plugin missing", error: "plugin-missing", part: "플러그인"},
                    {tag: "nmcli missing", error: "nmcli-missing", part: "nmcli"},
                    {tag: "import failed", error: "import-failed", part: "가져오지 못했습니다"},
                    {tag: "invalid content", error: "import-invalid", part: "종류가 맞는지"},
                    {tag: "unreadable", error: "import-path", part: "권한"},
                    {tag: "timeout", error: "timeout", part: "늦어"}];
        }
        function test_each_refusal_is_explained_in_korean(data) {
            shown();
            pickFile("/home/u/office.ovpn");
            compare(command()[0], "vpn-import");
            if (data.error === "timeout") finish({ok: false, error: "timeout"}, 0);
            else finish({ok: false, error: data.error, message: "daemon text"}, 1);
            const message = child("vpnImportMessage");
            verify(message.visible);
            compare(message.text, Logic.errorMessage(data.error));
            verify(message.text.indexOf(data.part) >= 0, message.text);
            verify(Qt.colorEqual(message.color, sampleTheme.berry));
            compare(message.Accessible.role, Accessible.AlertMessage);
            compare(ready, []);
            verify(child("vpnImportPick").enabled, "the next file can be tried");
        }

        function test_picker_cancel_failure_and_unsupported_file() {
            shown();
            const pick = child("vpnImportPick");
            mouseClick(pick);
            finish({ok: true, value: {schemaVersion: 1, path: null, cancelled: true}});
            compare(child("vpnImportMessage").visible, false, "a cancel says nothing");
            tryCompare(pick, "activeFocus", true);
            mouseClick(pick);
            finish({ok: false, error: "picker-unavailable", message: "x"}, 1);
            compare(child("vpnImportMessage").text, Logic.errorMessage("picker-unavailable"));
            pickFile("/home/u/notes.txt");
            compare(child("vpnImportMessage").text, Logic.errorMessage("unsupported-file"));
            compare(worker().running, false);
        }

        function test_a_file_chosen_after_the_card_closed_is_not_imported() {
            shown();
            mouseClick(child("vpnImportPick"));
            compare(command(), ["vpn-pick-file"]);
            row.active = false;
            finish({ok: true, value: {schemaVersion: 1, path: "/home/u/office.ovpn", cancelled: false}});
            compare(worker().running, false);
            compare(row.message, "");
        }

        function test_a_late_listing_is_mentioned() {
            shown();
            pickFile("/home/u/office.ovpn");
            imported("openvpn");
            compare(row.waitingUuid, uuid);
            const before = row.message;
            const settle = child("vpnImportSettle");
            verify(settle.running);
            settle.triggered();
            compare(row.message, before + " 목록에 나타나기까지 시간이 걸릴 수 있습니다.");
            compare(row.waitingUuid, "");
            row.profiles = [{uuid: uuid, name: "Office", kind: "openvpn", state: "inactive"}];
            compare(ready, [], "a profile listed later is not focused unasked");
        }
    }
}
