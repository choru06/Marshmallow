// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "VpnImportLogic.js" as Logic

// Import one OpenVPN or WireGuard file into NetworkManager from the VPN card.
// The daemon asks for the file (`--helper vpn-pick-file`, the XDG portal or
// Zenity) and imports it with nmcli (`--helper vpn-import`): the new profile
// stays off, and its secrets are asked by the session's agent at the first
// connect. Profiles are not edited here.
ColumnLayout {
    id: row
    objectName: "vpnImport"
    required property var theme
    // The card's place is showing: the standalone daemon reads VPN profiles.
    property bool active: false
    // The card's saved profiles, to find the new one once NetworkManager lists it.
    property var profiles: []
    readonly property bool hasProfiles: Array.isArray(profiles) && profiles.length > 0
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    // Whether nmcli is installed: null until the daemon says.
    property var nmcli: null
    readonly property bool available: active && daemon !== "" && nmcli === true
    // "check", "pick" or "import" while a request runs.
    property string pending: ""
    readonly property bool busy: pending !== ""
    // A .conf file waiting for its type.
    property string chosenPath: ""
    readonly property string chosenName: Logic.fileName(chosenPath)
    readonly property bool wireguardNameOk: Logic.wireguardName(chosenName)
    property string importPath: ""
    property string message: ""
    property bool messageIsAlert: false
    // The imported profile, until the card's list shows it.
    property string waitingUuid: ""
    property var lastImport: null
    signal profileReady(string uuid)
    Layout.fillWidth: true
    spacing: 6
    visible: available

    // Initial properties can arrive in any order (active before daemon), so
    // nothing is asked until the row is complete.
    property bool completed: false
    onActiveChanged: {
        if (!completed) return;
        if (active) check();
        else reset();
    }
    Component.onCompleted: {
        completed = true;
        if (active) check();
    }
    onProfilesChanged: findImported()

    function reset() {
        chosenPath = "";
        message = "";
        messageIsAlert = false;
        waitingUuid = "";
        settle.stop();
    }
    function run(kind, command, timeoutMs) {
        if (busy || !command) return false;
        request.timeoutMs = timeoutMs;
        pending = kind;
        if (request.start(command)) return true;
        pending = "";
        return false;
    }
    function check() {
        return run("check", Logic.checkCommand(daemon), 15000);
    }
    function pick() {
        if (!available || busy) return false;
        chosenPath = "";
        message = "";
        messageIsAlert = false;
        waitingUuid = "";
        // The portal waits up to 90 s and Zenity up to 100 s for the user.
        if (run("pick", Logic.pickCommand(daemon), 130000)) return true;
        fail("picker-failed");
        return false;
    }
    function choose(kind) {
        if (busy || chosenPath === "" || !Logic.kindAccepts(kind, chosenPath)) return false;
        const path = chosenPath;
        chosenPath = "";
        return importFile(kind, path);
    }
    function cancelChoice() {
        if (chosenPath === "") return;
        chosenPath = "";
        if (pickButton.visible) pickButton.forceActiveFocus();
    }
    function importFile(kind, path) {
        const command = Logic.importCommand(daemon, kind, path);
        if (!command) { fail("import-path"); return false; }
        importPath = path;
        // nmcli import (20 s), autoconnect off (8 s) and a stop (20 s) at most.
        if (run("import", command, 70000)) return true;
        fail("import-failed");
        return false;
    }
    function fail(code) {
        message = Logic.errorMessage(code);
        messageIsAlert = true;
    }
    function finish(result) {
        const kind = pending;
        pending = "";
        if (kind === "check") {
            nmcli = Logic.decodeCheck(result);
            return;
        }
        if (kind === "pick") {
            const picked = Logic.decodePick(result);
            // A file chosen after the card closed is not imported unseen.
            if (!active || picked.cancelled) {
                if (active && pickButton.visible) pickButton.forceActiveFocus();
                return;
            }
            if (picked.error) { fail(picked.error); return; }
            const inferred = Logic.inferKind(picked.path);
            if (inferred === null) { fail("unsupported-file"); return; }
            if (inferred !== "") { importFile(inferred, picked.path); return; }
            chosenPath = picked.path;
            Qt.callLater(() => { if (openVpnChoice.visible) openVpnChoice.forceActiveFocus(); });
            return;
        }
        if (kind === "import") {
            const imported = Logic.decodeImport(result);
            if (!imported.ok) { fail(imported.error); return; }
            lastImport = imported;
            message = Logic.successMessage(Logic.fileName(importPath), imported);
            messageIsAlert = false;
            waitingUuid = imported.uuid;
            settle.restart();
            findImported();
        }
    }
    // NetworkManager announces the new profile; the daemon then refreshes the list.
    function findImported() {
        if (waitingUuid === "") return;
        const found = Logic.profileFor(profiles, waitingUuid);
        if (!found) return;
        const uuid = found.uuid;
        waitingUuid = "";
        settle.stop();
        message = Logic.successMessage(found.name, lastImport);
        profileReady(uuid);
    }

    BridgeProcess {
        id: request
        objectName: "vpnImportRequest"
        daemon: row.daemon
        onFinished: result => row.finish(result)
    }
    Timer {
        id: settle
        objectName: "vpnImportSettle"
        interval: 15000
        onTriggered: {
            if (row.waitingUuid === "") return;
            row.waitingUuid = "";
            row.message += " 목록에 나타나기까지 시간이 걸릴 수 있습니다.";
        }
    }

    Text {
        objectName: "vpnImportEmpty"
        visible: !row.hasProfiles && row.chosenPath === ""
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        text: qsTr("저장된 VPN 프로필이 없습니다. OpenVPN이나 WireGuard 설정 파일을 가져올 수 있습니다.")
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: row.theme.fontFamily
        font.variableAxes: row.theme.fontAxes(Font.Normal)
        font.pixelSize: row.theme.typeScale.caption
        color: row.theme.secondary
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    TouchButton {
        id: pickButton
        objectName: "vpnImportPick"
        theme: row.theme
        Layout.fillWidth: true
        baseHeight: 48
        plain: row.hasProfiles
        visible: row.chosenPath === ""
        enabled: !row.busy
        text: row.pending === "pick" ? qsTr("파일 고르는 중…")
            : row.pending === "import" ? qsTr("가져오는 중…") : qsTr("VPN 프로필 가져오기…")
        label: qsTr("OpenVPN 또는 WireGuard 파일에서 VPN 프로필 가져오기")
        disabledReason: row.busy ? qsTr("VPN 프로필 가져오기를 처리하는 중입니다.") : ""
        onClicked: row.pick()
    }

    // A .conf file can be either type; .ovpn never asks.
    ColumnLayout {
        objectName: "vpnImportChoice"
        visible: row.chosenPath !== ""
        Layout.fillWidth: true
        spacing: 6
        // Escape closes the choice, never the sheet around it.
        Keys.onEscapePressed: event => { event.accepted = true; row.cancelChoice(); }
        Text {
            objectName: "vpnImportChoicePrompt"
            Layout.fillWidth: true
            leftPadding: 12
            rightPadding: 12
            text: qsTr("‘%1’ 파일의 종류를 고르세요.").arg(row.chosenName)
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption
            color: row.theme.ink
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            TouchButton {
                id: openVpnChoice
                objectName: "vpnImportOpenVpn"
                theme: row.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                text: "OpenVPN"
                label: qsTr("%1 파일을 OpenVPN 프로필로 가져오기").arg(row.chosenName)
                enabled: !row.busy
                onClicked: row.choose("openvpn")
            }
            TouchButton {
                objectName: "vpnImportWireGuard"
                theme: row.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                text: "WireGuard"
                label: qsTr("%1 파일을 WireGuard 프로필로 가져오기").arg(row.chosenName)
                enabled: !row.busy && row.wireguardNameOk
                disabledReason: row.wireguardNameOk ? "" : Logic.errorMessage("import-file-name")
                onClicked: row.choose("wireguard")
            }
        }
        Text {
            objectName: "vpnImportWireGuardHint"
            visible: !row.wireguardNameOk
            Layout.fillWidth: true
            leftPadding: 12
            rightPadding: 12
            text: Logic.errorMessage("import-file-name")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption
            color: row.theme.secondary
        }
        TouchButton {
            objectName: "vpnImportCancel"
            theme: row.theme
            Layout.fillWidth: true
            baseHeight: 48
            plain: true
            text: qsTr("취소")
            label: qsTr("VPN 프로필 가져오기 취소")
            enabled: !row.busy
            onClicked: row.cancelChoice()
        }
    }

    Text {
        objectName: "vpnImportMessage"
        visible: text !== ""
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        bottomPadding: 4
        text: row.message
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: row.theme.fontFamily
        font.variableAxes: row.theme.fontAxes(Font.Normal)
        font.pixelSize: row.theme.typeScale.caption
        color: row.messageIsAlert ? row.theme.berry : row.theme.ink
        Accessible.role: row.messageIsAlert ? Accessible.AlertMessage : Accessible.StaticText
        Accessible.name: text
    }
}
