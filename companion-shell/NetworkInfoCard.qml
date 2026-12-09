// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "NetworkObservation.js" as Observation

ColumnLayout {
    id: card
    required property var theme
    property bool requested: false
    property bool presentationReady: false
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property bool acceptReply: false
    property var rows: null
    property string message: ""
    property string copyMessage: ""
    property bool summaryCopied: false
    readonly property bool summaryReady: presentationActive && !request.running && !routing.busy && !connectivity.busy
        && (rows !== null || routing.snapshot !== null || connectivity.snapshot !== null)
    // Only the redacted report, never raw addresses, becomes a press
    // snapshot. A receipt is valid for exactly the report that was copied.
    readonly property string summaryPayload: buildSummary()
    property double summaryGeneration: 0
    property bool summaryRetry: false
    property bool summaryDispatching: false
    onSummaryReadyChanged: if (!summaryReady) {
        summaryGeneration += 1;
        summaryCopied = false;
        summaryRetry = false;
    }
    onSummaryPayloadChanged: {
        summaryGeneration += 1;
        summaryCopied = false;
        if (!summaryPayload) summaryRetry = false;
    }
    function summaryIntent() {
        return {generation:summaryGeneration, payload:summaryPayload};
    }
    spacing: 8
    Layout.fillWidth: true

    // A closed disclosure owns no address snapshot. A reply from an earlier
    // visit must not reappear when the user opens it again.
    Component.onCompleted: { presentationReady = true; if (presentationActive) refresh(); }
    onPresentationActiveChanged: {
        if (!presentationReady) return;
        if (presentationActive) refresh();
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
                        || !Observation.validIp(entry.address,entry.family,false)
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
        if (!presentationActive) return false;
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
        if (!presentationActive || request.running || rows === null || !rows.some(row => row.name === name
                && row.addresses.some(entry => entry.address === address && entry.family === family
                    && entry.prefix === prefix))) return false;
        Quickshell.clipboardText = address;
        copyMessage = qsTr("IP 주소를 복사했습니다.");
        return true;
    }

    function routeSummary(title, routes) {
        if (routes === null) return qsTr("%1: 확인 불가").arg(title);
        if (routes.length === 0) return qsTr("%1: 기본 경로 없음").arg(title);
        const gateways = routes.filter(row => row.gateway !== null).length;
        return qsTr("%1: 게이트웨이 %2개, 직접 연결 %3개").arg(title).arg(gateways).arg(routes.length - gateways);
    }

    // Construct the report from counts and fixed labels only. Never include
    // addresses, user-assigned interface names, DNS values or bridge messages.
    function buildSummary() {
        if (!summaryReady) return "";
        const lines = [qsTr("Marshmallow 네트워크 상태 요약 (주소 제외)")];
        if (rows === null) {
            lines.push(qsTr("활성 네트워크 장치: 확인 불가"));
        } else {
            lines.push(qsTr("활성 네트워크 장치: %1개").arg(rows.length));
            for (let i = 0; i < rows.length; ++i) {
                const row = rows[i];
                const ipv4 = row.addresses.filter(entry => entry.family === 4).length;
                const ipv6 = row.addresses.length - ipv4;
                lines.push(qsTr("장치 %1 · %2 · IPv4 %3개 · IPv6 %4개")
                    .arg(i + 1).arg(linkStateLabel(row.linkState)).arg(ipv4).arg(ipv6));
            }
        }
        const routes = routing.snapshot;
        lines.push(routeSummary(qsTr("IPv4 기본 경로"), routes === null ? null : routes.ipv4));
        lines.push(routeSummary(qsTr("IPv6 기본 경로"), routes === null ? null : routes.ipv6));
        lines.push(routes === null || routes.dns === null ? qsTr("시스템 DNS: 확인 불가")
            : qsTr("시스템 DNS: %1개").arg(routes.dns.length));
        const check = connectivity.snapshot;
        if (check === null) {
            lines.push(connectivity.message === "" ? qsTr("연결 검사: 미실행") : qsTr("연결 검사: 완료하지 못함"));
        } else {
            lines.push(connectivity.connectivityLabel(check.connectivity));
            lines.push(connectivity.resolutionLabel(check.resolution));
        }
        return lines.join("\n");
    }

    function copySummary(expected) {
        if (summaryDispatching) return false;
        const observed = expected === undefined ? summaryIntent() : expected;
        const current = summaryIntent();
        summaryDispatching = true;
        try {
            summaryRetry = false;
            if (!summaryReady || !current.payload || !observed
                    || observed.generation !== current.generation || observed.payload !== current.payload
                    || current.generation !== summaryGeneration || current.payload !== summaryPayload) {
                summaryRetry = !!summaryPayload;
                return false;
            }
            Quickshell.clipboardText = current.payload;
            // Clipboard observers can synchronously withdraw the report.
            summaryCopied = current.generation === summaryGeneration && current.payload === summaryPayload;
            return true;
        } finally {
            summaryDispatching = false;
        }
    }

    BridgeProcess {
        id: request
        objectName: "networkInfoRequest"
        timeoutMs: 5000
        onFinished: result => {
            if (!card.presentationActive) return;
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
        enabled: card.presentationActive && !request.running && !routing.busy && !connectivity.busy
        text: qsTr("다시 확인")
        onClicked: {
            if (!enabled || !card.presentationActive) return;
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
        model: card.presentationActive && card.rows !== null ? card.rows : []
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
                color: deviceRow.modelData.linkState === "up" ? card.theme.ink : card.theme.secondary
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
                    NetworkCopyButton {
                        observation: card.rows
                        payload: addressRow.modelData.address
                        objectName: "networkAddressCopy_" + deviceRow.modelData.name + "_" + addressRow.index
                        theme: card.theme
                        plain: true
                        text: qsTr("복사")
                        label: qsTr("%1의 IPv%2 주소 %3 복사").arg(deviceRow.modelData.name)
                            .arg(addressRow.modelData.family).arg(addressRow.modelData.address)
                        enabled: card.presentationActive && !request.running
                        onObservedCopy: value => card.copyAddress(deviceRow.modelData.name, value,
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
        requested: card.presentationActive
    }
    NetworkConnectivityCard {
        id: connectivity
        objectName: "networkConnectivityCard"
        theme: card.theme
        requested: card.presentationActive
    }
    ToolLabel {
        theme: card.theme
        text: qsTr("지원 요청에 필요한 상태와 개수만 복사합니다. IP 주소, DNS 주소, 장치 이름은 포함하지 않습니다.")
    }
    NetworkCopyButton {
        observation: card.summaryReady ? [card.summaryGeneration, card.rows, routing.snapshot, connectivity.snapshot] : null
        payload: card.summaryPayload
        objectName: "networkSummaryCopy"
        theme: card.theme
        Layout.fillWidth: true
        plain: true
        text: card.summaryRetry ? qsTr("요약 다시 복사") : qsTr("상태 요약 복사")
        label: card.summaryRetry ? qsTr("네트워크 상태가 바뀌었습니다. 주소 제외 요약을 다시 복사하세요.")
            : qsTr("주소가 제외된 네트워크 상태 요약 복사")
        enabled: card.summaryReady && card.summaryPayload !== ""
        disabledReason: qsTr("현재 네트워크 조회가 끝나면 사용할 수 있습니다.")
        onInvalidatedChanged: if (invalidated && held && card.summaryReady) card.summaryRetry = true
        onObservedCopy: value => card.copySummary({generation: card.summaryGeneration, payload: value})
    }
    ToolLabel {
        theme: card.theme
        objectName: "networkSummaryReceipt"
        visible: card.summaryReady && (card.summaryCopied || card.summaryRetry)
        text: card.summaryRetry ? qsTr("상태가 바뀌었습니다. 현재 요약을 다시 복사하세요.")
            : qsTr("주소가 제외된 현재 상태 요약을 복사했습니다.")
        Accessible.role: Accessible.AlertMessage
    }
}
