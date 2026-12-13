// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "PrinterLogic.js" as Logic

// CUPS printers and this user's pending jobs. The parent shows the card only
// while `available`; it reads the queues only while opened and on screen.
ColumnLayout {
    id: card
    required property var theme
    // The surrounding section is open: check once whether CUPS tools exist.
    property bool probing: false
    // The card itself is open: list and refresh while it stays on screen.
    property bool requested: false
    property bool presentationReady: false
    property var tools: null
    readonly property bool available: tools !== null && tools.available
    readonly property bool presentationActive: requested && available
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property var list: null
    property string message: ""
    property string actionMessage: ""
    // "tools", "list", "cancel" or "manage".
    property string mode: ""
    property bool acceptReply: false
    property bool refreshQueued: false
    // The confirmation is a card-local choice, never a queued command.
    property int confirmId: 0
    property string confirmToken: ""
    readonly property int pollInterval: 5000
    spacing: 8
    Layout.fillWidth: true

    Component.onCompleted: {
        presentationReady = true;
        if (probing) probe();
        if (presentationActive) refresh();
    }
    onProbingChanged: if (presentationReady && probing) probe()
    onPresentationActiveChanged: {
        if (!presentationReady) return;
        if (presentationActive) { refresh(); return; }
        // A closed card owns no job list: nothing from an earlier visit reappears.
        if (mode === "list" || mode === "cancel") acceptReply = false;
        refreshQueued = false;
        list = null;
        message = "";
        actionMessage = "";
        confirmId = 0;
        confirmToken = "";
    }

    function start(nextMode, args) {
        if (request.running) return false;
        mode = nextMode;
        acceptReply = true;
        if (request.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "printers"].concat(args))) return true;
        acceptReply = false;
        return false;
    }
    function probe() {
        if (!probing) return false;
        if (request.running) { refreshQueued = true; return false; }
        return start("tools", ["tools"]);
    }
    function refresh() {
        if (!presentationActive) return false;
        if (request.running) {
            refreshQueued = true;
            return false;
        }
        if (list === null) message = qsTr("확인하는 중…");
        if (start("list", ["list"])) return true;
        message = Logic.listMessage("");
        return false;
    }
    function chooseCancel(job) {
        if (!presentationActive || request.running || !Logic.cancellableJob(list, job.id, job.cancelToken)) return false;
        confirmId = job.id;
        confirmToken = job.cancelToken;
        actionMessage = "";
        return true;
    }
    function keepJob() {
        confirmId = 0;
        confirmToken = "";
    }
    function confirmCancel() {
        if (!presentationActive || request.running) return false;
        const job = Logic.cancellableJob(list, confirmId, confirmToken);
        keepJob();
        if (!job) {
            actionMessage = Logic.cancelMessage("print-job-changed");
            return false;
        }
        actionMessage = qsTr("작업 %1을 취소하는 중…").arg(job.id);
        if (start("cancel", ["cancel", String(job.id), job.cancelToken])) return true;
        actionMessage = Logic.cancelMessage("");
        return false;
    }
    function openManager() {
        if (!presentationActive || request.running) return false;
        actionMessage = qsTr("프린터 관리 도구를 여는 중…");
        if (start("manage", ["manage"])) return true;
        actionMessage = Logic.manageMessage(null);
        return false;
    }
    // Reassigning an identical list would rebuild the rows and drop keyboard focus.
    function showList(next) {
        if (next === null || list === null || JSON.stringify(next) !== JSON.stringify(list)) list = next;
        if (list !== null && confirmId && !Logic.cancellableJob(list, confirmId, confirmToken)) keepJob();
    }

    BridgeProcess {
        id: request
        objectName: "printerRequest"
        timeoutMs: card.mode === "cancel" ? 30000 : 12000
        onFinished: result => {
            const finished = card.mode;
            const accepted = card.acceptReply;
            card.acceptReply = false;
            if (finished === "tools") {
                if (accepted && card.probing) card.tools = result.ok ? Logic.decodeTools(result.value) : null;
            } else if (accepted && card.presentationActive) {
                if (finished === "manage") {
                    card.actionMessage = Logic.manageMessage(result);
                } else if (finished === "cancel") {
                    // A refusal still carries the list as it is now, when it could be read.
                    const next = result.value !== undefined ? Logic.decodeList(result.value) : null;
                    if (next !== null) card.showList(next);
                    card.actionMessage = result.ok && next !== null ? qsTr("인쇄 작업을 취소했습니다.") : Logic.cancelMessage(result.error);
                    refreshButton.forceActiveFocus(Qt.OtherFocusReason);
                } else {
                    const next = result.ok ? Logic.decodeList(result.value) : null;
                    card.showList(next);
                    card.message = next === null ? Logic.listMessage(result.error) : "";
                }
            }
            if (card.refreshQueued) {
                card.refreshQueued = false;
                if (card.presentationActive) card.refresh();
                else if (card.probing && card.tools === null) card.probe();
            }
        }
    }
    Timer {
        id: poll
        objectName: "printerPoll"
        interval: card.pollInterval
        repeat: true
        // Only while open and on screen, and never under a pending confirmation.
        running: card.presentationActive && card.confirmToken === ""
        onTriggered: if (!request.running) card.refresh()
    }

    ToolLabel {
        theme: card.theme
        text: qsTr("CUPS 프린터 상태와 내 인쇄 작업입니다. 열려 있는 동안 몇 초마다 새로 확인합니다.")
    }
    ToolLabel {
        theme: card.theme
        objectName: "printerMessage"
        visible: text !== ""
        text: card.message !== "" ? card.message
            : card.list !== null && !card.list.running ? qsTr("인쇄 서비스(CUPS)가 실행 중이 아닙니다. 인쇄 서비스를 시작한 뒤 다시 확인하세요.")
            : card.list !== null && card.list.printers.length === 0 ? qsTr("추가된 프린터가 없습니다. 프린터 추가·관리에서 추가하세요.")
            : ""
    }
    Repeater {
        model: card.list !== null ? card.list.printers : []
        ColumnLayout {
            id: printerRow
            required property var modelData
            required property int index
            readonly property var status: Logic.printerStatus(printerRow.modelData)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 2
            ToolLabel {
                theme: card.theme
                objectName: "printerName-" + printerRow.index
                heading: true
                wrapMode: Text.WrapAnywhere
                text: (printerRow.modelData.description || printerRow.modelData.name)
                    + (printerRow.modelData.isDefault ? qsTr(" · 기본 프린터") : "")
            }
            ToolLabel {
                theme: card.theme
                visible: text !== ""
                wrapMode: Text.WrapAnywhere
                text: [printerRow.modelData.description ? printerRow.modelData.name : "", printerRow.modelData.location]
                    .filter(part => part !== "").join(" · ")
            }
            ToolLabel {
                theme: card.theme
                objectName: "printerState-" + printerRow.index
                text: printerRow.status.label + (printerRow.status.detail ? " · " + printerRow.status.detail : "")
                color: ["error", "stopped"].includes(printerRow.status.kind) ? card.theme.ink : card.theme.secondary
                font.weight: ["error", "stopped"].includes(printerRow.status.kind) ? Font.DemiBold : Font.Normal
            }
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.list !== null && (card.list.printersTruncated || card.list.skippedPrinters > 0)
        text: card.list !== null && card.list.printersTruncated ? qsTr("프린터가 많아 처음 64개만 표시합니다.")
            : qsTr("이름을 읽을 수 없는 프린터는 표시하지 않습니다.")
    }

    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.list !== null && card.list.running
        text: qsTr("내 인쇄 작업")
    }
    ToolLabel {
        theme: card.theme
        objectName: "printerNoJobs"
        visible: card.list !== null && card.list.running && card.list.jobs.length === 0
        text: qsTr("대기 중인 내 인쇄 작업이 없습니다.")
    }
    Repeater {
        model: card.list !== null ? card.list.jobs : []
        ColumnLayout {
            id: jobRow
            required property var modelData
            required property int index
            readonly property bool confirming: card.confirmId === jobRow.modelData.id && card.confirmToken === jobRow.modelData.cancelToken
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 4
            ToolLabel {
                theme: card.theme
                objectName: "printerJob-" + jobRow.index
                wrapMode: Text.WrapAnywhere
                color: card.theme.ink
                text: Logic.jobSummary(jobRow.modelData)
            }
            TouchButton {
                id: cancelOpener
                objectName: "printerJobCancel-" + jobRow.index
                theme: card.theme
                Layout.fillWidth: true
                visible: jobRow.modelData.cancelToken !== "" && !jobRow.confirming
                enabled: card.presentationActive && !request.running && card.confirmToken === ""
                plain: true
                text: qsTr("작업 취소")
                label: qsTr("작업 %1 취소").arg(jobRow.modelData.id)
                onClicked: if (card.chooseCancel(jobRow.modelData)) Qt.callLater(() => keepButton.forceActiveFocus(Qt.OtherFocusReason))
            }
            ColumnLayout {
                Layout.fillWidth: true
                visible: jobRow.confirming
                spacing: 4
                ToolLabel {
                    theme: card.theme
                    color: card.theme.ink
                    text: qsTr("작업 %1을 취소할까요? 취소한 작업은 되돌릴 수 없습니다.").arg(jobRow.modelData.id)
                }
                TouchButton {
                    id: keepButton
                    objectName: "printerJobKeep-" + jobRow.index
                    theme: card.theme
                    Layout.fillWidth: true
                    text: qsTr("그대로 두기")
                    onClicked: {
                        card.keepJob();
                        Qt.callLater(() => cancelOpener.forceActiveFocus(Qt.OtherFocusReason));
                    }
                    Keys.onEscapePressed: click()
                }
                TouchButton {
                    objectName: "printerJobConfirm-" + jobRow.index
                    theme: card.theme
                    Layout.fillWidth: true
                    enabled: !request.running
                    text: qsTr("작업 취소 확인")
                    label: qsTr("작업 %1 취소 확인").arg(jobRow.modelData.id)
                    onClicked: card.confirmCancel()
                    Keys.onEscapePressed: keepButton.click()
                }
            }
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.list !== null && (card.list.jobsTruncated || card.list.otherJobs > 0 || (!card.list.canCancel && card.list.jobs.length > 0))
        text: card.list === null ? ""
            : [card.list.jobsTruncated ? qsTr("처음 50개 작업만 표시합니다.") : "",
               card.list.otherJobs > 0 ? qsTr("다른 사용자의 작업 %1개는 표시하지 않습니다.").arg(card.list.otherJobs) : "",
               !card.list.canCancel && card.list.jobs.length > 0 ? qsTr("CUPS 취소 도구(cancel)가 없어 작업을 취소할 수 없습니다.") : ""]
                .filter(part => part !== "").join(" ")
    }

    TouchButton {
        id: refreshButton
        objectName: "printerRefresh"
        theme: card.theme
        Layout.fillWidth: true
        plain: true
        enabled: card.presentationActive && !request.running
        text: qsTr("다시 확인")
        label: qsTr("프린터 다시 확인")
        onClicked: card.refresh()
    }
    TouchButton {
        objectName: "printerManage"
        theme: card.theme
        Layout.fillWidth: true
        plain: true
        enabled: card.presentationActive && !request.running
        text: qsTr("프린터 추가·관리")
        Accessible.description: card.tools !== null && card.tools.managerApp
            ? qsTr("설치된 프린터 설정 도구를 엽니다.") : qsTr("이 컴퓨터의 CUPS 웹 관리 화면을 엽니다.")
        onClicked: card.openManager()
    }
    ToolLabel {
        theme: card.theme
        objectName: "printerActionMessage"
        visible: text !== ""
        text: card.actionMessage
        Accessible.role: Accessible.AlertMessage
    }
}
