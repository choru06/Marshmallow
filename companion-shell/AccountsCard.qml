// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "design.js" as Design
import "AccountsLogic.js" as Logic

// The signed-in account, read only. The daemon asks AccountsService and
// logind (`--helper accounts`) and lists host tools (`--helper account-tools`)
// only while this card is shown or on 다시 확인. No password field, no user
// creation, deletion or switch here: 암호 변경 and 사용자 관리 open the host's
// own tool through the ordinary app launcher, and that tool authenticates.
Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presented: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    // Desktop entries to find a host tool in, and what opens one.
    property var entries: Array.from(DesktopEntries.applications.values)
    property var launcher: null
    property int generation: 0
    property var snapshot: null
    property var toolRows: null
    property string failure: ""
    property string message: ""
    readonly property bool toolsBusy: toolsRequest.running
    readonly property bool busy: accountsRequest.running || toolsBusy
    readonly property bool unavailable: failure === "accounts-unavailable"
    readonly property var passwordTool: snapshot ? Logic.toolFor("password", toolRows, entries) : null
    readonly property var usersTool: snapshot ? Logic.toolFor("users", toolRows, entries) : null

    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentedChanged: if (ready) resetPresentation()
    // A closed card keeps nothing: the next opening reads again.
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        snapshot = null;
        toolRows = null;
        failure = "";
        message = "";
        if (presented) refresh();
    }
    function refresh() {
        if (!presented || busy) return false;
        accountsRequest.generation = generation;
        toolsRequest.generation = generation;
        failure = "";
        message = "";
        const listed = accountsRequest.start([daemon, "--helper", "accounts"]);
        const tooled = toolsRequest.start([daemon, "--helper", "account-tools"]);
        if (!listed) failure = "start";
        return listed && tooled;
    }
    function openTool(task) {
        const found = task === "password" ? passwordTool : task === "users" ? usersTool : null;
        if (!presented || !found || !launcher || typeof launcher.launch !== "function") return false;
        launcher.launch(found.entry, false, "");
        message = Logic.openedText(task);
        return true;
    }

    BridgeProcess {
        id: accountsRequest
        objectName: "accountsRequest"
        // The daemon gives AccountsService 8 seconds and logind 4, side by side.
        timeoutMs: 15000
        property int generation: -1
        onFinished: result => {
            if (!card.presented) return;
            if (generation !== card.generation) {
                Qt.callLater(card.refresh);
                return;
            }
            const observed = result.ok === true ? Logic.observed(result.value) : null;
            card.snapshot = observed;
            card.failure = observed ? "" : result.ok === true ? "invalid" : String(result.error || "");
            if (!observed) card.message = "";
        }
    }
    BridgeProcess {
        id: toolsRequest
        objectName: "accountToolsRequest"
        timeoutMs: 8000
        property int generation: -1
        onFinished: result => {
            if (!card.presented) return;
            // Whichever earlier read ends last asks again for this opening.
            if (generation !== card.generation) {
                Qt.callLater(card.refresh);
                return;
            }
            card.toolRows = result.ok === true ? Logic.tools(result.value) : null;
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Design.spacing[2]
        spacing: Design.spacing[1]
        ToolLabel {
            objectName: "accountsState"
            theme: card.theme
            visible: text !== ""
            text: card.busy && !card.snapshot ? qsTr("계정 정보를 확인하는 중…")
                : card.failure !== "" ? Logic.failureText(card.failure, "")
                : ""
        }
        ToolLabel {
            objectName: "accountsName"
            theme: card.theme
            heading: true
            visible: !!card.snapshot
            text: card.snapshot?.current ? Logic.displayName(card.snapshot.current)
                : qsTr("현재 계정 정보를 찾지 못했습니다.")
        }
        ToolLabel {
            objectName: "accountsType"
            theme: card.theme
            color: card.theme.ink
            visible: !!card.snapshot?.current
            text: card.snapshot?.current ? qsTr("계정 유형: %1").arg(Logic.typeText(card.snapshot.current)) : ""
        }
        ToolLabel {
            objectName: "accountsLastAdmin"
            theme: card.theme
            color: card.theme.ink
            visible: text !== ""
            text: card.snapshot ? Logic.lastAdminText(card.snapshot.current) : ""
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            objectName: "accountsOthers"
            theme: card.theme
            visible: !!card.snapshot
            text: Logic.othersText(card.snapshot)
        }
        TouchButton {
            objectName: "accountsPassword"
            theme: card.theme
            Layout.fillWidth: true
            visible: !!card.passwordTool
            enabled: card.presented && !!card.launcher
            text: qsTr("암호 변경")
            disabledReason: qsTr("앱 실행 기능을 사용할 수 없습니다.")
            Accessible.description: !enabled ? disabledReason : qsTr("이 기기의 계정 설정 도구를 엽니다. 암호 입력은 그 도구에서 합니다.")
            onClicked: card.openTool("password")
        }
        ToolLabel {
            objectName: "accountsPasswordMissing"
            theme: card.theme
            visible: !!card.snapshot && !card.toolsBusy && text !== ""
            text: card.snapshot && !card.passwordTool ? Logic.missingText("password", card.toolRows, card.entries) : ""
        }
        TouchButton {
            objectName: "accountsUsers"
            theme: card.theme
            Layout.fillWidth: true
            visible: !!card.usersTool
            enabled: card.presented && !!card.launcher
            text: qsTr("사용자 관리")
            disabledReason: qsTr("앱 실행 기능을 사용할 수 없습니다.")
            Accessible.description: !enabled ? disabledReason : qsTr("이 기기의 사용자 관리 도구를 엽니다. 추가·삭제는 그 도구에서 관리자 인증 후 진행합니다.")
            onClicked: card.openTool("users")
        }
        ToolLabel {
            objectName: "accountsUsersMissing"
            theme: card.theme
            visible: !!card.snapshot && !card.toolsBusy && text !== ""
            text: card.snapshot && !card.usersTool ? Logic.missingText("users", card.toolRows, card.entries) : ""
        }
        TouchButton {
            objectName: "accountsRefresh"
            theme: card.theme
            Layout.fillWidth: true
            plain: true
            enabled: card.presented && !card.busy
            text: qsTr("다시 확인")
            label: qsTr("계정 정보 다시 확인")
            onClicked: card.refresh()
        }
        ToolLabel {
            objectName: "accountsMessage"
            theme: card.theme
            visible: text !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
