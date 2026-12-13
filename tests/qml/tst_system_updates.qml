// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 360
    height: 900
    EverydayTheme { id: sampleTheme }
    QtObject {
        id: appLauncher
        property var launched: []
        function launch(entry, enabled, flavour) { launched = launched.concat([entry.id]); }
    }
    Component {
        id: component
        Shell.SystemUpdatesCard { theme: sampleTheme; width: 320; launcher: appLauncher }
    }
    TestCase {
        name: "SystemUpdates"
        when: windowShown
        property var card
        property var worker
        property var request
        function init() {
            failOnWarning(/.*/);
            appLauncher.launched = [];
            card = createTemporaryObject(component, root);
            verify(card !== null);
            card.entries = [{id: "firefox", name: "Firefox"}, {id: "org.kde.discover", name: "Discover"},
                            {id: "org.gnome.Software", name: "소프트웨어"}];
            request = findChild(card, "systemUpdatesRequest");
            worker = findChild(request, "bridgeWorker");
        }
        function reply(payload) {
            worker.stdout.text = JSON.stringify(payload);
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryCompare(request, "running", false);
        }
        function text(name) { return findChild(card, name).text; }
        function shown(name) { return findChild(card, name).visible; }

        function test_reads_only_while_shown_and_reports_counts() {
            wait(50);
            verify(!worker.running, "nothing is read before the card is opened");
            card.requested = true;
            tryVerify(() => worker.running);
            compare(worker.command, ["marshmallow-daemon", "--helper", "system-updates"]);
            compare(text("systemUpdatesMessage"), "확인하는 중…");
            reply({ok: true, value: {packages: {state: "ok", count: 12, security: 3, refreshedAgo: 7200},
                                     firmware: {state: "ok", count: 1, rebootPending: true}}});
            compare(text("systemUpdatesPackages"), "시스템 업데이트 12개(보안 3개)");
            compare(text("systemUpdatesRefreshed"), "패키지 목록 갱신: 2시간 전");
            compare(text("systemUpdatesFirmware"), "펌웨어 업데이트 1개");
            verify(shown("systemUpdatesReboot"));
            verify(/^확인 시각 \d\d:\d\d$/.test(text("systemUpdatesChecked")));
            verify(!shown("systemUpdatesMessage"));
            // No background polling while the card stays open.
            wait(300);
            verify(!worker.running);
            // Closing and reopening reads again, once.
            card.requested = false;
            compare(text("systemUpdatesPackages"), "시스템 업데이트: 확인되지 않음");
            card.requested = true;
            tryVerify(() => worker.running);
            reply({ok: true, value: {packages: {state: "absent"}, firmware: {state: "ok", count: 0, rebootPending: false}}});
            verify(text("systemUpdatesPackages").includes("PackageKit이 없어"));
            verify(!shown("systemUpdatesRefreshed"));
            compare(text("systemUpdatesFirmware"), "펌웨어 업데이트 없음");
            verify(!shown("systemUpdatesReboot"));
        }

        function test_unexpected_reply_or_failed_helper_is_not_shown_as_status() {
            card.requested = true;
            tryVerify(() => worker.running);
            reply({ok: true, value: {packages: {state: "ok", count: 2, security: 5, refreshedAgo: null},
                                     firmware: {state: "ok", count: 0, rebootPending: false}}});
            compare(text("systemUpdatesPackages"), "시스템 업데이트: 확인되지 않음");
            verify(!shown("systemUpdatesChecked"));
            verify(shown("systemUpdatesMessage"));
            const refresh = findChild(card, "systemUpdatesRefresh");
            verify(refresh.enabled);
            mouseClick(refresh);
            tryVerify(() => worker.running);
            reply({ok: false, error: "system-updates-failed", message: "업데이트 상태를 확인하지 못했습니다. 다시 시도하세요."});
            compare(text("systemUpdatesMessage"), "업데이트 상태를 확인하지 못했습니다. 다시 시도하세요.");
        }

        function test_opens_the_installed_update_tool_with_touch_and_keyboard() {
            card.requested = true;
            tryVerify(() => worker.running);
            reply({ok: true, value: {packages: {state: "ok", count: 0, security: 0, refreshedAgo: 30},
                                     firmware: {state: "absent"}}});
            const open = findChild(card, "systemUpdatesOpenTool");
            const refresh = findChild(card, "systemUpdatesRefresh");
            for (const button of [open, refresh])
                verify(button.width >= 48 && button.height >= 48, button.objectName);
            verify(open.visible);
            compare(open.text, "소프트웨어 열기");
            verify(!shown("systemUpdatesNoTool"));
            mouseClick(open);
            compare(appLauncher.launched, ["org.gnome.Software"]);
            verify(text("systemUpdatesMessage").includes("소프트웨어"));
            verify(!worker.running, "opening the tool installs or reads nothing");
            open.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            compare(appLauncher.launched, ["org.gnome.Software", "org.gnome.Software"]);
            refresh.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Space);
            tryVerify(() => worker.running);
            reply({ok: true, value: {packages: {state: "timeout"}, firmware: {state: "failed"}}});
            verify(text("systemUpdatesPackages").includes("제때 응답하지"));
        }

        function test_says_when_no_update_tool_is_installed() {
            card.entries = [{id: "firefox", name: "Firefox"}, {id: "update-manager", name: "숨김", noDisplay: true}];
            verify(!shown("systemUpdatesOpenTool"));
            verify(shown("systemUpdatesNoTool"));
            verify(text("systemUpdatesNoTool").includes("찾지 못했습니다"));
            verify(!findChild(card, "systemUpdatesOpenTool").visible);
            verify(!card.openTool());
            compare(appLauncher.launched, []);
        }
    }
}
