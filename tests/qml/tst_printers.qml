// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "../../companion-shell" as Shell

Item {
    id: root
    width: 360
    height: 900
    Shell.Config { id: config }
    Component {
        id: cardComponent
        Shell.PrinterCard { width: 340; theme: config; pollInterval: 600000 }
    }
    readonly property string token: "0a".repeat(32)
    readonly property var listing: ({scheduler: "running", printersTruncated: false, skippedPrinters: 0,
        jobsTruncated: false, otherJobs: 2, canCancel: true,
        printers: [
            {name: "Office_Laser", description: "사무실 프린터", location: "2층", state: "idle", message: "",
             reasons: [], isDefault: true},
            {name: "Broken", description: "", location: "", state: "stopped", message: "Paused",
             reasons: ["paused"], isDefault: false},
            {name: "프린터-한글", description: "", location: "", state: "idle", message: "",
             reasons: ["media-jam-error", "toner-low-warning"], isDefault: false}],
        jobs: [{id: 12, printer: "Office_Laser", size: 2048000, submitted: {month: 12, day: 13, hour: 9, minute: 5},
                cancelToken: "0a".repeat(32)}]})

    TestCase {
        name: "Printers"
        when: windowShown

        function worker(card) { return findChild(findChild(card, "printerRequest"), "bridgeWorker"); }
        function reply(card, value) {
            const process = worker(card);
            process.stdout.text = JSON.stringify(value);
            process.stdout.streamFinished();
            process.running = false;
            process.exited(value.ok ? 0 : 1, 0);
        }
        function open(card, tools) {
            card.probing = true;
            tryVerify(() => worker(card).running);
            compare(worker(card).command.slice(-2), ["printers", "tools"]);
            reply(card, {ok: true, value: tools || {available: true, canCancel: true, managerApp: false}});
            tryVerify(() => !findChild(card, "printerRequest").running);
        }

        function test_hidden_without_cups_tools_and_reads_nothing() {
            const card = createTemporaryObject(cardComponent, root);
            verify(!worker(card).running);
            open(card, {available: false, canCancel: false, managerApp: false});
            verify(!card.available);
            card.requested = true;
            wait(50);
            verify(!worker(card).running && !card.presentationActive);
            verify(!findChild(card, "printerPoll").running);
        }

        function test_lists_states_default_and_only_own_jobs() {
            const card = createTemporaryObject(cardComponent, root);
            open(card);
            verify(card.available);
            verify(!worker(card).running, "a probe alone never lists queues");
            card.requested = true;
            tryVerify(() => worker(card).running);
            compare(worker(card).command.slice(-2), ["printers", "list"]);
            reply(card, {ok: true, value: listing});
            tryVerify(() => card.list !== null);
            compare(findChild(card, "printerName-0").text, "사무실 프린터 · 기본 프린터");
            compare(findChild(card, "printerState-0").text, "대기");
            compare(findChild(card, "printerState-1").text, "중지됨 · 일시 중지됨 · Paused");
            compare(findChild(card, "printerState-2").text, "오류 · 용지 걸림 · 토너 부족");
            compare(findChild(card, "printerJob-0").text, "작업 12 · Office_Laser · 2MB · 12월 13일 09:05");
            verify(!findChild(card, "printerNoJobs").visible);
            const cancel = findChild(card, "printerJobCancel-0");
            verify(cancel.visible && cancel.width >= 48 && cancel.height >= 48);
            // Polling only while open and shown; closing drops the list.
            verify(findChild(card, "printerPoll").running);
            card.requested = false;
            verify(card.list === null && !findChild(card, "printerPoll").running);
        }

        function laidOutBelow(card, upper, lower) {
            return lower.mapToItem(card, 0, 0).y >= upper.mapToItem(card, 0, 0).y + upper.height;
        }

        function test_cancel_needs_a_confirmation_and_the_same_row() {
            const card = createTemporaryObject(cardComponent, root);
            open(card);
            card.requested = true;
            tryVerify(() => worker(card).running);
            reply(card, {ok: true, value: listing});
            tryVerify(() => findChild(card, "printerJobCancel-0") !== null);
            const opener = findChild(card, "printerJobCancel-0");
            opener.forceActiveFocus(Qt.TabFocusReason);
            keyClick(Qt.Key_Return);
            tryVerify(() => findChild(card, "printerJobKeep-0").activeFocus);
            compare(card.confirmId, 12);
            verify(!findChild(card, "printerPoll").running, "no refresh under a pending confirmation");
            verify(!worker(card).running, "choosing is not cancelling");
            keyClick(Qt.Key_Escape);
            compare(card.confirmToken, "");
            tryVerify(() => opener.activeFocus);
            // A token from another row, or a list that changed, is never sent.
            verify(!card.chooseCancel({id: 12, cancelToken: "ff".repeat(32)}));
            verify(!card.chooseCancel({id: 41, cancelToken: root.token}));
            verify(card.chooseCancel(card.list.jobs[0]));
            const confirm = findChild(card, "printerJobConfirm-0");
            // The click must land on the laid-out button, not where the layout last left it.
            tryVerify(() => confirm.visible && laidOutBelow(card, findChild(card, "printerJobKeep-0"), confirm)
                && laidOutBelow(card, confirm, findChild(card, "printerRefresh")));
            verify(confirm.height >= 48);
            mouseClick(confirm);
            tryVerify(() => worker(card).running);
            compare(worker(card).command.slice(-4), ["printers", "cancel", "12", root.token]);
            const after = JSON.parse(JSON.stringify(listing));
            after.jobs = [];
            reply(card, {ok: true, value: after});
            tryVerify(() => card.actionMessage === "인쇄 작업을 취소했습니다.");
            verify(findChild(card, "printerNoJobs").visible);
            tryVerify(() => findChild(card, "printerRefresh").activeFocus);
            // A refusal with the current list shows it and says why.
            verify(card.refresh());
            reply(card, {ok: true, value: listing});
            tryVerify(() => card.list.jobs.length === 1);
            verify(card.chooseCancel(card.list.jobs[0]));
            verify(card.confirmCancel());
            reply(card, {ok: false, error: "print-job-changed", value: after});
            tryVerify(() => card.actionMessage.includes("바뀌었습니다"));
            compare(card.list.jobs.length, 0);
        }

        function test_bad_replies_and_manager() {
            const card = createTemporaryObject(cardComponent, root);
            open(card);
            card.requested = true;
            tryVerify(() => worker(card).running);
            const bad = JSON.parse(JSON.stringify(listing));
            bad.jobs[0].cancelToken = "not-a-token";
            reply(card, {ok: true, value: bad});
            tryVerify(() => !findChild(card, "printerRequest").running);
            verify(card.list === null);
            compare(findChild(card, "printerMessage").text, "프린터 상태를 확인하지 못했습니다. 다시 확인하세요.");
            verify(card.refresh());
            reply(card, {ok: true, value: {scheduler: "stopped", printers: [], printersTruncated: false, skippedPrinters: 0,
                jobs: [], jobsTruncated: false, otherJobs: 0, canCancel: true}});
            tryVerify(() => card.list !== null);
            verify(findChild(card, "printerMessage").text.includes("실행 중이 아닙니다"));
            const manage = findChild(card, "printerManage");
            tryVerify(() => laidOutBelow(card, findChild(card, "printerMessage"), manage)
                && laidOutBelow(card, findChild(card, "printerRefresh"), manage));
            verify(manage.enabled && manage.height >= 48);
            mouseClick(manage);
            tryVerify(() => worker(card).running);
            compare(worker(card).command.slice(-2), ["printers", "manage"]);
            reply(card, {ok: false, error: "printer-manager-unavailable"});
            tryVerify(() => card.actionMessage.includes("설치하세요"));
        }
    }
}
