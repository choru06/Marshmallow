// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 380
    height: 1600
    EverydayTheme { id: sampleTheme }
    QtObject {
        id: appLauncher
        property var launched: []
        function launch(entry, enabled, flavour) { launched = launched.concat([entry.id]); }
    }
    Component {
        id: component
        Shell.AppManagementCard { theme: sampleTheme; width: 360; launcher: appLauncher }
    }
    TestCase {
        name: "AppManagement"
        when: windowShown
        property var card
        readonly property string firefoxRef: "app/org.mozilla.firefox/x86_64/stable"
        readonly property string calculatorRef: "app/org.gnome.Calculator/x86_64/stable"

        function init() {
            failOnWarning(/.*/);
            appLauncher.launched = [];
            card = createTemporaryObject(component, root);
            verify(card !== null);
            card.entries = [{id: "firefox", name: "Firefox"}, {id: "org.gnome.Software", name: "소프트웨어"}];
        }
        function request(name) { return findChild(card, name); }
        function worker(name) { return findChild(request(name), "bridgeWorker"); }
        // `chained`: the card starts its next request as soon as this one ends.
        function reply(name, payload, chained) {
            const process = worker(name);
            verify(process.running, name + " is running");
            const ticket = request(name).serial;
            process.stdout.text = JSON.stringify(payload);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(payload.ok ? 0 : 1, 0);
            if (chained) tryVerify(() => request(name).serial === ticket + 1 && request(name).running);
            else tryCompare(request(name), "running", false);
        }
        function get(name) { return findChild(card, name); }
        function text(name) { return get(name).text; }
        function shown(name) { const item = get(name); return !!item && item.visible; }
        function apps(source) {
            return {ok: true, value: {schemaVersion: 1, skipped: 0, truncated: false,
                updates: {state: "ok", source: source || "cache", count: 2}, apps: [
                {appId: "org.mozilla.firefox", ref: firefoxRef, name: "Firefox", version: "133.0.3", origin: "flathub",
                 installation: "system", installedBytes: 272100000, updateAvailable: true,
                 update: {downloadBytes: 71000000, installedBytes: 275300000}},
                {appId: "org.gnome.Calculator", ref: calculatorRef, name: "계산기", version: "47.1", origin: "flathub",
                 installation: "user", installedBytes: 5900000, updateAvailable: true, update: {downloadBytes: 1200000, installedBytes: null}},
                {appId: "org.example.Managed", ref: "app/org.example.Managed/x86_64/stable", name: "관리 앱", version: null,
                 origin: "local", installation: "other", installedBytes: null, updateAvailable: false, update: null}]}};
        }
        function store(managers) {
            return {ok: true, value: {schemaVersion: 1, preferred: managers.length ? "gnome-software" : null,
                flatpak: {state: "ok", remotes: [], skipped: 0, truncated: false}, managers: managers}};
        }
        readonly property var gnomeSoftware: [{id: "gnome-software", desktopId: "org.gnome.Software.desktop", executable: true, openable: true}]
        function open() {
            card.requested = true;
            tryVerify(() => worker("appListRequest").running);
            reply("appListRequest", apps());
            reply("appStoreRequest", store(gnomeSoftware));
        }

        function test_reads_only_while_shown_and_lists_apps() {
            wait(50);
            verify(!worker("appListRequest").running && !worker("appStoreRequest").running, "nothing is read before opening");
            card.requested = true;
            tryVerify(() => worker("appListRequest").running);
            compare(worker("appListRequest").command, ["marshmallow-daemon", "--helper", "flatpak-apps"]);
            compare(worker("appStoreRequest").command, ["marshmallow-daemon", "--helper", "apps-store-status"]);
            compare(text("appManagementListMessage"), "Flatpak 앱을 확인하는 중…");
            reply("appListRequest", apps());
            reply("appStoreRequest", store(gnomeSoftware));
            compare(text("appManagementSummary"), "Flatpak 앱 3개 · 업데이트 2개");
            verify(text("appManagementUpdates").includes("이미 받아 둔 정보"));
            compare(text("appName-0"), "Firefox");
            compare(text("appDetail-0"), "flathub에서 받음 · 시스템 설치 · 272.1 MB");
            compare(text("appUpdateState-0"), "업데이트 있음 · 내려받기 약 71.0 MB");
            verify(shown("appUpdate-0") && shown("appRemove-0") && shown("appPermissions-0"));
            // A copy in an administrator's own installation is listed but not changed here.
            verify(shown("appFixed-2") && !shown("appUpdate-2") && !shown("appRemove-2") && shown("appPermissions-2"));
            verify(shown("appUpdateAll"));
            compare(text("appUpdateAll"), "모두 업데이트 (2개)");
            for (const name of ["appUpdate-0", "appPermissions-0", "appRemove-0", "appUpdateAll", "appManagementRefresh", "appManagerOpen"]) {
                const button = get(name);
                verify(button.width >= 48 && button.height >= 48, name);
            }
            // No background polling while the card stays open.
            wait(300);
            verify(!worker("appListRequest").running && !worker("appChangeRequest").running);
            // "다시 확인" asks the remotes, once.
            mouseClick(get("appManagementRefresh"));
            tryVerify(() => worker("appListRequest").running);
            compare(worker("appListRequest").command, ["marshmallow-daemon", "--helper", "flatpak-apps", "--online"]);
            reply("appListRequest", apps("network"));
            verify(text("appManagementUpdates").startsWith("방금"));
            // Closing forgets the list; reopening reads the cache again.
            card.requested = false;
            verify(!shown("appManagementSummary"));
            card.requested = true;
            tryVerify(() => worker("appListRequest").running);
            compare(worker("appListRequest").command, ["marshmallow-daemon", "--helper", "flatpak-apps"]);
        }

        function test_opens_the_detected_app_manager() {
            open();
            verify(shown("appManagerOpen") && !shown("appManagerMissing"));
            compare(text("appManagerName"), "새 앱 설치는 소프트웨어에서 할 수 있습니다.");
            get("appManagerOpen").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(appLauncher.launched, ["org.gnome.Software"]);
            verify(text("appManagementMessage").includes("소프트웨어"));
            verify(!worker("appChangeRequest").running, "opening the manager changes nothing");
        }

        function test_updates_one_then_all_with_progress_cancel_and_no_retry() {
            open();
            const update = get("appUpdate-0");
            update.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => worker("appChangeRequest").running);
            compare(worker("appChangeRequest").command, ["marshmallow-daemon", "--helper", "flatpak-update", firefoxRef, "system"]);
            compare(text("appChangeProgress"), "Firefox 업데이트 중…");
            verify(shown("appChangeCancel"));
            tryVerify(() => get("appChangeCancel").activeFocus, 1000, "keyboard focus moves to the cancel button");
            for (const name of ["appUpdate-1", "appRemove-0", "appManagementRefresh"]) verify(!get(name).enabled, name);
            verify(!shown("appUpdateAll"));
            reply("appChangeRequest", {ok: true, value: {schemaVersion: 1, ref: firefoxRef, installation: "system", dataDeleted: false}});
            compare(text("appManagementMessage"), "업데이트를 마쳤습니다.");
            verify(!shown("appChangeCancel"));
            // The list is read again from the cache after the change.
            tryVerify(() => worker("appListRequest").running);
            compare(worker("appListRequest").command, ["marshmallow-daemon", "--helper", "flatpak-apps"]);
            reply("appListRequest", apps());

            // 모두 업데이트: one app after another, with a cancel in the middle.
            mouseClick(get("appUpdateAll"));
            tryVerify(() => worker("appChangeRequest").running);
            compare(worker("appChangeRequest").command[3], firefoxRef);
            compare(text("appChangeProgress"), "Firefox 업데이트 중… (2개 중 1번째)");
            reply("appChangeRequest", {ok: true, value: {schemaVersion: 1, ref: firefoxRef, installation: "system", dataDeleted: false}}, true);
            compare(worker("appChangeRequest").command, ["marshmallow-daemon", "--helper", "flatpak-update", calculatorRef, "user"]);
            compare(text("appChangeProgress"), "계산기 업데이트 중… (2개 중 2번째)");
            mouseClick(get("appChangeCancel"));
            compare(worker("appChangeRequest").sentSignals, [9]);
            compare(text("appChangeProgress"), "업데이트를 취소하는 중…");
            verify(!get("appChangeCancel").enabled);
            const stopped = worker("appChangeRequest");
            stopped.running = false;
            stopped.exited(9, 1);
            tryCompare(request("appChangeRequest"), "running", false);
            verify(text("appManagementMessage").startsWith("업데이트를 취소했습니다."));
            verify(text("appManagementMessage").includes("완료 1개"));
            reply("appListRequest", apps());

            // A failure stops the run: nothing is retried and the rest waits.
            mouseClick(get("appUpdateAll"));
            tryVerify(() => worker("appChangeRequest").running);
            reply("appChangeRequest", {ok: false, error: "flatpak-update-failed", message: "업데이트하지 못했습니다."});
            compare(text("appManagementMessage"), "Firefox 업데이트 실패: 업데이트하지 못했습니다. 남은 1개는 진행하지 않았습니다.");
            wait(100);
            verify(!worker("appChangeRequest").running, "no automatic retry and no next app");
        }

        function test_remove_keeps_data_unless_explicitly_chosen() {
            open();
            const remove = get("appRemove-1");
            remove.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(shown("appRemoveQuestion-1"));
            compare(text("appRemoveQuestion-1"), "계산기(org.gnome.Calculator, 사용자 설치)을(를) 제거할까요?");
            verify(text("appRemoveData-1").includes("~/.var/app/org.gnome.Calculator에 그대로 남습니다"));
            const keep = get("appRemoveKeep-1");
            const data = get("appRemoveDeleteData-1");
            const confirm = get("appRemoveConfirm-1");
            tryVerify(() => keep.activeFocus, 1000, "the safe choice takes focus");
            verify(!data.accent, "data deletion is off by default");
            compare(confirm.text, "앱 제거");
            for (const button of [keep, data, confirm]) verify(button.width >= 48 && button.height >= 48, button.objectName);
            verify(!get("appRemove-0").enabled, "one confirmation at a time");
            keyClick(Qt.Key_Escape);
            verify(!shown("appRemoveQuestion-1"));
            tryVerify(() => get("appRemove-1").activeFocus);
            verify(!worker("appChangeRequest").running, "keeping the app runs nothing");

            // Keyboard only: open, choose to delete data, confirm.
            keyClick(Qt.Key_Space);
            tryVerify(() => get("appRemoveKeep-1").activeFocus);
            get("appRemoveDeleteData-1").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            verify(get("appRemoveDeleteData-1").accent);
            verify(text("appRemoveData-1").includes("되돌릴 수 없습니다"));
            compare(get("appRemoveConfirm-1").text, "앱과 데이터 제거");
            get("appRemoveConfirm-1").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => worker("appChangeRequest").running);
            compare(worker("appChangeRequest").command,
                    ["marshmallow-daemon", "--helper", "flatpak-uninstall", calculatorRef, "user", "--delete-data"]);
            compare(text("appChangeProgress"), "계산기 제거 중…");
            verify(!shown("appChangeCancel"), "a removal is not cancelled half way");
            reply("appChangeRequest", {ok: true, value: {schemaVersion: 1, ref: calculatorRef, installation: "user", dataDeleted: true}});
            compare(text("appManagementMessage"), "계산기을(를) 제거했습니다. 앱 데이터도 삭제했습니다.");
            tryVerify(() => get("appManagementRefresh").activeFocus, 1000, "focus does not vanish with the confirmation");
            reply("appListRequest", apps());

            // The default keeps the data and says where it stays.
            mouseClick(get("appRemove-0"));
            verify(text("appRemoveQuestion-0").includes("시스템 설치"));
            mouseClick(get("appRemoveConfirm-0"));
            tryVerify(() => worker("appChangeRequest").running);
            compare(worker("appChangeRequest").command, ["marshmallow-daemon", "--helper", "flatpak-uninstall", firefoxRef, "system"]);
            verify(text("appChangeProgress") === "Firefox 제거 중…");
            reply("appChangeRequest", {ok: false, error: "flatpak-uninstall-failed", message: "앱을 제거하지 못했습니다."});
            compare(text("appManagementMessage"), "앱을 제거하지 못했습니다.");
            reply("appListRequest", apps());
            mouseClick(get("appRemove-0"));
            mouseClick(get("appRemoveConfirm-0"));
            tryVerify(() => worker("appChangeRequest").running);
            reply("appChangeRequest", {ok: true, value: {schemaVersion: 1, ref: firefoxRef, installation: "system", dataDeleted: false}});
            compare(text("appManagementMessage"), "Firefox을(를) 제거했습니다. 앱 데이터는 ~/.var/app/org.mozilla.firefox에 남아 있습니다.");
        }

        function test_permissions_are_read_only_plain_korean() {
            open();
            mouseClick(get("appPermissions-0"));
            tryVerify(() => worker("appPermissionRequest").running);
            compare(worker("appPermissionRequest").command, ["marshmallow-daemon", "--helper", "flatpak-permissions", "org.mozilla.firefox", "system"]);
            compare(text("appPermissionMessage-0"), "권한을 확인하는 중…");
            reply("appPermissionRequest", {ok: true, value: {schemaVersion: 1, appId: "org.mozilla.firefox", installation: "system",
                filesystems: {host: null, hostSystem: null, home: "rw", homeFolders: 1, otherPaths: 0}, network: true, ipc: false,
                sockets: {x11: false, fallbackX11: false, wayland: true, pulseaudio: true, sessionBus: false, systemBus: false,
                          sshAuth: false, pcsc: false, cups: false, gpgAgent: false, inheritWaylandSocket: false},
                devices: {all: false, gpu: true, input: false, usb: false, kvm: false, shm: false},
                features: {devel: false, multiarch: false, bluetooth: false, canbus: false, perAppDevShm: false},
                dbus: {sessionTalk: 0, sessionOwn: 0, systemTalk: 0, systemOwn: 0}, unknown: 0, highlights: ["home-files"]}});
            compare(text("appPermission-0"), "주의 · 홈 폴더 전체 읽기·쓰기");
            compare(text("appPermission-1"), "· 홈 안의 지정된 폴더 1곳");
            compare(text("appPermission-2"), "· 인터넷과 네트워크 사용");
            verify(!shown("appPermissionMessage-0"));
            compare(get("appPermissions-0").text, "권한 닫기");
            verify(!worker("appChangeRequest").running, "reading permissions changes nothing");
            get("appPermissions-0").forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => !get("appPermission-0"));
            // An administrator's installation is read without a scope.
            mouseClick(get("appPermissions-2"));
            tryVerify(() => worker("appPermissionRequest").running);
            compare(worker("appPermissionRequest").command, ["marshmallow-daemon", "--helper", "flatpak-permissions", "org.example.Managed"]);
            reply("appPermissionRequest", {ok: false, error: "flatpak-failed", message: "Flatpak 정보를 읽지 못했습니다."});
            compare(text("appPermissionMessage-2"), "Flatpak 정보를 읽지 못했습니다.");
        }

        function test_hidden_with_a_reason_without_flatpak() {
            card.requested = true;
            tryVerify(() => worker("appListRequest").running);
            reply("appListRequest", {ok: false, error: "flatpak-missing", message: "Flatpak이 설치되어 있지 않습니다."});
            reply("appStoreRequest", store([]));
            verify(shown("appManagementMissing"));
            verify(text("appManagementMissing").includes("Flatpak이 설치되어 있지 않아"));
            for (const name of ["appManagementSummary", "appManagementUpdates", "appUpdateAll", "appManagerOpen"]) verify(!shown(name), name);
            verify(!get("appName-0"), "no app rows");
            verify(shown("appManagerMissing"));
            verify(!card.openManager());
            compare(appLauncher.launched, []);
        }

        function test_closing_does_not_stop_an_update_and_reports_it_later() {
            open();
            mouseClick(get("appUpdate-1"));
            tryVerify(() => worker("appChangeRequest").running);
            card.requested = false;
            verify(worker("appChangeRequest").running);
            compare(worker("appChangeRequest").sentSignals, [], "closing the settings is not a cancel");
            reply("appChangeRequest", {ok: true, value: {schemaVersion: 1, ref: calculatorRef, installation: "user", dataDeleted: false}});
            verify(!worker("appListRequest").running, "nothing is read while closed");
            card.requested = true;
            compare(text("appManagementMessage"), "업데이트를 마쳤습니다.");
            tryVerify(() => worker("appListRequest").running);
        }
    }
}
