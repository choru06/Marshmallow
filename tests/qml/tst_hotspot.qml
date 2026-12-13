// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 520
    height: 900

    EverydayTheme { id: sampleTheme }

    Component {
        id: cardComponent
        Shell.HotspotCard {
            width: 480
            theme: sampleTheme
            daemon: "/test/marshmallow-daemon"
        }
    }

    TestCase {
        id: suite
        name: "HotspotCard"
        when: windowShown
        property var card: null

        readonly property var idle: ({supported: true, reason: "", active: false, activating: false, saved: false,
            name: "Hotspot-minji", disconnects: true, current: "집 Wi-Fi", suggestedPassword: "abcd-efgh-jkmn"})

        function init() {
            sampleTheme.motionEnabled = false;
            sampleTheme.reducedMotion = true;
        }

        function create(active) {
            card = createTemporaryObject(cardComponent, root, {active: active !== false});
            verify(card !== null);
            return card;
        }
        function child(name) {
            const item = findChild(card, name);
            verify(item !== null, "Missing " + name);
            return item;
        }
        function worker() {
            const request = findChild(card, "hotspotRequest");
            verify(request !== null);
            const process = findChild(request, "bridgeWorker");
            verify(process !== null);
            return process;
        }
        function verb() {
            const command = worker().command;
            compare(command.slice(0, 3), ["/test/marshmallow-daemon", "--helper", "hotspot"]);
            return command[3];
        }
        function finish(reply, code) {
            const process = worker();
            verify(process.running, "a request is running");
            process.stdout.text = JSON.stringify(reply);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(code || 0, 0);
            tryCompare(card, "busy", false);
        }
        function ready(status) {
            create();
            compare(verb(), "status");
            finish({ok: true, value: status || idle});
            waitForRendering(card);
        }
        function openForm() {
            const setup = child("hotspotSetup");
            verify(setup.visible);
            mouseClick(setup);
            tryCompare(child("hotspotForm"), "visible", true);
        }

        function test_hidden_without_the_daemon_or_while_the_drawer_is_closed() {
            const plain = createTemporaryObject(cardComponent, root, {daemon: "", active: true});
            verify(!plain.visible);
            compare(findChild(findChild(plain, "hotspotRequest"), "bridgeWorker").running, false,
                    "nothing is asked without the daemon");
            create(false);
            verify(!card.visible);
            compare(worker().running, false);
            card.active = true;
            verify(card.visible);
            compare(verb(), "status");
        }

        function test_status_offers_setup_or_explains_why_not() {
            ready();
            compare(child("hotspotSummary").text, "꺼짐");
            verify(child("hotspotSetup").visible);
            verify(!child("hotspotForm").visible);
            verify(child("hotspotSetup").height >= 48);

            card.active = false;
            card.active = true;
            finish({ok: true, value: Object.assign({}, idle, {supported: false, reason: "ap-unsupported", suggestedPassword: undefined})});
            verify(child("hotspotSummary").text.indexOf("AP 모드") >= 0);
            verify(!child("hotspotSetup").visible);

            card.active = false;
            card.active = true;
            finish({ok: false, error: "unavailable", message: "NetworkManager에 연결할 수 없습니다."}, 1);
            compare(child("hotspotMessage").text, "NetworkManager에 연결할 수 없습니다.");
            verify(child("hotspotRetry").visible);
            mouseClick(child("hotspotRetry"));
            compare(verb(), "status");
        }

        function test_password_is_masked_with_a_toggle_and_the_warning_comes_first() {
            ready();
            openForm();
            const name = child("hotspotName");
            const password = child("hotspotPassword");
            compare(name.text, "Hotspot-minji");
            compare(password.text, "abcd-efgh-jkmn", "a generated password is offered");
            compare(password.echoMode, TextInput.Password);
            const toggle = child("hotspotPasswordToggle");
            compare(toggle.text, "보기");
            verify(toggle.height >= 48);
            mouseClick(toggle);
            compare(password.echoMode, TextInput.Normal);
            compare(toggle.text, "숨김");
            mouseClick(toggle);
            compare(password.echoMode, TextInput.Password);
            compare(worker().running, false, "showing a new password asks nothing");

            const warning = child("hotspotWarning");
            verify(warning.visible);
            verify(warning.text.indexOf("‘집 Wi-Fi’") >= 0, warning.text);
            verify(warning.text.indexOf("끊어지") >= 0);
            compare(child("hotspotStart").text, "연결 끊고 켜기");
        }

        function test_no_warning_when_a_second_radio_is_free() {
            ready(Object.assign({}, idle, {disconnects: false, current: ""}));
            openForm();
            verify(!child("hotspotWarning").visible);
            compare(child("hotspotStart").text, "핫스팟 켜기");
        }

        function test_keyboard_flow_validation_and_escape() {
            ready();
            openForm();
            const name = child("hotspotName");
            const password = child("hotspotPassword");
            tryCompare(name, "activeFocus", true);
            keyClick(Qt.Key_Tab);
            verify(password.activeFocus);
            keyClick(Qt.Key_Tab);
            verify(child("hotspotPasswordToggle").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(child("hotspotCancel").activeFocus);
            keyClick(Qt.Key_Tab);
            verify(child("hotspotStart").activeFocus);

            password.forceActiveFocus();
            password.selectAll();
            keyClick(Qt.Key_Delete);
            keyClick("s");
            keyClick(Qt.Key_Return);
            compare(child("hotspotFormError").text, "암호는 8자 이상이어야 합니다.");
            compare(worker().running, false, "an invalid form sends nothing");
            verify(password.activeFocus);

            name.text = "";
            password.text = "abcd-efgh-jkmn";
            card.submit();
            compare(child("hotspotFormError").text, "핫스팟 이름을 입력하세요.");
            verify(name.activeFocus);

            keyClick(Qt.Key_Escape);
            verify(!child("hotspotForm").visible);
            compare(password.text, "", "the field forgets the password");
            tryCompare(child("hotspotSetup"), "activeFocus", true);
        }

        function test_start_sends_the_password_only_in_the_private_payload() {
            ready();
            openForm();
            child("hotspotName").text = "집 핫스팟";
            child("hotspotPassword").text = "my-secret-99";
            keyClick(Qt.Key_Return);
            compare(verb(), "start");
            compare(worker().command.length, 4, "nothing private in the arguments");
            verify(worker().command.join(" ").indexOf("my-secret-99") < 0);
            compare(JSON.parse(worker().environment.MARSHMALLOW_HOTSPOT_PAYLOAD), {name: "집 핫스팟", password: "my-secret-99"});
            compare(child("hotspotStart").text, "켜는 중…");
            verify(!child("hotspotStart").enabled);

            finish({ok: true, value: Object.assign({}, idle, {active: true, saved: true, name: "집 핫스팟",
                disconnects: false, current: "", suggestedPassword: undefined})});
            compare(worker().environment, {}, "the payload is released with the request");
            verify(!child("hotspotForm").visible);
            compare(child("hotspotPassword").text, "");
            compare(child("hotspotSummary").text, "켜짐 · ‘집 핫스팟’");
            verify(child("hotspotJoinHint").visible);
            verify(child("hotspotStop").visible);
            tryCompare(child("hotspotStop"), "activeFocus", true);
        }

        function test_denied_authorization_keeps_the_form_and_does_not_retry() {
            ready();
            openForm();
            mouseClick(child("hotspotStart"));
            compare(verb(), "start");
            const message = "권한이 확인되지 않아 핫스팟을 바꾸지 않았습니다. 인증 창을 닫았거나 권한이 없습니다.";
            finish({ok: false, error: "not-authorized", message: message}, 1);
            verify(child("hotspotForm").visible);
            compare(child("hotspotFormError").text, message);
            compare(child("hotspotPassword").text, "abcd-efgh-jkmn", "the user can try again");
            wait(50);
            compare(worker().running, false, "no automatic retry");
        }

        function test_saved_password_is_read_only_when_asked() {
            ready(Object.assign({}, idle, {saved: true, name: "집 핫스팟", suggestedPassword: undefined}));
            openForm();
            const password = child("hotspotPassword");
            compare(password.text, "");
            compare(password.placeholderText, "저장된 암호 사용");
            compare(worker().running, false);
            mouseClick(child("hotspotPasswordToggle"));
            compare(verb(), "secret");
            finish({ok: true, value: {password: "saved-pass-1"}});
            compare(password.text, "saved-pass-1");
            compare(password.echoMode, TextInput.Normal);

            // Starting with the saved password sends an empty one.
            password.text = "";
            card.submit();
            compare(JSON.parse(worker().environment.MARSHMALLOW_HOTSPOT_PAYLOAD), {name: "집 핫스팟", password: ""});
        }

        function test_stop_while_sharing_and_hide_forgets_the_password() {
            ready(Object.assign({}, idle, {active: true, saved: true, disconnects: false, current: "", suggestedPassword: undefined}));
            verify(!child("hotspotSetup").visible);
            mouseClick(child("hotspotRevealShared"));
            compare(verb(), "secret");
            finish({ok: true, value: {password: "saved-pass-1"}});
            compare(child("hotspotSharedPassword").text, "암호: saved-pass-1");
            mouseClick(child("hotspotStop"));
            compare(verb(), "stop");
            compare(child("hotspotSharedPassword").visible, false, "hidden before stopping");
            finish({ok: true, value: Object.assign({}, idle, {saved: true, suggestedPassword: undefined})});
            compare(child("hotspotSummary").text, "꺼짐");
            verify(child("hotspotMessage").text.indexOf("다시 연결") >= 0);
            verify(child("hotspotSetup").visible);

            // Closing the drawer forgets anything shown.
            card.status = Object.assign({}, card.status, {active: true});
            card.sharedPassword = "saved-pass-1";
            card.active = false;
            compare(card.sharedPassword, "");
        }
    }
}
