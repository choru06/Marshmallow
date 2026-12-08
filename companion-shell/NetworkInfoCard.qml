// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell

ColumnLayout {
    id: card
    required property var theme
    property bool requested: false
    property bool acceptReply: false
    property var rows: null
    property string message: ""
    property string copyMessage: ""
    spacing: 8
    Layout.fillWidth: true

    // A closed disclosure owns no address snapshot. A reply from an earlier
    // visit must not reappear when the user opens it again.
    onRequestedChanged: {
        if (requested) refresh();
        else {
            acceptReply = false;
            rows = null;
            message = "";
            copyMessage = "";
        }
    }

    function validatedRows(value) {
        if (!value || !Array.isArray(value.interfaces) || value.interfaces.length > 64) return null;
        const names = new Set();
        let count = 0;
        for (const row of value.interfaces) {
            if (!row || typeof row.name !== "string" || !row.name.length || row.name.length > 128
                    || names.has(row.name) || /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(row.name)
                    || !["up", "down", "pending", "unknown"].includes(row.linkState)
                    || !Array.isArray(row.addresses) || row.addresses.length > 32) return null;
            names.add(row.name);
            count += row.addresses.length;
            if (count > 128) return null;
            for (const entry of row.addresses) {
                if (!entry || ![4, 6].includes(entry.family)
                        || typeof entry.address !== "string" || entry.address.length > 45
                        || !(entry.family === 4 ? /^(?:\d{1,3}\.){3}\d{1,3}$/.test(entry.address)
                            : /^[0-9a-f:]+$/i.test(entry.address) && entry.address.includes(":"))
                        || !Number.isInteger(entry.prefix) || entry.prefix < 0
                        || entry.prefix > (entry.family === 4 ? 32 : 128)) return null;
            }
        }
        return value.interfaces;
    }

    function linkStateLabel(state) {
        switch (state) {
        case "up": return qsTr("링크 연결됨");
        case "down": return qsTr("링크 연결 안 됨");
        case "pending": return qsTr("링크 준비 중");
        default: return qsTr("링크 상태 알 수 없음");
        }
    }

    function refresh() {
        if (!requested) return false;
        if (request.running) {
            if (!acceptReply) message = qsTr("이전 확인이 끝나면 새로 확인합니다.");
            return false;
        }
        rows = null;
        copyMessage = "";
        message = qsTr("확인하는 중…");
        acceptReply = true;
        if (request.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "network-addresses"])) return true;
        acceptReply = false;
        message = qsTr("네트워크 정보를 확인하지 못했습니다. 다시 확인하세요.");
        return false;
    }

    function copyAddress(name, address, family, prefix) {
        if (!requested || request.running || rows === null || !rows.some(row => row.name === name
                && row.addresses.some(entry => entry.address === address && entry.family === family
                    && entry.prefix === prefix))) return false;
        Quickshell.clipboardText = address;
        copyMessage = qsTr("IP 주소를 복사했습니다.");
        return true;
    }

    BridgeProcess {
        id: request
        objectName: "networkInfoRequest"
        timeoutMs: 5000
        onFinished: result => {
            if (!card.requested) return;
            if (!card.acceptReply) {
                // The disclosure was reopened while the previous read was
                // draining. Start a new read only after that read has ended.
                card.refresh();
                return;
            }
            card.acceptReply = false;
            card.rows = result.ok ? card.validatedRows(result.value) : null;
            card.message = card.rows === null
                ? (result.error === "network-unavailable" ? qsTr("네트워크 정보를 확인할 도구가 없습니다.")
                    : qsTr("네트워크 정보를 확인하지 못했습니다. 다시 확인하세요."))
                : card.rows.length === 0 ? qsTr("활성화된 네트워크 장치가 없습니다.") : "";
        }
    }
    ToolLabel {
        theme: card.theme
        text: qsTr("활성화된 네트워크 장치의 링크 상태와 IP 주소입니다. 링크 연결은 인터넷 연결을 보장하지 않습니다.")
    }
    TouchButton {
        objectName: "networkInfoRefresh"
        theme: card.theme
        Layout.fillWidth: true
        enabled: card.requested && !request.running && !routing.busy
        text: qsTr("다시 확인")
        onClicked: {
            card.refresh();
            routing.refresh();
            connectivity.reset();
        }
    }
    ToolLabel {
        theme: card.theme
        objectName: "networkInfoMessage"
        visible: card.message !== ""
        text: card.message
    }
    Repeater {
        model: card.requested && card.rows !== null ? card.rows : []
        ColumnLayout {
            id: deviceRow
            required property var modelData
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 4
            ToolLabel {
                theme: card.theme
                heading: true
                wrapMode: Text.WrapAnywhere
                text: deviceRow.modelData.name
                Layout.minimumWidth: 0
            }
            ToolLabel {
                theme: card.theme
                objectName: "networkLinkState_" + deviceRow.modelData.name
                text: card.linkStateLabel(deviceRow.modelData.linkState)
            }
            ToolLabel {
                theme: card.theme
                visible: deviceRow.modelData.addresses.length === 0
                text: qsTr("IP 주소 없음")
            }
            Repeater {
                model: deviceRow.modelData.addresses
                RowLayout {
                    id: addressRow
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    spacing: 8
                    ToolLabel {
                        theme: card.theme
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        wrapMode: Text.WrapAnywhere
                        text: "IPv" + addressRow.modelData.family + " · " + addressRow.modelData.address + "/" + addressRow.modelData.prefix
                    }
                    TouchButton {
                        objectName: "networkAddressCopy_" + deviceRow.modelData.name + "_" + addressRow.index
                        theme: card.theme
                        plain: true
                        text: qsTr("복사")
                        label: qsTr("%1의 IPv%2 주소 %3 복사").arg(deviceRow.modelData.name)
                            .arg(addressRow.modelData.family).arg(addressRow.modelData.address)
                        enabled: card.requested && !request.running
                        onClicked: card.copyAddress(deviceRow.modelData.name, addressRow.modelData.address,
                            addressRow.modelData.family, addressRow.modelData.prefix)
                    }
                }
            }
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.copyMessage !== ""
        text: card.copyMessage
    }
    NetworkRoutingCard {
        id: routing
        objectName: "networkRoutingCard"
        theme: card.theme
        requested: card.requested
    }
    NetworkConnectivityCard {
        id: connectivity
        objectName: "networkConnectivityCard"
        theme: card.theme
        requested: card.requested
    }
}
