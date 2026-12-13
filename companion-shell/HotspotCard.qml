// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "HotspotLogic.js" as Logic

// Share this computer's connection over Wi-Fi. The standalone daemon talks
// to NetworkManager (`--helper hotspot …`); without it the card stays hidden.
// A password lives only in the open form's field and in NetworkManager's
// profile: it is never saved in shell settings, a message or a log.
ColumnLayout {
    id: card
    objectName: "hotspotCard"
    required property var theme
    // The drawer is showing the Wi-Fi list.
    property bool active: false
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    readonly property bool available: daemon !== ""
    property var status: null
    property string message: ""
    property bool messageIsAlert: false
    property bool formOpen: false
    property bool passwordVisible: false
    // The saved password, shown on request while sharing; cleared on hide.
    property string sharedPassword: ""
    property string formError: ""
    // "status", "secret", "start" or "stop" while a request runs.
    property string pending: ""
    readonly property bool busy: pending !== ""
    readonly property string warning: formOpen ? Logic.warning(status) : ""
    Layout.fillWidth: true
    Layout.leftMargin: 12
    Layout.rightMargin: 12
    Layout.topMargin: 4
    Layout.bottomMargin: 6
    spacing: 6
    visible: available && active

    // Initial properties can arrive in any order (active before daemon), so
    // nothing is asked until the card is complete.
    property bool completed: false
    onActiveChanged: {
        if (!completed) return;
        if (active) refresh();
        else reset();
    }
    Component.onCompleted: {
        completed = true;
        if (active) refresh();
    }

    function reset() {
        closeForm(false);
        sharedPassword = "";
        message = "";
        messageIsAlert = false;
    }
    function run(kind, verb, environment, timeoutMs) {
        if (!available || busy) return false;
        request.timeoutMs = timeoutMs;
        pending = kind;
        if (request.startWithEnvironment([daemon, "--helper", "hotspot", verb], environment || {})) return true;
        pending = "";
        return false;
    }
    function refresh() {
        return run("status", "status", {}, 15000);
    }
    function openForm() {
        if (!status || !status.supported || status.active || busy) return;
        message = "";
        formError = "";
        passwordVisible = false;
        nameField.text = status.name;
        // A new profile starts from a generated password, shown once; a saved
        // one stays in NetworkManager until the user asks to see it.
        passwordField.text = status.saved ? "" : status.suggestedPassword;
        formOpen = true;
        nameField.forceActiveFocus();
    }
    function closeForm(restoreFocus) {
        const wasOpen = formOpen;
        formOpen = false;
        formError = "";
        passwordVisible = false;
        nameField.clear();
        passwordField.clear();
        if (wasOpen && restoreFocus && setupButton.visible) setupButton.forceActiveFocus();
    }
    function togglePassword() {
        if (passwordVisible) { passwordVisible = false; return; }
        // The field is empty for a saved profile: read it from NetworkManager.
        if (passwordField.text === "" && status && status.saved) { run("secret", "secret", {}, 60000); return; }
        passwordVisible = true;
    }
    function toggleSharedPassword() {
        if (sharedPassword !== "") { sharedPassword = ""; return; }
        run("secret", "secret", {}, 60000);
    }
    function submit() {
        if (busy || !formOpen || !status) return false;
        const saved = status.saved === true;
        const problem = Logic.nameProblem(nameField.text) || Logic.passwordProblem(passwordField.text, saved);
        if (problem !== "") {
            formError = Logic.problemMessage(problem);
            (problem.startsWith("name") ? nameField : passwordField).forceActiveFocus();
            return false;
        }
        const body = Logic.payload(nameField.text, passwordField.text, saved);
        if (body === null) return false;
        formError = "";
        message = "";
        // Polkit may ask for a password; NetworkManager then activates.
        return run("start", "start", {MARSHMALLOW_HOTSPOT_PAYLOAD: body}, 95000);
    }
    function stop() {
        if (!status || !(status.active || status.activating)) return false;
        sharedPassword = "";
        message = "";
        return run("stop", "stop", {}, 60000);
    }
    function finish(result) {
        const kind = pending;
        pending = "";
        const ok = !!result && result.ok === true;
        if (kind === "status") {
            status = ok ? Logic.status(result.value) : null;
            if (!ok || !status) { message = Logic.failure(ok ? {error: "invalid-response"} : result); messageIsAlert = true; }
            return;
        }
        if (kind === "secret") {
            const password = ok && result.value && typeof result.value.password === "string" ? result.value.password : "";
            if (ok && password !== "") {
                if (formOpen) { passwordField.text = password; passwordVisible = true; }
                else if (status && status.active) sharedPassword = password;
            } else { message = Logic.failure(result); messageIsAlert = true; }
            return;
        }
        const next = ok ? Logic.status(result.value) : null;
        if (next) status = next;
        if (kind === "start") {
            if (ok) {
                closeForm(false);
                message = qsTr("핫스팟을 켰습니다. 다른 기기에서 ‘%1’을 찾아 연결하세요.").arg(status ? status.name : "");
                messageIsAlert = false;
                if (stopButton.visible) stopButton.forceActiveFocus();
            } else {
                // Keep the form so the user can try again; nothing is retried.
                formError = Logic.failure(result);
            }
        } else if (kind === "stop") {
            message = ok ? qsTr("핫스팟을 껐습니다. 저장된 Wi-Fi에 다시 연결합니다.") : Logic.failure(result);
            messageIsAlert = !ok;
            if (ok && setupButton.visible) setupButton.forceActiveFocus();
        }
    }

    BridgeProcess {
        id: request
        objectName: "hotspotRequest"
        daemon: card.daemon
        onFinished: result => card.finish(result)
    }

    Text {
        objectName: "hotspotTitle"
        Layout.fillWidth: true
        text: qsTr("핫스팟")
        textFormat: Text.PlainText
        font.family: card.theme.fontFamily
        font.variableAxes: card.theme.fontAxes(Font.DemiBold)
        font.pixelSize: card.theme.typeScale.control
        color: card.theme.ink
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    Text {
        objectName: "hotspotSummary"
        Layout.fillWidth: true
        text: card.status && !card.status.supported ? Logic.reasonText(card.status) : Logic.summary(card.status, card.pending)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: card.theme.fontFamily
        font.variableAxes: card.theme.fontAxes(Font.Normal)
        font.pixelSize: card.theme.typeScale.caption
        color: card.theme.secondary
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }

    // Sharing: how to join, the password on request, and the way out.
    Text {
        objectName: "hotspotJoinHint"
        visible: !!card.status && card.status.active
        Layout.fillWidth: true
        text: visible ? qsTr("다른 기기의 Wi-Fi 목록에서 ‘%1’을 고르고 암호를 입력하세요.").arg(card.status.name) : ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: card.theme.fontFamily
        font.variableAxes: card.theme.fontAxes(Font.Normal)
        font.pixelSize: card.theme.typeScale.caption
        color: card.theme.ink
    }
    Text {
        objectName: "hotspotSharedPassword"
        visible: card.sharedPassword !== ""
        Layout.fillWidth: true
        text: qsTr("암호: %1").arg(card.sharedPassword)
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
        font.family: card.theme.fontFamily
        font.variableAxes: card.theme.fontAxes(Font.DemiBold)
        font.pixelSize: card.theme.typeScale.body
        color: card.theme.ink
        Accessible.role: Accessible.StaticText
        Accessible.name: text
    }
    RowLayout {
        visible: !!card.status && (card.status.active || card.status.activating)
        Layout.fillWidth: true
        spacing: 6
        TouchButton {
            objectName: "hotspotRevealShared"
            theme: card.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            baseHeight: 48
            plain: true
            visible: !!card.status && card.status.active
            enabled: !card.busy
            text: card.sharedPassword !== "" ? qsTr("암호 숨김") : qsTr("암호 보기")
            label: card.sharedPassword !== "" ? qsTr("핫스팟 암호 숨기기") : qsTr("핫스팟 암호 보기")
            onClicked: card.toggleSharedPassword()
        }
        TouchButton {
            id: stopButton
            objectName: "hotspotStop"
            theme: card.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            baseHeight: 48
            text: card.pending === "stop" ? qsTr("끄는 중…") : qsTr("핫스팟 끄기")
            label: qsTr("핫스팟 끄기")
            enabled: !card.busy
            onClicked: card.stop()
        }
    }

    TouchButton {
        id: setupButton
        objectName: "hotspotSetup"
        theme: card.theme
        Layout.fillWidth: true
        baseHeight: 48
        visible: !!card.status && card.status.supported && !card.status.active && !card.status.activating && !card.formOpen
        enabled: !card.busy
        text: qsTr("핫스팟 켜기…")
        label: qsTr("핫스팟 이름과 암호를 확인하고 켜기")
        onClicked: card.openForm()
    }

    ColumnLayout {
        objectName: "hotspotForm"
        visible: card.formOpen
        Layout.fillWidth: true
        spacing: 6
        // Escape closes the form, never the sheet around it.
        Keys.onEscapePressed: event => { event.accepted = true; card.closeForm(true); }
        ToolField {
            id: nameField
            objectName: "hotspotName"
            theme: card.theme
            label: qsTr("핫스팟 이름")
            placeholderText: qsTr("핫스팟 이름")
            maximumLength: 32
            enabled: !card.busy
            inputMethodHints: Qt.ImhNoPredictiveText
            onTextEdited: card.formError = ""
            Keys.onReturnPressed: event => { event.accepted = true; card.submit(); }
            Keys.onEnterPressed: event => { event.accepted = true; card.submit(); }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            ToolField {
                id: passwordField
                objectName: "hotspotPassword"
                theme: card.theme
                label: qsTr("핫스팟 암호")
                placeholderText: card.status && card.status.saved ? qsTr("저장된 암호 사용") : qsTr("8자 이상")
                maximumLength: 63
                echoMode: card.passwordVisible ? TextInput.Normal : TextInput.Password
                inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    | (card.passwordVisible ? 0 : Qt.ImhHiddenText)
                enabled: !card.busy
                Accessible.description: card.formError || qsTr("영문, 숫자, 기호 8~63자")
                onTextEdited: card.formError = ""
                Keys.onReturnPressed: event => { event.accepted = true; card.submit(); }
                Keys.onEnterPressed: event => { event.accepted = true; card.submit(); }
            }
            TouchButton {
                objectName: "hotspotPasswordToggle"
                theme: card.theme
                plain: true
                baseHeight: 52
                enabled: !card.busy
                text: card.passwordVisible ? qsTr("숨김") : qsTr("보기")
                label: card.passwordVisible ? qsTr("핫스팟 암호 숨기기") : qsTr("핫스팟 암호 보기")
                onClicked: card.togglePassword()
            }
        }
        Text {
            objectName: "hotspotWarning"
            visible: card.warning !== ""
            Layout.fillWidth: true
            text: card.warning
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.family: card.theme.fontFamily
            font.variableAxes: card.theme.fontAxes(Font.Normal)
            font.pixelSize: card.theme.typeScale.caption
            color: card.theme.ink
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }
        Text {
            objectName: "hotspotFormError"
            visible: text !== ""
            Layout.fillWidth: true
            text: card.formError
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            font.family: card.theme.fontFamily
            font.variableAxes: card.theme.fontAxes(Font.Normal)
            font.pixelSize: card.theme.typeScale.caption
            color: card.theme.berry
            Accessible.role: Accessible.AlertMessage
            Accessible.name: text
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            TouchButton {
                objectName: "hotspotCancel"
                theme: card.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                plain: true
                text: qsTr("취소")
                label: qsTr("핫스팟 켜기 취소")
                enabled: !card.busy
                onClicked: card.closeForm(true)
            }
            TouchButton {
                objectName: "hotspotStart"
                theme: card.theme
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                baseHeight: 48
                accent: true
                text: card.pending === "start" ? qsTr("켜는 중…")
                    : card.warning !== "" ? qsTr("연결 끊고 켜기") : qsTr("핫스팟 켜기")
                label: card.warning !== "" ? qsTr("지금 Wi-Fi 연결을 끊고 핫스팟 켜기") : qsTr("핫스팟 켜기")
                enabled: !card.busy && nameField.text !== ""
                onClicked: card.submit()
            }
        }
    }

    Text {
        objectName: "hotspotMessage"
        visible: text !== ""
        Layout.fillWidth: true
        text: card.message
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        font.family: card.theme.fontFamily
        font.variableAxes: card.theme.fontAxes(Font.Normal)
        font.pixelSize: card.theme.typeScale.caption
        color: card.messageIsAlert ? card.theme.berry : card.theme.secondary
        Accessible.role: card.messageIsAlert ? Accessible.AlertMessage : Accessible.StaticText
        Accessible.name: text
    }
    TouchButton {
        objectName: "hotspotRetry"
        theme: card.theme
        Layout.fillWidth: true
        baseHeight: 48
        plain: true
        visible: !card.status && !card.busy && card.message !== ""
        text: qsTr("다시 확인")
        label: qsTr("핫스팟 상태 다시 확인")
        onClicked: card.refresh()
    }
}
