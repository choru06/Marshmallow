// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "SettingIntent.js" as Intent

Group {
    id: card
    property bool requested: false
    property bool ready: false
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    property int generation: 0
    property var snapshot: null
    property string choice: ""
    property string message: ""
    readonly property bool busy: request.running
    readonly property var factors: [
        {id:"", label:qsTr("확대 배율 선택")},
        {id:"1", label:"100%"},
        {id:"1.25", label:"125%"},
        {id:"1.5", label:"150%"},
        {id:"2", label:"200%"},
        {id:"2.5", label:"250%"},
        {id:"3", label:"300%"}
    ]

    function valid(value) {
        return !!value && typeof value.factor === "number" && Number.isFinite(value.factor)
            && value.factor >= 1 && value.factor <= 100;
    }
    function start(target) {
        if (!presentationActive || busy) return false;
        const args = ["python3", "-B", Quickshell.shellPath("bridge.py"), "magnifier"];
        if (target !== "") {
            if (!snapshot || !factors.some(row => row.id === target)
                    || Number(target) === snapshot.factor) return false;
            args.push(target, String(snapshot.factor));
        }
        request.generation = generation;
        request.target = target;
        choice = "";
        message = target ? qsTr("확대 배율 변경 중…") : qsTr("확인하는 중…");
        if (request.start(args)) return true;
        snapshot = null;
        message = qsTr("요청을 시작하지 못했습니다. 새로 고침하세요.");
        return false;
    }
    Component.onCompleted: { ready = true; resetPresentation(); }
    onPresentationActiveChanged: if (ready) resetPresentation()
    function resetPresentation() {
        generation = generation === 2147483647 ? 0 : generation + 1;
        snapshot = null;
        choice = "";
        message = "";
        if (presentationActive && !busy) start("");
    }
    BridgeProcess {
        id: request
        objectName: "magnifierRequest"
        timeoutMs: 25000
        property int generation: -1
        property string target: ""
        onFinished: result => {
            if (!card.presentationActive) return;
            if (generation !== card.generation) {
                Qt.callLater(() => card.start(""));
                return;
            }
            const observed = card.valid(result.value) ? result.value : null;
            card.snapshot = observed;
            card.choice = "";
            if (!result.ok || !observed || (target !== "" && observed.factor !== Number(target))) {
                card.message = result.message || qsTr("확대 배율을 확인하지 못했습니다. 새로 고침하세요.");
                return;
            }
            card.message = target ? qsTr("확대 배율을 변경했습니다.") : "";
        }
    }

    // The release belongs to the action shown at the start of contact.
    component ObservedButton: TouchButton {
        property string intent: ""
        property string heldIntent: ""
        property bool invalidated: false
        signal accepted()
        onIntentChanged: if (heldIntent !== "" && heldIntent !== intent) invalidated = true
        onPressed: { heldIntent = intent; invalidated = intent === ""; }
        onCanceled: { heldIntent = ""; invalidated = false; }
        onClicked: {
            const valid = Intent.accepts(heldIntent,intent,invalidated);
            heldIntent = "";
            invalidated = false;
            if (valid && enabled && visible) accepted();
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            text: qsTr("포인터 주변을 확대합니다. 화면 해상도나 앱의 글자 크기는 바뀌지 않습니다.")
        }
        ToolLabel {
            theme: card.theme
            heading: true
            text: qsTr("복귀 단축키: Super + Alt + 0")
        }
        ToolLabel {
            theme: card.theme
            text: qsTr("화면을 찾기 어려울 때 단축키를 누르면 100%로 돌아갑니다. 현재 로그인에만 적용됩니다.")
        }
        ToolLabel {
            objectName: "magnifierCurrent"
            theme: card.theme
            heading: true
            text: card.snapshot ? qsTr("확인한 배율: %1%").arg(Math.round(card.snapshot.factor * 100))
                : qsTr("현재 배율: 확인되지 않음")
        }
        ObservedButton {
            objectName: "magnifierReset"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("100%로 복귀")
            enabled: card.presentationActive && !card.busy && !!card.snapshot && card.snapshot.factor !== 1
            intent: Intent.intent(card.generation,"magnifier","1",card.snapshot ? card.snapshot.factor : null,enabled && visible)
            onAccepted: card.start("1")
        }
        ToolChoice {
            objectName: "magnifierChoice"
            theme: card.theme
            label: qsTr("확대 배율")
            model: card.factors
            currentIndex: Math.max(0, card.factors.findIndex(row => row.id === card.choice))
            enabled: card.presentationActive && !card.busy && !!card.snapshot
            onActivated: card.choice = currentValue
        }
        ObservedButton {
            objectName: "magnifierApply"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("확대 배율 적용")
            enabled: card.presentationActive && !card.busy && !!card.snapshot && card.choice !== ""
                && Number(card.choice) !== card.snapshot.factor
            intent: Intent.intent(card.generation,"magnifier",card.choice,card.snapshot ? card.snapshot.factor : null,enabled && visible)
            onAccepted: card.start(card.choice)
        }
        TouchButton {
            objectName: "magnifierRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("새로 고침")
            enabled: card.presentationActive && !card.busy
            onClicked: card.start("")
        }
        ToolLabel {
            objectName: "magnifierMessage"
            theme: card.theme
            visible: card.message !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
    }
}
