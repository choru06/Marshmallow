// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SystemUpdatesLogic.js" as Logic

// Operating-system and firmware update status, read only. The daemon asks
// PackageKit and fwupd for what they already know: no package list or
// firmware metadata refresh, download or install starts here. It reads only
// while this card is shown. Marshmallow's own bundle updates are separate.
Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property int generation: 0
    property var status: null
    property var checkedAt: null
    property string message: ""
    readonly property bool busy: request.running
    // Desktop entries to look for an update tool in, and what opens one.
    property var entries: Array.from(DesktopEntries.applications.values)
    property var launcher: null
    readonly property var tool: Logic.updateTool(entries)
    readonly property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"

    function start() {
        if (!presentationActive || busy) return false;
        request.generation = generation;
        message = qsTr("확인하는 중…");
        if (request.start([daemon, "--helper", "system-updates"])) return true;
        message = qsTr("요청을 시작하지 못했습니다. 다시 확인하세요.");
        return false;
    }
    function openTool() {
        const entry = tool;
        if (!presentationActive || !entry || !launcher || typeof launcher.launch !== "function") return false;
        launcher.launch(entry, false, "");
        message = qsTr("%1을(를) 열었습니다. 설치는 그 도구에서 진행하세요.").arg(Logic.toolName(entry) || qsTr("업데이트 도구"));
        return true;
    }
    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentationActiveChanged: if (ready) resetPresentation()
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        status = null;
        checkedAt = null;
        message = "";
        if (presentationActive && !busy) start();
    }
    BridgeProcess {
        id: request
        objectName: "systemUpdatesRequest"
        // The daemon gives each service 8 seconds, side by side.
        timeoutMs: 20000
        property int generation: -1
        onFinished: result => {
            if (!card.presentationActive) return;
            if (generation !== card.generation) {
                Qt.callLater(card.start);
                return;
            }
            const observed = result.ok ? Logic.validStatus(result.value) : null;
            card.status = observed;
            card.checkedAt = observed ? new Date() : null;
            card.message = observed ? ""
                : result.message || qsTr("업데이트 상태를 확인하지 못했습니다. 다시 확인하세요.");
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            heading: true
            text: qsTr("운영체제와 펌웨어")
        }
        ToolLabel {
            objectName: "systemUpdatesPackages"
            theme: card.theme
            color: card.theme.ink
            text: Logic.packageText(card.status ? card.status.packages : null)
        }
        ToolLabel {
            objectName: "systemUpdatesRefreshed"
            theme: card.theme
            visible: text !== ""
            text: Logic.refreshedText(card.status ? card.status.packages : null)
        }
        ToolLabel {
            objectName: "systemUpdatesFirmware"
            theme: card.theme
            color: card.theme.ink
            text: Logic.firmwareText(card.status ? card.status.firmware : null)
        }
        ToolLabel {
            objectName: "systemUpdatesReboot"
            theme: card.theme
            visible: text !== ""
            text: Logic.rebootText(card.status ? card.status.firmware : null)
        }
        ToolLabel {
            objectName: "systemUpdatesChecked"
            theme: card.theme
            visible: text !== ""
            text: Logic.checkedText(card.checkedAt)
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("여기서는 상태만 확인합니다. 설치와 재시작은 배포판의 업데이트 도구에서 진행하세요. 마시멜로 셸 자체의 업데이트는 별도입니다.")
        }
        ToolLabel {
            objectName: "systemUpdatesNoTool"
            theme: card.theme
            visible: !card.tool
            text: Logic.toolText(null)
        }
        TouchButton {
            objectName: "systemUpdatesOpenTool"
            theme: card.theme
            Layout.fillWidth: true
            visible: !!card.tool
            text: Logic.toolText(card.tool)
            enabled: card.presentationActive && !!card.launcher
            disabledReason: qsTr("업데이트 도구를 열 수 없습니다.")
            onClicked: card.openTool()
        }
        TouchButton {
            objectName: "systemUpdatesRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("다시 확인")
            enabled: card.presentationActive && !card.busy
            onClicked: card.start()
        }
        ToolLabel {
            objectName: "systemUpdatesMessage"
            theme: card.theme
            visible: card.message !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
