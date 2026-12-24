// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "WiredSettingsLogic.js" as Logic

// The active wired connection's IPv4 and DNS. A change runs in one daemon
// helper (`--helper wired-settings apply`) that writes it to NetworkManager in
// memory, checks the link, and keeps it only when the person confirms within
// the helper's own deadline; silence, a closed shell or a failed link puts
// the previous settings back. The card stays hidden without the standalone
// daemon, NetworkManager or a wired device.
ColumnLayout {
    id: card
    required property var theme
    property bool requested: false
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    // Not tied to the card's own visibility: the first read decides whether
    // there is anything to show at all.
    readonly property bool presentationActive: requested && daemon !== ""
    readonly property bool present: presentationActive && !!snapshot && snapshot.networkManager === true && !!snapshot.device
    property bool editorOpen: false
    property var snapshot: null
    property bool loaded: false
    property string message: ""
    property string formProfile: ""
    property string mode: "auto"
    // "", starting, authorizing, verifying, confirm, finishing
    property string phase: ""
    property int remaining: 0
    property var confirmValue: null
    property bool doneSeen: false
    readonly property bool applying: phase !== ""
    readonly property bool editable: !!snapshot && snapshot.editable === true && !applying
    spacing: 8
    Layout.fillWidth: true
    visible: present || (presentationActive && applying)

    // Initial properties can arrive in any order (requested before daemon),
    // so nothing is asked until the card is complete.
    property bool completed: false
    onPresentationActiveChanged: {
        if (!completed) return;
        if (presentationActive) refresh();
        else if (!applying) forget();
    }
    Component.onCompleted: {
        completed = true;
        if (presentationActive) refresh();
    }

    // A closed section keeps no addresses from an earlier visit.
    function forget() {
        snapshot = null;
        loaded = false;
        message = "";
        formProfile = "";
        editorOpen = false;
    }
    function refresh() {
        if (!completed || !presentationActive || applying || request.running) return false;
        return request.start([daemon, "--helper", "wired-settings", "read"]);
    }
    function openEditor() {
        if (!editable) return false;
        loadForm(snapshot);
        message = "";
        editorOpen = true;
        Qt.callLater(focusMode);
        return true;
    }
    // The chosen segment is the group's one tab stop.
    function focusMode() {
        if (!editorOpen || !modeChoice.visible) return;
        const next = modeChoice.nextItemInFocusChain(true);
        if (next && String(next.objectName).startsWith("segmentOption_")) next.forceActiveFocus(Qt.TabFocusReason);
        else modeChoice.forceActiveFocus(Qt.TabFocusReason);
    }
    function closeEditor() {
        editorOpen = false;
        message = "";
        if (editButton.visible) editButton.forceActiveFocus(Qt.TabFocusReason);
    }
    function accept(value) {
        const next = Logic.validatedSnapshot(value);
        snapshot = next;
        loaded = true;
        const uuid = next && next.profile ? next.profile.uuid : "";
        if (uuid !== formProfile) {
            formProfile = uuid;
            loadForm(next);
        }
        return next !== null;
    }
    function loadForm(value) {
        const form = Logic.formFrom(value);
        mode = form.mode;
        addressField.text = form.address;
        prefixField.text = form.prefix;
        gatewayField.text = form.gateway;
        dnsField.text = form.dns;
    }
    function form() {
        return {mode: mode, address: addressField.text, prefix: prefixField.text,
                gateway: gatewayField.text, dns: dnsField.text};
    }
    function apply() {
        if (!presentationActive || !editorOpen || !editable || request.running || worker.running) return false;
        const built = Logic.buildRequest(snapshot, form());
        if (built.error) {
            message = Logic.errorText(built.error);
            return false;
        }
        message = "";
        doneSeen = false;
        confirmValue = null;
        phase = "starting";
        drain.stop();
        worker.command = [daemon, "--helper", "wired-settings", "apply", JSON.stringify(built.request)];
        launchCheck.restart();
        worker.running = true;
        return true;
    }
    function answer(word) {
        if (phase !== "confirm" || !worker.running) return false;
        countdown.stop();
        phase = "finishing";
        worker.write(word + "\n");
        return true;
    }
    function handleLine(data) {
        let line = null;
        try { line = JSON.parse(data); } catch (_) { return; }
        if (!line || typeof line !== "object" || Array.isArray(line) || typeof line.phase !== "string" || !applying) return;
        launchCheck.stop();
        if (line.phase === "authorizing" || line.phase === "verifying") {
            if (phase !== "finishing") phase = line.phase;
        } else if (line.phase === "confirm" && phase !== "finishing") {
            confirmValue = Logic.validatedSnapshot(line.value);
            const seconds = Number.isInteger(line.seconds) && line.seconds > 0 && line.seconds <= 60 ? line.seconds : 20;
            remaining = seconds;
            phase = "confirm";
            countdown.restart();
            Qt.callLater(() => { if (card.phase === "confirm" && card.presentationActive) keepButton.forceActiveFocus(Qt.TabFocusReason); });
        } else if (line.phase === "done") {
            doneSeen = true;
            finish(line);
        }
    }
    function finish(line) {
        countdown.stop();
        drain.stop();
        launchCheck.stop();
        phase = "";
        confirmValue = null;
        message = Logic.resultText(line);
        // Start the form again from what NetworkManager now holds. A failed
        // change keeps the form open; nothing is tried again by itself.
        formProfile = "";
        if (line && line.ok === true && editorOpen) {
            editorOpen = false;
            Qt.callLater(() => { if (editButton.visible) editButton.forceActiveFocus(Qt.TabFocusReason); });
        }
        if (!presentationActive) {
            forget();
            return;
        }
        if (line && line.value && accept(line.value)) return;
        Qt.callLater(refresh);
    }
    function addressText(rows) {
        return rows.length ? rows.map(row => row.address + "/" + row.prefix).join(", ") : qsTr("없음");
    }
    // One line of the connection details, read from the current snapshot only.
    function detail(kind) {
        const value = presentationActive ? snapshot : null;
        if (!value || !value.ipv4 || !value.ipv6 || !value.profile) return "";
        const ipv4 = value.ipv4, now = ipv4.current;
        switch (kind) {
        case "name": return value.profile.name || qsTr("이름 없는 유선 연결");
        case "method": return qsTr("IPv4 설정: %1").arg(Logic.methodLabel(ipv4.method, ipv4.ignoreAutoDns));
        case "addresses": return qsTr("현재 주소: %1").arg(addressText(now.addresses));
        case "gateway": return qsTr("게이트웨이: %1").arg(now.gateway || qsTr("없음"));
        case "dns": return qsTr("DNS: %1").arg(now.dns.length ? now.dns.join(", ") : qsTr("없음"));
        case "ipv6": return qsTr("IPv6 (%1): %2").arg(Logic.methodLabel(value.ipv6.method, false)).arg(addressText(value.ipv6.current.addresses));
        default: return "";
        }
    }
    function workerStopped() {
        if (!applying || doneSeen) return;
        finish({ok: false, result: "", error: "process-exit"});
    }

    BridgeProcess {
        id: request
        objectName: "wiredSettingsRequest"
        daemon: card.daemon
        timeoutMs: 15000
        onFinished: result => {
            if (!card.presentationActive || card.applying) return;
            if (!result.ok || !card.accept(result.value)) {
                card.loaded = true;
                card.snapshot = null;
                card.message = qsTr("유선 연결 상태를 확인하지 못했습니다.");
            }
        }
    }
    Process {
        id: worker
        objectName: "wiredSettingsWorker"
        stdinEnabled: true
        stdout: SplitParser {
            onRead: data => card.handleLine(data)
        }
        // The last lines may still be on their way when the exit is reported.
        onExited: drain.restart()
        onRunningChanged: if (!running) drain.restart()
    }
    Timer {
        id: drain
        interval: 500
        onTriggered: card.workerStopped()
    }
    Timer {
        id: launchCheck
        interval: 2000
        onTriggered: if (card.phase === "starting" && !worker.running) card.workerStopped()
    }
    // The helper keeps its own deadline; this one only shows it and answers
    // for a shell that stays open without a decision.
    Timer {
        id: countdown
        objectName: "wiredSettingsCountdown"
        interval: 1000
        repeat: true
        onTriggered: {
            card.remaining = Math.max(0, card.remaining - 1);
            if (card.remaining === 0) card.answer("revert");
        }
    }

    ToolLabel {
        theme: card.theme
        objectName: "wiredSettingsTitle"
        heading: true
        text: qsTr("유선 연결 IP·DNS")
        Accessible.role: Accessible.Heading
    }
    ToolLabel {
        theme: card.theme
        objectName: "wiredSettingsStatus"
        visible: text !== ""
        text: card.present ? qsTr("%1 · %2").arg(card.snapshot.device.interface).arg(Logic.stateLabel(card.snapshot.device)) : ""
        wrapMode: Text.WrapAnywhere
    }
    ToolLabel {
        theme: card.theme
        objectName: "wiredSettingsReason"
        visible: text !== ""
        text: card.snapshot && card.snapshot.device && card.snapshot.reason ? Logic.reasonText(card.snapshot.reason) : ""
    }
    ColumnLayout {
        id: details
        objectName: "wiredSettingsDetails"
        Layout.fillWidth: true
        spacing: 4
        visible: card.presentationActive && !!card.snapshot && !!card.snapshot.ipv4
        ToolLabel {
            theme: card.theme
            heading: true
            wrapMode: Text.WrapAnywhere
            text: card.detail("name")
        }
        ToolLabel {
            theme: card.theme
            objectName: "wiredSettingsMethod"
            text: card.detail("method")
        }
        ToolLabel {
            theme: card.theme
            objectName: "wiredSettingsAddresses"
            wrapMode: Text.WrapAnywhere
            text: card.detail("addresses")
        }
        ToolLabel {
            theme: card.theme
            wrapMode: Text.WrapAnywhere
            text: card.detail("gateway")
        }
        ToolLabel {
            theme: card.theme
            objectName: "wiredSettingsDns"
            wrapMode: Text.WrapAnywhere
            text: card.detail("dns")
        }
        ToolLabel {
            theme: card.theme
            objectName: "wiredSettingsIpv6"
            wrapMode: Text.WrapAnywhere
            text: card.detail("ipv6")
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("IPv6는 여기서 보기만 할 수 있습니다.")
            color: card.theme.secondary
        }
    }

    // Editing is offered only for an active, plain wired profile.
    TouchButton {
        id: editButton
        objectName: "wiredSettingsEdit"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.presentationActive && !card.editorOpen && !!card.snapshot && card.snapshot.editable === true
        enabled: card.editable && !request.running
        text: qsTr("IPv4 설정 바꾸기")
        label: qsTr("유선 연결 IPv4 설정 바꾸기")
        onClicked: card.openEditor()
    }
    ColumnLayout {
        id: editor
        objectName: "wiredSettingsEditor"
        Layout.fillWidth: true
        spacing: 8
        visible: card.presentationActive && card.editorOpen && !!card.snapshot && card.snapshot.editable === true
        Segmented {
            id: modeChoice
            objectName: "wiredSettingsMode"
            theme: card.theme
            Layout.fillWidth: true
            label: qsTr("IPv4 설정 방식")
            options: [["auto", qsTr("자동")], ["auto-dns", qsTr("자동+DNS")], ["manual", qsTr("수동")]]
            current: card.mode
            enabled: card.editable
            onChosen: value => { card.mode = value; card.message = ""; }
        }
        ToolLabel {
            theme: card.theme
            objectName: "wiredSettingsModeNote"
            text: Logic.modeNote(card.mode)
        }
        ToolField {
            id: addressField
            objectName: "wiredSettingsAddress"
            theme: card.theme
            visible: card.mode === "manual"
            enabled: card.editable
            label: qsTr("IP 주소")
            placeholderText: qsTr("IP 주소 (예: 192.168.0.20)")
            maximumLength: 15
            inputMethodHints: Qt.ImhPreferNumbers | Qt.ImhNoPredictiveText
            onAccepted: card.apply()
        }
        ToolField {
            id: prefixField
            objectName: "wiredSettingsPrefix"
            theme: card.theme
            visible: card.mode === "manual"
            enabled: card.editable
            label: qsTr("서브넷")
            placeholderText: qsTr("서브넷 (예: 24 또는 255.255.255.0)")
            maximumLength: 15
            inputMethodHints: Qt.ImhPreferNumbers | Qt.ImhNoPredictiveText
            onAccepted: card.apply()
        }
        ToolField {
            id: gatewayField
            objectName: "wiredSettingsGateway"
            theme: card.theme
            visible: card.mode === "manual"
            enabled: card.editable
            label: qsTr("게이트웨이 (비워 두면 없음)")
            placeholderText: qsTr("게이트웨이 (예: 192.168.0.1)")
            maximumLength: 15
            inputMethodHints: Qt.ImhPreferNumbers | Qt.ImhNoPredictiveText
            onAccepted: card.apply()
        }
        ToolField {
            id: dnsField
            objectName: "wiredSettingsDnsField"
            theme: card.theme
            visible: card.mode !== "auto"
            enabled: card.editable
            label: qsTr("DNS 서버, 최대 3개")
            placeholderText: qsTr("DNS (예: 1.1.1.1, 9.9.9.9)")
            maximumLength: 64
            inputMethodHints: Qt.ImhPreferNumbers | Qt.ImhNoPredictiveText
            onAccepted: card.apply()
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("적용하면 유선 연결이 잠시 끊겼다 다시 연결됩니다. 20초 안에 유지를 누르지 않으면 이전 설정으로 돌아갑니다.")
        }
        TouchButton {
            objectName: "wiredSettingsApply"
            theme: card.theme
            Layout.fillWidth: true
            accent: true
            enabled: card.editable && !request.running && !worker.running
            text: qsTr("적용")
            label: qsTr("유선 연결 IPv4 설정 적용")
            onClicked: card.apply()
        }
        TouchButton {
            objectName: "wiredSettingsEditCancel"
            theme: card.theme
            Layout.fillWidth: true
            plain: true
            enabled: !card.applying
            text: qsTr("취소")
            label: qsTr("유선 연결 IPv4 설정 바꾸기 취소")
            onClicked: card.closeEditor()
        }
    }

    ToolLabel {
        theme: card.theme
        objectName: "wiredSettingsProgress"
        visible: text !== ""
        text: card.phase === "starting" || card.phase === "authorizing" ? qsTr("권한을 확인하는 중… 인증 창이 뜨면 확인하세요.")
            : card.phase === "verifying" ? qsTr("새 설정으로 다시 연결하는 중…")
            : card.phase === "finishing" ? qsTr("마무리하는 중…")
            : ""
        Accessible.role: Accessible.AlertMessage
    }
    ColumnLayout {
        objectName: "wiredSettingsConfirm"
        Layout.fillWidth: true
        spacing: 8
        visible: card.phase === "confirm"
        ToolLabel {
            theme: card.theme
            heading: true
            objectName: "wiredSettingsConfirmText"
            text: card.phase === "confirm" ? qsTr("새 설정으로 연결됐습니다. 유지할까요? %1초 뒤 이전 설정으로 돌아갑니다.").arg(card.remaining) : ""
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            theme: card.theme
            wrapMode: Text.WrapAnywhere
            visible: text !== ""
            text: card.confirmValue && card.confirmValue.ipv4
                ? qsTr("현재 주소: %1").arg(card.addressText(card.confirmValue.ipv4.current.addresses))
                : ""
        }
        GridLayout {
            Layout.fillWidth: true
            columns: card.width < 320 || card.theme.typeScale.control > 18 ? 1 : 2
            TouchButton {
                id: keepButton
                objectName: "wiredSettingsKeep"
                theme: card.theme
                Layout.fillWidth: true
                accent: true
                text: qsTr("유지")
                label: qsTr("새 유선 설정 유지")
                onClicked: card.answer("keep")
            }
            TouchButton {
                objectName: "wiredSettingsRevert"
                theme: card.theme
                Layout.fillWidth: true
                text: qsTr("되돌리기")
                label: qsTr("이전 유선 설정으로 되돌리기")
                onClicked: card.answer("revert")
            }
        }
    }
    ToolLabel {
        theme: card.theme
        objectName: "wiredSettingsMessage"
        visible: card.message !== ""
        text: card.message
        Accessible.role: Accessible.AlertMessage
    }
    TouchButton {
        objectName: "wiredSettingsRefresh"
        theme: card.theme
        Layout.fillWidth: true
        plain: true
        enabled: card.presentationActive && !card.applying && !request.running
        text: qsTr("다시 확인")
        label: qsTr("유선 연결 상태 다시 확인")
        onClicked: card.refresh()
    }
}
