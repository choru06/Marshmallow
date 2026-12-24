// SPDX-License-Identifier: MIT
// Staged by test_file_backup_schedule.py with the daemon's actual stdout.
// Only the Quickshell Process transport and the shell environment are doubles.
import QtQuick
import QtTest
import "shell" as Shell
import "Receipt.js" as Receipt

Item {
    width: 320
    height: 480
    Shell.Config { id: config }
    Shell.FileBackupCard {
        id: card
        width: parent.width
        theme: config
        requested: true
    }
    TestCase {
        name: "BackupSchedule"
        when: windowShown

        function test_receipt() {
            const request = findChild(card, "fileBackupRequest");
            tryVerify(() => request.running);
            const worker = findChild(request, "bridgeWorker");
            compare(worker.command, ["marshmallow-daemon", "--helper", "file-backup-status"]);
            worker.stdout.text = Receipt.raw;
            worker.stdout.streamFinished();
            worker.running = false;
            worker.exited(0, 0);
            tryVerify(() => !request.running);
            const label = name => findChild(card, "fileBackup" + name);
            const state = {scheduled: "매주 예약됨", disabled: "백업 예약 꺼짐",
                "reload-needed": "백업 예약 다시 불러오기 필요",
                "unit-override": "백업 예약 확인 불가", unknown: "백업 예약 확인 불가"};
            compare(label("State").text, state[Receipt.expected]);
            compare(label("NextTrigger").visible, Receipt.expected === "scheduled");
            // The daemon emits UTC. In Asia/Seoul the previous success crosses midnight.
            compare(label("NextTrigger").text, Receipt.expected === "scheduled"
                    ? "다음 실행: 2099-03-02 10:02" : "");
            function checkHistory() {
                const prior = Receipt.scope === "prior";
                const detail = prior ? "이전 기록만 있습니다. 현재 설정으로 다시 백업하세요."
                    : Receipt.result === "partial" ? "최근 백업이 불완전합니다. 파일을 확인한 뒤 다시 백업하세요."
                    : Receipt.result === "failure" ? "최근 백업에 실패했습니다." : "";
                verify(label("LastSuccess").visible);
                compare(label("LastSuccess").text, "현재 설정의 마지막 성공: " +
                        (prior ? "확인 불가" : Receipt.hasSuccess ? "2025-12-06 01:10" : "기록 없음"));
                compare(label("LastResult").visible, detail !== "");
                compare(label("LastResult").text, detail);
            }
            checkHistory();

            // Pause the real receipt before its deadline. No helper polling
            // on return, and disabled or unknown must never become scheduled.
            const serial = request.serial;
            card.sessionActive = false;
            verify(!label("Expiry").running && !label("Refresh").enabled);
            for (const item of ["NextTrigger", "LastSuccess", "LastResult"]) {
                verify(!label(item).visible);
                compare(label(item).text, "");
            }
            card.sessionActive = true;
            wait(0);
            compare(request.serial, serial);
            compare(label("State").text, state[Receipt.expected]);
            compare(label("Expiry").running, Receipt.expected === "scheduled");
            compare(label("NextTrigger").visible, Receipt.expected === "scheduled");
            checkHistory();
        }
    }
}
