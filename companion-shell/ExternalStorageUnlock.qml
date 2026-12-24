// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "standalone/StandaloneLogic.js" as Standalone

// The passphrase of one locked container. It is typed into a masked field,
// written once to the daemon helper's private stdin pipe and dropped: never
// placed in argv, the environment, a log or a setting, and never retried.
ColumnLayout {
    id: form
    required property var theme
    // Only the standalone daemon answers this request.
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    // Another storage request holds the panel.
    property bool blocked: false
    // The helper's own limits: the passphrase line, a polkit prompt, then mounting.
    property int timeoutMs: 110000
    property var target: null
    property string error: ""
    property bool accept: false
    // Held only from submit until the helper has started and been given it.
    property string pending: ""
    readonly property bool running: accept || worker.running
    property alias field: passphrase
    signal finished(var outcome)
    signal closed()

    visible: target !== null
    Layout.fillWidth: true
    spacing: 6
    // Escape from the field or a button closes the form, never the panel.
    Keys.onEscapePressed: event => { event.accepted = true; form.cancel(); }

    // clear() can be undone, which would bring a passphrase back. Assigning
    // text drops the undo history, but not when the field is already empty.
    function wipe() {
        passphrase.text = " ";
        passphrase.text = "";
    }
    function open(row) {
        if (running || blocked || !row || row.locked !== true || !row.unlockToken) return false;
        target = row;
        error = "";
        wipe();
        Qt.callLater(() => { if (form.target) passphrase.forceActiveFocus(Qt.OtherFocusReason); });
        return true;
    }
    // Also used when the panel closes: a late reply is ignored.
    function close() {
        accept = false;
        pending = "";
        // A helper still waiting for the line gets none.
        if (worker.running) worker.stdinEnabled = false;
        wipe();
        error = "";
        target = null;
        deadline.stop();
        drain.stop();
        closed();
    }
    function cancel() {
        if (!accept) close();
    }
    function submit() {
        if (running || blocked || !target || !daemon) return;
        const problem = Standalone.passphraseProblem(passphrase.text);
        if (problem !== "") {
            error = problem === "empty" ? qsTr("암호를 입력하세요.")
                : problem === "long" ? qsTr("암호가 너무 깁니다. 512바이트까지 입력할 수 있습니다.")
                : qsTr("암호에 쓸 수 없는 문자가 있습니다.");
            passphrase.forceActiveFocus(Qt.OtherFocusReason);
            return;
        }
        pending = passphrase.text + "\n";
        // The field is cleared at once, before the helper even starts.
        wipe();
        error = "";
        worker.reply = "";
        worker.outputDone = false;
        worker.exitDone = false;
        worker.code = -1;
        worker.command = [daemon, "--helper", "unlock-external-storage", target.device, target.unlockToken];
        worker.stdinEnabled = true;
        accept = true;
        deadline.restart();
        worker.running = true;
    }
    function deliver() {
        if (!accept || pending === "") return;
        try { worker.write(pending); } catch (_) {}
        pending = "";
        // Closing stdin flushes the line and gives the helper its EOF.
        worker.stdinEnabled = false;
    }
    function complete() {
        if (!accept) return;
        drain.stop();
        let result = null;
        try { result = JSON.parse(worker.reply); } catch (_) {}
        worker.reply = "";
        const valid = result !== null && typeof result === "object" && !Array.isArray(result) && typeof result.ok === "boolean";
        // Keep the helper's own refusal on a normal error exit; never accept ok from a failed helper.
        if (!valid || (worker.code !== 0 && result.ok)) result = {ok: false, error: "process-exit"};
        finish(result);
    }
    function checkLaunch() {
        if (accept && !worker.running && !worker.exitDone) finish({ok: false, error: "process-exit"});
    }
    function expire() {
        if (!accept) return;
        if (worker.running) {
            const pid = worker.processId;
            if (Number.isSafeInteger(pid) && pid > 0) worker.signal(9);
            else worker.running = false;
        }
        finish({ok: false, error: "timeout"});
    }
    function finish(result) {
        accept = false;
        pending = "";
        deadline.stop();
        drain.stop();
        const outcome = Standalone.externalStorageOutcome("unlock", result, target);
        if (outcome.keepForm && target) {
            // One attempt per press: the user decides whether to try again.
            error = outcome.message;
            Qt.callLater(() => { if (form.target) passphrase.forceActiveFocus(Qt.OtherFocusReason); });
            return;
        }
        target = null;
        error = "";
        finished(outcome);
    }

    Text {
        objectName: "externalUnlockTitle"
        Layout.fillWidth: true
        text: form.target ? qsTr("‘%1’ 잠금 해제").arg(form.target.label) : ""
        textFormat: Text.PlainText
        wrapMode: Text.WrapAnywhere
        color: form.theme.ink
        font.family: form.theme.fontFamily
        font.variableAxes: form.theme.fontAxes(Font.DemiBold)
        font.pixelSize: form.theme.typeScale.control
        Accessible.role: Accessible.Heading
        Accessible.name: text
    }
    Text {
        Layout.fillWidth: true
        text: qsTr("암호는 저장하지 않으며 한 번만 확인합니다.")
        wrapMode: Text.Wrap
        color: form.theme.secondary
        font.family: form.theme.fontFamily
        font.pixelSize: form.theme.typeScale.caption
    }
    ToolField {
        id: passphrase
        objectName: "externalUnlockPassphrase"
        theme: form.theme
        label: form.target ? qsTr("%1 암호").arg(form.target.label) : qsTr("암호")
        placeholderText: qsTr("암호")
        echoMode: TextInput.Password
        maximumLength: 512
        inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase | Qt.ImhHiddenText
        enabled: !form.running
        Accessible.description: form.error
        onTextEdited: form.error = ""
        Keys.onReturnPressed: event => { event.accepted = true; form.submit(); }
        Keys.onEnterPressed: event => { event.accepted = true; form.submit(); }
    }
    Text {
        objectName: "externalUnlockError"
        visible: text !== ""
        Layout.fillWidth: true
        text: form.error
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: form.theme.berry
        font.family: form.theme.fontFamily
        font.pixelSize: form.theme.typeScale.caption
        Accessible.role: Accessible.AlertMessage
        Accessible.name: text
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 6
        TouchButton {
            objectName: "externalUnlockCancel"
            theme: form.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            baseHeight: 48
            plain: true
            text: qsTr("취소")
            label: qsTr("암호 입력 취소")
            enabled: !form.accept
            onClicked: form.cancel()
        }
        TouchButton {
            objectName: "externalUnlockSubmit"
            theme: form.theme
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            baseHeight: 48
            accent: true
            text: form.running ? qsTr("여는 중…") : qsTr("잠금 해제")
            label: form.target ? qsTr("%1 잠금 해제").arg(form.target.label) : qsTr("잠금 해제")
            enabled: !form.running && !form.blocked && form.daemon !== "" && passphrase.text !== ""
            onClicked: form.submit()
        }
    }

    Process {
        id: worker
        objectName: "externalUnlockWorker"
        stdinEnabled: false
        property string reply: ""
        property bool outputDone: false
        property bool exitDone: false
        property int code: -1
        stdout: StdioCollector {
            onStreamFinished: {
                if (!form.accept || worker.outputDone) return;
                worker.reply = text;
                worker.outputDone = true;
                if (worker.exitDone) form.complete();
            }
        }
        onStarted: form.deliver()
        onRunningChanged: if (!worker.running && form.accept && !worker.exitDone) Qt.callLater(form.checkLaunch)
        onExited: (exitCode, exitStatus) => {
            if (!form.accept || worker.exitDone) return;
            worker.code = exitStatus === 0 ? exitCode : -1;
            worker.exitDone = true;
            form.pending = "";
            if (worker.outputDone) form.complete();
            else drain.restart();
        }
    }
    Timer {
        id: drain
        interval: 500
        onTriggered: form.complete()
    }
    Timer {
        id: deadline
        interval: form.timeoutMs
        onTriggered: form.expire()
    }
}
