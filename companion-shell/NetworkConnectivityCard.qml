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
    property var snapshot: null
    property string message: ""
    readonly property bool busy: request.running
    Layout.fillWidth: true
    spacing: 8
    visible: requested

    Component.onCompleted: presentationReady = true
    onPresentationActiveChanged: if (presentationReady && !presentationActive) reset()

    function reset() {
        acceptReply = false;
        snapshot = null;
        message = "";
    }

    function validatedSnapshot(value) {
        if (!value || typeof value !== "object" || Array.isArray(value)
                || !["full", "limited", "portal", "none", "unknown", "unavailable"].includes(value.connectivity)
                || !["resolved", "unresolved", "unknown", "unavailable"].includes(value.resolution)) return null;
        return {connectivity: value.connectivity, resolution: value.resolution};
    }

    function connectivityLabel(state) {
        switch (state) {
        case "full": return qsTr("인터넷 검사 · 연결 확인");
        case "limited": return qsTr("인터넷 검사 · 제한된 연결");
        case "portal": return qsTr("인터넷 검사 · 로그인 필요");
        case "none": return qsTr("인터넷 검사 · 연결 없음");
        case "unavailable": return qsTr("인터넷 검사 · 도구 없음");
        default: return qsTr("인터넷 검사 · 확인 불가");
        }
    }

    function resolutionLabel(state) {
        switch (state) {
        case "resolved": return qsTr("이름 해석 · 확인 성공");
        case "unresolved": return qsTr("이름 해석 · 확인 실패");
        case "unavailable": return qsTr("이름 해석 · 도구 없음");
        default: return qsTr("이름 해석 · 확인 불가");
        }
    }

    function connectivityAdvice(state) {
        switch (state) {
        case "portal": return qsTr("공용 Wi-Fi 등에서 요구하는 네트워크 로그인 화면을 확인하세요.");
        case "limited": return qsTr("기본 경로와 공유기의 인터넷 연결을 확인하세요.");
        case "none": return qsTr("랜선이나 Wi-Fi 연결, 활성 장치의 IP 주소를 확인하세요.");
        case "unavailable": return qsTr("NetworkManager가 설치된 환경에서 인터넷 검사를 사용할 수 있습니다.");
        case "unknown": return qsTr("NetworkManager의 연결 검사 설정을 확인하거나 다시 시도하세요.");
        default: return "";
        }
    }

    function resolutionAdvice(state) {
        switch (state) {
        case "unresolved": return qsTr("위의 DNS 주소와 시스템 리졸버 설정을 확인하세요.");
        case "unknown": return qsTr("이름 해석 검사 결과가 불확실합니다. 잠시 후 다시 시도하세요.");
        case "unavailable": return qsTr("시스템 이름 해석 도구(getent)가 필요합니다.");
        default: return "";
        }
    }

    function startCheck() {
        if (!presentationActive || request.running) return false;
        reset();
        acceptReply = true;
        message = qsTr("연결 확인 중…");
        if (request.start(["python3", "-B", Quickshell.shellPath("bridge.py"), "network-connectivity-check"])) return true;
        acceptReply = false;
        message = qsTr("연결 검사를 시작하지 못했습니다.");
        return false;
    }

    BridgeProcess {
        id: request
        objectName: "networkConnectivityRequest"
        timeoutMs: 11000
        onFinished: result => {
            // An explicit external check is never restarted automatically.
            if (!card.presentationActive || !card.acceptReply) return;
            card.acceptReply = false;
            card.snapshot = result.ok ? card.validatedSnapshot(result.value) : null;
            card.message = card.snapshot === null ? qsTr("연결 검사를 완료하지 못했습니다. 다시 시도하세요.") : "";
        }
    }
    ToolLabel {
        theme: card.theme
        heading: true
        text: qsTr("연결 진단")
    }
    ToolLabel {
        theme: card.theme
        text: qsTr("실행하면 NetworkManager에 설정된 연결 검사와 example.com의 시스템 이름 해석을 요청합니다. 외부 네트워크 요청이 발생할 수 있습니다.")
    }
    TouchButton {
        objectName: "networkConnectivityStart"
        theme: card.theme
        Layout.fillWidth: true
        enabled: card.presentationActive && !request.running
        text: request.running ? qsTr("검사 중…") : qsTr("연결 검사 실행")
        onClicked: card.startCheck()
    }
    ToolLabel {
        theme: card.theme
        visible: card.message !== ""
        text: card.message
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        visible: card.snapshot !== null
        NetworkStatusSeal {
            objectName: "networkConnectivitySeal"
            theme: card.theme
            Layout.alignment: Qt.AlignTop
            Layout.minimumWidth: 20
            Layout.minimumHeight: 20
            Layout.maximumWidth: 20
            Layout.maximumHeight: 20
            kind: Observation.connectivityMark(card.snapshot ? card.snapshot.connectivity : "", false)
        }
        ToolLabel {
            theme: card.theme
            objectName: "networkConnectivityStatus"
            Layout.minimumWidth: 0
            Layout.preferredWidth: 1
            text: card.snapshot === null ? "" : card.connectivityLabel(card.snapshot.connectivity)
        }
    }
    ToolLabel {
        theme: card.theme
        objectName: "networkConnectivityAdvice"
        visible: text !== ""
        text: card.snapshot === null ? "" : card.connectivityAdvice(card.snapshot.connectivity)
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        visible: card.snapshot !== null
        NetworkStatusSeal {
            objectName: "networkResolutionSeal"
            theme: card.theme
            Layout.alignment: Qt.AlignTop
            Layout.minimumWidth: 20
            Layout.minimumHeight: 20
            Layout.maximumWidth: 20
            Layout.maximumHeight: 20
            kind: Observation.connectivityMark(card.snapshot ? card.snapshot.resolution : "", true)
        }
        ToolLabel {
            theme: card.theme
            objectName: "networkResolutionStatus"
            Layout.minimumWidth: 0
            Layout.preferredWidth: 1
            text: card.snapshot === null ? "" : card.resolutionLabel(card.snapshot.resolution)
        }
    }
    ToolLabel {
        theme: card.theme
        objectName: "networkResolutionAdvice"
        visible: text !== ""
        text: card.snapshot === null ? "" : card.resolutionAdvice(card.snapshot.resolution)
    }
    ToolLabel {
        theme: card.theme
        visible: card.snapshot !== null
        text: qsTr("이름 해석은 캐시나 시스템 설정을 사용할 수 있습니다. 검사 결과만으로 모든 사이트의 연결이나 DNS 장애 원인을 확정할 수 없습니다.")
    }
}
