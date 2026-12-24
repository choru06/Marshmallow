// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "design.js" as Design
import "KeyringLogic.js" as Logic

// Whether the Secret Service (GNOME Keyring, KWallet, KeePassXC …) answers and
// which of its collections are locked. It reads only while shown or on
// 다시 확인 (`--helper keyring-status`). An open collection can be locked
// after a confirmation (`--helper keyring-lock ID --confirm`), and the state
// the daemon reads back afterwards is what is shown. Nothing is unlocked,
// listed or read here: no item, attribute or secret.
Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presented: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || "marshmallow-daemon"
    property int generation: 0
    property var snapshot: null
    property string failure: ""
    property string message: ""
    // The collection awaiting 잠그기 확인; a card-local choice, never queued.
    property string confirmId: ""
    readonly property var confirmRow: Logic.lockable(snapshot, confirmId)
    readonly property bool busy: request.running
    readonly property bool absent: snapshot?.state === "absent"

    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentedChanged: if (ready) resetPresentation()
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        snapshot = null;
        failure = "";
        message = "";
        confirmId = "";
        if (presented) refresh();
    }
    function run(mode, args) {
        if (!presented || busy) return false;
        request.generation = generation;
        request.mode = mode;
        return request.start([daemon, "--helper"].concat(args));
    }
    function refresh() {
        confirmId = "";
        failure = "";
        message = "";
        if (run("status", ["keyring-status"])) return true;
        if (!busy) {
            failure = "start";
            message = Logic.failureText("", "");
        }
        return false;
    }
    function chooseLock(id) {
        if (!presented || busy || !Logic.lockable(snapshot, id)) return false;
        confirmId = id;
        message = "";
        return true;
    }
    function keepOpen() { confirmId = ""; }
    function confirmLock() {
        const row = Logic.lockable(snapshot, confirmId);
        confirmId = "";
        if (!presented || busy || !row) return false;
        request.label = row.label;
        request.target = row.id;
        message = qsTr("잠그는 중…");
        if (run("lock", ["keyring-lock", row.id, "--confirm"])) return true;
        message = Logic.failureText("", "");
        return false;
    }

    BridgeProcess {
        id: request
        objectName: "keyringRequest"
        // The daemon allows a lock and its read back 25 seconds.
        timeoutMs: mode === "lock" ? 30000 : 12000
        property int generation: -1
        property string mode: ""
        property string target: ""
        property string label: ""
        onFinished: result => {
            if (!card.presented) return;
            if (generation !== card.generation) {
                Qt.callLater(card.refresh);
                return;
            }
            // A refusal can still carry the state as it reads now.
            const observed = result.value !== undefined ? Logic.observed(result.value) : null;
            if (mode === "lock") {
                card.snapshot = observed;
                card.message = result.ok === true ? Logic.lockedText(observed, target, label)
                    : Logic.failureText(result.error, result.message);
                refreshButton.forceActiveFocus(Qt.OtherFocusReason);
                return;
            }
            card.snapshot = result.ok === true ? observed : null;
            card.failure = card.snapshot ? "" : result.ok === true ? "invalid" : String(result.error || "");
            if (card.failure !== "") card.message = Logic.failureText(result.error, result.message);
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: Design.spacing[2]
        spacing: Design.spacing[1]
        ToolLabel {
            objectName: "keyringSummary"
            theme: card.theme
            heading: !!card.snapshot && !card.absent
            visible: text !== ""
            text: card.busy && !card.snapshot && card.message === "" ? qsTr("키 저장소를 확인하는 중…")
                : Logic.summaryText(card.snapshot)
        }
        Repeater {
            model: card.snapshot && !card.absent ? card.snapshot.collections : []
            ColumnLayout {
                id: collection
                required property int index
                required property var modelData
                readonly property bool confirming: card.confirmRow !== null && card.confirmRow.id === collection.modelData.id
                objectName: "keyringRow-" + index
                Layout.fillWidth: true
                Layout.topMargin: Design.spacing[1]
                spacing: Design.spacing[1]
                ToolLabel {
                    objectName: "keyringName-" + collection.index
                    theme: card.theme
                    color: card.theme.ink
                    wrapMode: Text.WrapAnywhere
                    text: Logic.rowName(collection.modelData)
                }
                ToolLabel {
                    objectName: "keyringState-" + collection.index
                    theme: card.theme
                    text: Logic.stateText(collection.modelData)
                }
                TouchButton {
                    id: lockOpener
                    objectName: "keyringLock-" + collection.index
                    theme: card.theme
                    Layout.fillWidth: true
                    plain: true
                    visible: !collection.modelData.locked && !collection.confirming
                    enabled: card.presented && !card.busy && card.confirmId === ""
                    text: qsTr("잠그기")
                    label: qsTr("%1 키 저장소 잠그기").arg(collection.modelData.label)
                    onClicked: if (card.chooseLock(collection.modelData.id))
                        Qt.callLater(() => keepButton.forceActiveFocus(Qt.OtherFocusReason))
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    visible: collection.confirming
                    spacing: Design.spacing[1]
                    ToolLabel {
                        objectName: "keyringConfirmText-" + collection.index
                        theme: card.theme
                        color: card.theme.ink
                        text: qsTr("‘%1’ 키 저장소를 잠글까요? 이 저장소를 쓰는 앱은 다시 열 때까지 저장된 암호를 쓰지 못합니다. 여기서는 다시 열 수 없습니다.")
                            .arg(collection.modelData.label)
                    }
                    TouchButton {
                        id: keepButton
                        objectName: "keyringKeep-" + collection.index
                        theme: card.theme
                        Layout.fillWidth: true
                        text: qsTr("그대로 두기")
                        onClicked: {
                            card.keepOpen();
                            Qt.callLater(() => lockOpener.forceActiveFocus(Qt.OtherFocusReason));
                        }
                        Keys.onEscapePressed: click()
                    }
                    TouchButton {
                        objectName: "keyringConfirm-" + collection.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: card.presented && !card.busy
                        text: qsTr("잠그기 확인")
                        label: qsTr("%1 키 저장소 잠그기 확인").arg(collection.modelData.label)
                        onClicked: card.confirmLock()
                        Keys.onEscapePressed: keepButton.click()
                    }
                }
            }
        }
        TouchButton {
            id: refreshButton
            objectName: "keyringRefresh"
            theme: card.theme
            Layout.fillWidth: true
            plain: true
            enabled: card.presented && !card.busy
            text: qsTr("다시 확인")
            label: qsTr("키 저장소 다시 확인")
            onClicked: card.refresh()
        }
        ToolLabel {
            objectName: "keyringMessage"
            theme: card.theme
            visible: text !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
