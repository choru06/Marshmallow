// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 380
    height: 1100
    Shell.Config { id: config }

    // The app launcher's surface: launch(entry, styled, flavour).
    QtObject {
        id: launcher
        property var launched: []
        function launch(entry, enabled, flavour) { launched = launched.concat([entry.id]); }
    }
    readonly property var usersEntry: ({id: "kcm_users", name: "사용자", command: ["/usr/bin/systemsettings", "kcm_users"], runInTerminal: false})
    readonly property var lxqtEntry: ({id: "lxqt-admin-user", name: "사용자와 그룹", command: ["lxqt-admin-user"], runInTerminal: false})

    Component {
        id: accountsComponent
        Shell.AccountsCard { width: 360; theme: config; daemon: "/test/marshmallow-daemon" }
    }
    Component {
        id: keyringComponent
        Shell.KeyringCard { width: 360; theme: config; daemon: "/test/marshmallow-daemon" }
    }

    function findWorker(card, name) { return accounts.findChild(accounts.findChild(card, name), "bridgeWorker"); }
    function reply(process, value) {
        process.stdout.text = JSON.stringify(value);
        process.stdout.streamFinished();
        process.running = false;
        process.exited(value.ok ? 0 : 1, 0);
    }

    readonly property var me: ({uid: 1000, name: "minji", realName: "김민지", icon: null, admin: true, locked: false,
                                current: true, lastAdmin: true, sessions: 1})
    function listing(users, known) {
        const current = users.find(row => row.current);
        return {users: users, currentUser: current ? current.name : null,
                adminCount: users.filter(row => row.admin).length, sessionsKnown: known !== false};
    }
    readonly property var tools: ({tools: [
        {id: "gnome", command: ["gnome-control-center", "user-accounts"], tasks: ["password", "users"], terminal: false, available: false},
        {id: "plasma", command: ["systemsettings", "kcm_users"], tasks: ["password", "users"], terminal: false, available: true},
        {id: "plasma-module", command: ["kcmshell6", "kcm_users"], tasks: ["password", "users"], terminal: false, available: false},
        {id: "lxqt", command: ["lxqt-admin-user"], tasks: ["users"], terminal: false, available: true},
        {id: "passwd", command: ["passwd"], tasks: ["password"], terminal: true, available: true}]})

    TestCase {
        id: accounts
        name: "AccountsCard"
        when: windowShown

        function init() { launcher.launched = []; }
        function open(card, value, toolValue) {
            card.requested = true;
            const people = root.findWorker(card, "accountsRequest");
            const hosts = root.findWorker(card, "accountToolsRequest");
            tryVerify(() => people.running && hosts.running);
            compare(people.command, ["/test/marshmallow-daemon", "--helper", "accounts"]);
            compare(hosts.command, ["/test/marshmallow-daemon", "--helper", "account-tools"]);
            root.reply(hosts, {ok: true, value: toolValue || root.tools});
            root.reply(people, value);
            tryVerify(() => !card.busy);
        }
        function get(card, name) {
            const item = findChild(card, name);
            verify(item !== null, "Missing " + name);
            return item;
        }

        function test_reads_nothing_until_shown() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher});
            wait(30);
            verify(!root.findWorker(card, "accountsRequest").running && !root.findWorker(card, "accountToolsRequest").running);
            card.requested = true;
            tryVerify(() => root.findWorker(card, "accountsRequest").running);
        }

        function test_shows_the_current_account_and_counts_others() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: [root.usersEntry]});
            open(card, {ok: true, value: root.listing([root.me,
                {uid: 1001, name: "guest", realName: "손님", icon: null, admin: false, locked: false, current: false, lastAdmin: false, sessions: 2},
                {uid: 1002, name: "kid", realName: "", icon: null, admin: false, locked: false, current: false, lastAdmin: false, sessions: 0}])});
            compare(get(card, "accountsName").text, "김민지 (minji)");
            compare(get(card, "accountsType").text, "계정 유형: 관리자");
            verify(get(card, "accountsLastAdmin").visible);
            verify(get(card, "accountsLastAdmin").text.startsWith("이 계정은 마지막 관리자입니다"));
            compare(get(card, "accountsOthers").text,
                    "다른 사용자 1명이 로그인해 있습니다. 그 사용자의 계정을 바꾸기 전에 로그아웃하도록 알려 주세요.");
            // Other people are counted, never named.
            for (const label of ["accountsName", "accountsType", "accountsOthers", "accountsLastAdmin", "accountsMessage"])
                verify(get(card, label).text.indexOf("손님") < 0 && get(card, label).text.indexOf("guest") < 0, label);
            verify(!get(card, "accountsState").visible);
        }

        function test_standard_user_and_unknown_sessions() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: []});
            const standard = Object.assign({}, root.me, {admin: false, lastAdmin: false, realName: "", sessions: null});
            const admin = {uid: 1001, name: "admin", realName: "", icon: null, admin: true, locked: false, current: false,
                           lastAdmin: true, sessions: null};
            open(card, {ok: true, value: root.listing([standard, admin], false)});
            compare(get(card, "accountsName").text, "minji");
            compare(get(card, "accountsType").text, "계정 유형: 표준 사용자");
            verify(!get(card, "accountsLastAdmin").visible);
            verify(get(card, "accountsOthers").text.indexOf("확인하지 못했습니다") >= 0);
        }

        function test_buttons_open_the_listed_host_tools_by_desktop_entry() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: [root.lxqtEntry, root.usersEntry]});
            open(card, {ok: true, value: root.listing([root.me])});
            const password = get(card, "accountsPassword");
            const users = get(card, "accountsUsers");
            verify(password.visible && users.visible && password.enabled && users.enabled);
            verify(password.height >= 48 && users.height >= 48);
            verify(!get(card, "accountsPasswordMissing").visible && !get(card, "accountsUsersMissing").visible);
            mouseClick(password);
            compare(launcher.launched, ["kcm_users"]);
            compare(get(card, "accountsMessage").text, "암호 변경 도구를 열었습니다. 암호는 그 도구에서 변경하세요.");
            // Keyboard: Tab reaches 사용자 관리 and Space opens the first listed tool for it.
            password.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Tab);
            tryVerify(() => users.activeFocus);
            keyClick(Qt.Key_Space);
            compare(launcher.launched, ["kcm_users", "kcm_users"]);
            // No password field anywhere in the card.
            verify(!findChild(card, "accountsPasswordField"));
        }

        function test_missing_tools_hide_buttons_with_a_reason() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: []});
            open(card, {ok: true, value: root.listing([root.me])});
            verify(!get(card, "accountsPassword").visible && !get(card, "accountsUsers").visible);
            compare(get(card, "accountsPasswordMissing").text,
                    "암호 변경 창을 여는 도구가 없습니다. 터미널에서 passwd 명령으로 변경할 수 있습니다.");
            compare(get(card, "accountsUsersMissing").text, "사용자 관리 도구를 찾지 못했습니다. 배포판 설정에서 관리하세요.");
            verify(get(card, "accountsPasswordMissing").visible && get(card, "accountsUsersMissing").visible);
            compare(launcher.launched, []);
        }

        function test_without_a_launcher_the_button_explains_itself() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: null, entries: [root.usersEntry]});
            open(card, {ok: true, value: root.listing([root.me])});
            const password = get(card, "accountsPassword");
            verify(password.visible && !password.enabled);
            compare(password.Accessible.description, "앱 실행 기능을 사용할 수 없습니다.");
        }

        function test_hidden_with_a_reason_when_accounts_service_is_missing() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: [root.usersEntry]});
            open(card, {ok: false, error: "accounts-unavailable", message: "계정 서비스(AccountsService)가 실행 중이 아닙니다.",
                        value: {activatable: true}});
            verify(card.unavailable);
            compare(get(card, "accountsState").text, "계정 서비스(AccountsService)가 없어 계정 정보를 표시할 수 없습니다.");
            for (const name of ["accountsName", "accountsType", "accountsOthers", "accountsPassword", "accountsUsers",
                                "accountsPasswordMissing", "accountsUsersMissing"])
                verify(!get(card, name).visible, name);
            const again = get(card, "accountsRefresh");
            verify(again.visible && again.enabled && again.height >= 48);
            mouseClick(again);
            tryVerify(() => root.findWorker(card, "accountsRequest").running);
        }

        function test_closing_retires_the_reading() {
            const card = createTemporaryObject(accountsComponent, root, {launcher: launcher, entries: [root.usersEntry]});
            open(card, {ok: true, value: root.listing([root.me])});
            card.requested = false;
            compare(card.snapshot, null);
            verify(!get(card, "accountsName").visible);
            card.requested = true;
            const people = root.findWorker(card, "accountsRequest");
            tryVerify(() => people.running);
            // A reply for an earlier opening never shows after the card closed.
            card.requested = false;
            root.reply(people, {ok: true, value: root.listing([root.me])});
            root.reply(root.findWorker(card, "accountToolsRequest"), {ok: true, value: root.tools});
            wait(30);
            compare(card.snapshot, null);
        }
    }

    function collection(id, label, locked, isDefault) {
        return {id: id, label: label, locked: locked, default: isDefault};
    }
    function keyringStatus(rows) {
        const chosen = rows.find(row => row.default);
        return {state: !chosen ? "no-default" : chosen.locked ? "locked" : "unlocked",
                default: chosen ? chosen.id : null, collections: rows};
    }

    TestCase {
        name: "KeyringCard"
        when: windowShown

        function get(card, name) {
            const item = findChild(card, name);
            verify(item !== null, "Missing " + name);
            return item;
        }
        function request(card) { return findChild(findChild(card, "keyringRequest"), "bridgeWorker"); }
        function open(card, value) {
            card.requested = true;
            tryVerify(() => request(card).running);
            compare(request(card).command, ["/test/marshmallow-daemon", "--helper", "keyring-status"]);
            root.reply(request(card), value);
            tryVerify(() => !card.busy);
        }

        function test_reads_only_when_shown_and_lists_states() {
            const card = createTemporaryObject(keyringComponent, root);
            wait(30);
            verify(!request(card).running, "nothing is asked while closed");
            open(card, {ok: true, value: root.keyringStatus([root.collection("login", "로그인", false, true),
                                                              root.collection("work", "업무", true, false)])});
            compare(get(card, "keyringSummary").text, "기본 키 저장소: 열림");
            compare(get(card, "keyringName-0").text, "로그인 · 기본");
            compare(get(card, "keyringState-0").text, "열림");
            compare(get(card, "keyringName-1").text, "업무");
            compare(get(card, "keyringState-1").text, "잠김");
            verify(get(card, "keyringLock-0").visible);
            verify(!get(card, "keyringLock-1").visible, "a locked collection offers no unlock and no lock");
            verify(get(card, "keyringLock-0").height >= 48);
            verify(!findChild(card, "keyringUnlock-1"));
        }

        function test_lock_needs_confirmation_and_shows_the_state_read_back() {
            const card = createTemporaryObject(keyringComponent, root);
            open(card, {ok: true, value: root.keyringStatus([root.collection("login", "로그인", false, true)])});
            const lock = get(card, "keyringLock-0");
            mouseClick(lock);
            const keep = get(card, "keyringKeep-0");
            const confirm = get(card, "keyringConfirm-0");
            tryVerify(() => keep.visible && confirm.visible && keep.activeFocus);
            verify(!lock.visible);
            verify(!request(card).running, "choosing asks nothing yet");
            verify(get(card, "keyringConfirmText-0").text.indexOf("‘로그인’ 키 저장소를 잠글까요?") === 0);
            mouseClick(confirm);
            tryVerify(() => request(card).running);
            compare(request(card).command, ["/test/marshmallow-daemon", "--helper", "keyring-lock", "login", "--confirm"]);
            compare(get(card, "keyringMessage").text, "잠그는 중…");
            root.reply(request(card), {ok: true, value: root.keyringStatus([root.collection("login", "로그인", true, true)])});
            tryVerify(() => !card.busy);
            compare(get(card, "keyringSummary").text, "기본 키 저장소: 잠김");
            compare(get(card, "keyringState-0").text, "잠김");
            compare(get(card, "keyringMessage").text, "‘로그인’ 키 저장소를 잠갔습니다. 다시 열 때는 키 저장소가 직접 암호를 묻습니다.");
            verify(!get(card, "keyringLock-0").visible);
            tryVerify(() => get(card, "keyringRefresh").activeFocus);
        }

        function test_keyboard_escape_keeps_the_collection_open() {
            const card = createTemporaryObject(keyringComponent, root);
            open(card, {ok: true, value: root.keyringStatus([root.collection("login", "로그인", false, true)])});
            const lock = get(card, "keyringLock-0");
            lock.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => get(card, "keyringKeep-0").activeFocus);
            keyClick(Qt.Key_Tab);
            tryVerify(() => get(card, "keyringConfirm-0").activeFocus);
            keyClick(Qt.Key_Escape);
            tryVerify(() => lock.visible && lock.activeFocus);
            compare(card.confirmId, "");
            verify(!request(card).running, "Escape never locks");
        }

        function test_refusal_shows_its_reason_and_the_current_state() {
            const card = createTemporaryObject(keyringComponent, root);
            open(card, {ok: true, value: root.keyringStatus([root.collection("login", "로그인", false, true)])});
            mouseClick(get(card, "keyringLock-0"));
            mouseClick(get(card, "keyringConfirm-0"));
            tryVerify(() => request(card).running);
            root.reply(request(card), {ok: false, error: "keyring-lock-prompt",
                message: "키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요."});
            tryVerify(() => !card.busy);
            compare(get(card, "keyringMessage").text, "키 저장소가 잠그기 전에 확인을 요구합니다. 키 저장소 앱에서 잠그세요.");
            compare(card.snapshot, null, "without a fresh reading nothing old is shown as current");
            mouseClick(get(card, "keyringRefresh"));
            tryVerify(() => request(card).running);
            compare(request(card).command, ["/test/marshmallow-daemon", "--helper", "keyring-status"]);
            root.reply(request(card), {ok: true, value: root.keyringStatus([root.collection("login", "로그인", false, true)])});
            tryVerify(() => !card.busy);
            mouseClick(get(card, "keyringLock-0"));
            mouseClick(get(card, "keyringConfirm-0"));
            tryVerify(() => request(card).running);
            root.reply(request(card), {ok: false, error: "keyring-lock-failed", message: "키 저장소를 잠그지 못했습니다. 키 저장소 앱에서 확인하세요.",
                value: root.keyringStatus([root.collection("login", "로그인", false, true)])});
            tryVerify(() => !card.busy);
            compare(get(card, "keyringState-0").text, "열림", "the refusal's own reading is shown");
            compare(get(card, "keyringMessage").text, "키 저장소를 잠그지 못했습니다. 키 저장소 앱에서 확인하세요.");
        }

        function test_hidden_with_a_reason_when_secret_service_is_missing() {
            const card = createTemporaryObject(keyringComponent, root);
            open(card, {ok: true, value: {state: "absent", default: null, collections: [], activatable: false}});
            compare(get(card, "keyringSummary").text, "키 저장소 서비스(Secret Service)가 없어 상태를 표시할 수 없습니다.");
            verify(!findChild(card, "keyringRow-0"));
            verify(get(card, "keyringRefresh").visible);
        }
    }
}
