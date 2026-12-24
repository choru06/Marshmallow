// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "HangulInputLogic.js" as Logic

// Whether Korean can be typed in this session, said in the guide a new user
// is sent to. The standalone daemon's `hangul-input` helper does the looking;
// the one change it offers (append the hangul engine to fcitx5's current
// list) and its way back are each a single tap, and so is switching on an
// installed fcitx5 that is not running. Without that daemon, or while nothing
// is known, the card is not there at all.
Group {
    id: card
    objectName: "hangulInputNotice"
    // True while the guide is on screen: each showing looks once.
    property bool wanted: false
    property string daemon: Quickshell.env("MARSHMALLOW_DAEMON") || ""
    readonly property bool supported: daemon.length > 0
    // Logic.reduce() of every reply so far.
    property var known: Logic.start
    // "status", "check", "after", "add", "restore" or "start" while the helper runs.
    property string pending: ""
    readonly property bool busy: pending !== ""
    readonly property var notice: Logic.notice(known)
    readonly property var shown: notice || Logic.blank
    visible: notice !== null

    function ask(kind) {
        if (busy || !supported) return false;
        const seen = known.status;
        let list = null;
        if (kind === "add") {
            if (!seen || !seen.canAdd) return false;
            list = Logic.expected(seen);
        } else if (kind === "restore") {
            if (!known.undo) return false;
            list = JSON.stringify(known.undo);
        } else if (kind === "start") {
            // Only what the card offers: an installed fcitx5 that is not running.
            if (!seen || seen.state !== "framework-missing" || !seen.installed) return false;
        }
        const verb = kind === "add" || kind === "restore" || kind === "start" ? kind : "status";
        const command = Logic.command(daemon, verb, list);
        // Reading a property for the first time evaluates its binding, and a
        // change handler it runs may have asked meanwhile: that request stays.
        if (!command || busy) return false;
        pending = kind;
        if (!helper.start(command)) {
            pending = "";
            return false;
        }
        return true;
    }
    function accept(result) {
        const kind = pending;
        if (kind === "") return;
        pending = "";
        const next = Logic.reduce(known, kind, result);
        known = next;
        // A refusal that did not say what is true now is followed by one look.
        if (next.look) ask("after");
    }
    function look() {
        if (wanted) ask("status");
    }
    onWantedChanged: look()
    onSupportedChanged: look()
    Component.onCompleted: look()

    BridgeProcess {
        id: helper
        objectName: "hangulInputRequest"
        // The helper bounds itself at 13 s; this only covers one that hangs.
        timeoutMs: 20000
        onFinished: result => card.accept(result)
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 16
        spacing: 6
        Text {
            objectName: "hangulInputTitle"
            Layout.fillWidth: true
            text: card.shown.title
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: card.theme.ink
            font.family: card.theme.fontFamily
            font.variableAxes: card.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: card.theme.typeScale.control
            Accessible.role: Accessible.Heading
            Accessible.name: text
        }
        Text {
            objectName: "hangulInputBody"
            Layout.fillWidth: true
            text: card.shown.body
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            color: card.theme.ink
            font.family: card.theme.fontFamily
            font.variableAxes: card.theme.fontAxes(Font.Normal)
            font.pixelSize: card.theme.typeScale.caption + 1
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        ToolLabel {
            objectName: "hangulInputNote"
            theme: card.theme
            visible: text.length > 0
            text: card.shown.note
            Accessible.role: Accessible.AlertMessage
        }
        TouchButton {
            objectName: "hangulInputAction"
            theme: card.theme
            Layout.fillWidth: true
            Layout.topMargin: 4
            visible: card.shown.action !== ""
            text: card.shown.actionLabel
            label: card.shown.actionName
            accent: card.shown.action === "add" || card.shown.action === "start"
            enabled: !card.busy
            disabledReason: card.pending === "start" ? "켜는 중이에요." : "확인하는 중이에요."
            onClicked: card.ask(card.shown.action)
        }
    }
}
