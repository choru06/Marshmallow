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
    property var snapshot: null
    property string message: ""
    property string copyMessage: ""
    readonly property bool busy: request.running
    Layout.fillWidth: true
    spacing: 8
    visible: requested

    onRequestedChanged: {
        if (requested) refresh();
        else {
            acceptReply = false;
            snapshot = null;
            message = "";
            copyMessage = "";
        }
    }

    function validIp(value, family, allowZone) {
        if (typeof value !== "string" || !value.length || value.length > 64) return false;
        const scoped = value.split("%");
        if (scoped.length > 2 || (scoped.length === 2 &&
                (!allowZone || !/^[A-Za-z0-9_.-]{1,15}$/.test(scoped[1])))) return false;
        const host = scoped[0];
        if (host.indexOf(":") === -1) {
            return family !== 6 && scoped.length === 1
                && /^(?:\d{1,3}\.){3}\d{1,3}$/.test(host)
                && host.split(".").every(part => Number(part) <= 255);
        }
        if (family === 4 || !/^[0-9a-f:]+$/i.test(host)) return false;
        const sides = host.split("::");
        if (sides.length > 2) return false;
        let groups = [];
        for (const side of sides) {
            if (side !== "") groups = groups.concat(side.split(":"));
        }
        return groups.every(group => /^[0-9a-f]{1,4}$/i.test(group))
            && (sides.length === 2 ? groups.length < 8 : groups.length === 8);
    }

    function validatedRoutes(value, family) {
        if (!Array.isArray(value) || value.length > 32) return null;
        for (const row of value) {
            if (!row || typeof row.device !== "string" || !row.device.length || row.device.length > 128
                    || /[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(row.device)
                    || (row.gateway !== null && !validIp(row.gateway, family, false))
                    || (row.metric !== null && (!Number.isInteger(row.metric) || row.metric < 0
                        || row.metric > 4294967295))) return null;
        }
        return value;
    }

    function validatedSnapshot(value) {
        if (!value || typeof value !== "object" || Array.isArray(value)) return null;
        const dns = Array.isArray(value.dns) && value.dns.length <= 16
            && value.dns.every(server => validIp(server, 0, true)) ? value.dns : null;
        return {ipv4: validatedRoutes(value.ipv4, 4), ipv6: validatedRoutes(value.ipv6, 6), dns: dns};
    }

    function refresh() {
        if (!requested) return false;
        if (request.running) return false;
        snapshot = null;
        copyMessage = "";
        message = qsTr("경로 및 DNS 확인 중…");
        acceptReply = true;
        if (request.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "network-routing"])) return true;
        acceptReply = false;
        message = qsTr("경로 및 DNS를 확인하지 못했습니다.");
        return false;
    }

    function copyValue(kind, address, device) {
        if (!requested || request.running || snapshot === null || typeof address !== "string") return false;
        if (kind === "dns") {
            if (snapshot.dns === null || !snapshot.dns.includes(address)) return false;
        } else if (kind === "ipv4" || kind === "ipv6") {
            const routes = snapshot[kind];
            if (routes === null || !routes.some(row => row.device === device && row.gateway === address)) return false;
        } else return false;
        Quickshell.clipboardText = address;
        copyMessage = qsTr("주소를 복사했습니다.");
        return true;
    }

    BridgeProcess {
        id: request
        objectName: "networkRoutingRequest"
        timeoutMs: 6000
        onFinished: result => {
            if (!card.requested) return;
            if (!card.acceptReply) {
                card.refresh();
                return;
            }
            card.acceptReply = false;
            card.snapshot = result.ok ? card.validatedSnapshot(result.value) : null;
            card.message = card.snapshot === null ? qsTr("경로 및 DNS를 확인하지 못했습니다.") : "";
        }
    }

    ToolLabel {
        theme: card.theme
        heading: true
        text: qsTr("기본 경로 및 DNS")
    }
    ToolLabel {
        theme: card.theme
        text: qsTr("주 라우팅 테이블의 기본 경로입니다. VPN이나 정책 라우팅에 따라 실제 경로가 다를 수 있습니다.")
    }
    ToolLabel {
        theme: card.theme
        visible: card.message !== ""
        text: card.message
    }
    Repeater {
        model: card.snapshot === null ? [] : [
            {key: "ipv4", title: qsTr("IPv4 기본 경로"), routes: card.snapshot.ipv4},
            {key: "ipv6", title: qsTr("IPv6 기본 경로"), routes: card.snapshot.ipv6}]
        ColumnLayout {
            id: familyRow
            required property var modelData
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 4
            ToolLabel {
                theme: card.theme
                heading: true
                text: familyRow.modelData.title
            }
            ToolLabel {
                theme: card.theme
                visible: familyRow.modelData.routes === null || familyRow.modelData.routes.length === 0
                text: familyRow.modelData.routes === null ? qsTr("경로 확인 불가") : qsTr("기본 경로 없음")
            }
            Repeater {
                model: familyRow.modelData.routes || []
                RowLayout {
                    id: routeRow
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    ToolLabel {
                        theme: card.theme
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        wrapMode: Text.WrapAnywhere
                        text: routeRow.modelData.device + " · "
                            + (routeRow.modelData.gateway === null ? qsTr("직접 연결 (게이트웨이 없음)") : routeRow.modelData.gateway)
                            + (routeRow.modelData.metric === null ? "" : "\n" + qsTr("메트릭 %1").arg(routeRow.modelData.metric))
                    }
                    TouchButton {
                        objectName: "networkGatewayCopy_" + familyRow.modelData.key + "_" + routeRow.index
                        theme: card.theme
                        plain: true
                        visible: routeRow.modelData.gateway !== null
                        enabled: card.requested && !card.busy
                        text: qsTr("복사")
                        label: qsTr("%1의 게이트웨이 %2 복사").arg(routeRow.modelData.device).arg(routeRow.modelData.gateway || "")
                        onClicked: card.copyValue(familyRow.modelData.key, routeRow.modelData.gateway, routeRow.modelData.device)
                    }
                }
            }
        }
    }
    ToolLabel {
        theme: card.theme
        heading: true
        visible: card.snapshot !== null
        text: qsTr("시스템 DNS")
    }
    ToolLabel {
        theme: card.theme
        visible: card.snapshot !== null
        text: qsTr("시스템 리졸버 설정의 주소입니다. 로컬 DNS 중계 주소일 수 있으며 실제 상위 DNS는 다를 수 있습니다.")
    }
    ToolLabel {
        theme: card.theme
        visible: card.snapshot !== null && (card.snapshot.dns === null || card.snapshot.dns.length === 0)
        text: card.snapshot !== null && card.snapshot.dns === null ? qsTr("DNS 확인 불가") : qsTr("설정된 DNS 없음")
    }
    Repeater {
        model: card.snapshot === null ? [] : card.snapshot.dns || []
        RowLayout {
            id: dnsRow
            required property string modelData
            required property int index
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            ToolLabel {
                theme: card.theme
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                wrapMode: Text.WrapAnywhere
                text: dnsRow.modelData
            }
            TouchButton {
                objectName: "networkDnsCopy_" + dnsRow.index
                theme: card.theme
                plain: true
                enabled: card.requested && !card.busy
                text: qsTr("복사")
                label: qsTr("DNS 주소 %1 복사").arg(dnsRow.modelData)
                onClicked: card.copyValue("dns", dnsRow.modelData, "")
            }
        }
    }
    ToolLabel {
        theme: card.theme
        visible: card.copyMessage !== ""
        text: card.copyMessage
    }
}
