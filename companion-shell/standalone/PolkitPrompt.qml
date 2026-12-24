// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import ".." as Shell
import "../icons/Fluent.js" as Fluent
import "PolkitLogic.js" as Logic

// The polkit authentication dialog's content, without the layer-shell window
// (PolkitAgentHost.qml owns that), so it can be exercised with a stand-in
// flow. `flow` is Quickshell.Services.Polkit's AuthFlow, or null.
//
// The response never leaves the field except through flow.submit(): it is
// not logged, not kept in a property and the field is cleared on submit,
// failure, cancellation, completion and whenever the flow changes.
//
// The dialog has an on-screen keyboard of its own, like the lock screen. The
// keyboard for ordinary apps cannot serve here: this dialog covers its
// button and holds the keyboard focus. The keys edit the response field in
// place, so what is typed with them takes the same one way out.
FocusScope {
    id: prompt
    objectName: "polkitPrompt"
    required property var theme
    property var flow: null
    // The window shows this only while a request is live.
    property bool shown: !!flow
    // Wrong responses for the current flow.
    property int failures: 0
    // Submitted and waiting for polkit's next prompt or its verdict.
    property bool waiting: false
    // Only a response typed for the current prompt may be submitted.
    property int promptRevision: 0
    // A revision change notifies observers before the old field is cleared.
    // No action may use that transitional presentation.
    readonly property var responseGate: ({retiring:0})

    // The exit pose may remain visible after the request is retired.
    readonly property bool liveRequest: Logic.dialogShown(shown, flow)
    readonly property bool responseRequired: liveRequest && flow.isResponseRequired === true
    readonly property bool canSubmit: liveRequest && Logic.canSubmit(flow, field.text, waiting)
    readonly property var notice: flow ? Logic.feedback(failures, flow.supplementaryMessage, flow.supplementaryIsError)
                                       : Logic.feedback(0, "", false)
    readonly property bool settling: revealPose.running
    readonly property bool narrow: width < 400
    // The dialog's own on-screen keyboard: opened by the button under the
    // field, kept through wrong tries, closed with the request.
    property bool keyboardOpen: false
    readonly property bool keyboardUsable: responseRequired && !waiting
    // What the open keyboard takes from the bottom of the dialog.
    readonly property real keyboardInset: touchKeyboard.height > 0 ? touchKeyboard.height + 8 : 0
    onKeyboardInsetChanged: Qt.callLater(prompt.revealResponse)

    function clearResponse() {
        field.clear();
    }
    function retireResponse() {
        ++responseGate.retiring;
        try {
            ++promptRevision;
            clearResponse();
        } finally { --responseGate.retiring; }
    }
    function promptChanged() {
        retireResponse();
        if (liveRequest && flow && flow.isResponseRequired === true) {
            waiting = false;
            focusField();
        }
    }
    function focusField() {
        if (!liveRequest) return;
        const target = field.enabled ? field : cancelButton;
        // A control that was unavailable can keep its focus flag without the
        // keyboard focus itself; asking again would then change nothing.
        if (target.focus && !target.activeFocus) target.focus = false;
        target.forceActiveFocus(Qt.OtherFocusReason);
    }
    function toggleKeyboard() {
        if (!liveRequest) return;
        keyboardOpen = !keyboardOpen;
        focusField();
        // One keyboard at a time: an input method's own panel steps back.
        if (keyboardOpen) Qt.inputMethod.hide();
    }
    // The keyboard takes room from the dialog; on a short screen the content
    // scrolls, and the field being typed into has to stay in view.
    function revealResponse() {
        if (!scroller.interactive) return;
        const top = field.mapToItem(content, 0, 0).y;
        const bottom = top + field.height;
        const limit = Math.max(0, scroller.contentHeight - scroller.height);
        if (top < scroller.contentY) scroller.contentY = Math.max(0, top);
        else if (bottom > scroller.contentY + scroller.height) scroller.contentY = Math.min(limit, bottom - scroller.height);
    }
    function challengeCurrent(current, revision, identity, inputPrompt, echo) {
        return liveRequest && prompt.flow === current && promptRevision === revision
            && current.selectedIdentity === identity && current.inputPrompt === inputPrompt
            && current.responseVisible === echo && current.isResponseRequired === true;
    }
    function submit() {
        if (responseGate.retiring || !canSubmit) return false;
        const current = prompt.flow;
        const revision = promptRevision;
        const identity = current.selectedIdentity;
        const inputPrompt = current.inputPrompt;
        const echo = current.responseVisible;
        const response = field.text;
        clearResponse();
        if (waiting || !challengeCurrent(current, revision, identity, inputPrompt, echo)) return false;
        waiting = true;
        // waitingChanged can synchronously retire the challenge too.
        if (!waiting || !challengeCurrent(current, revision, identity, inputPrompt, echo)) return false;
        current.submit(response);
        return true;
    }
    function cancel() {
        if (responseGate.retiring) return;
        const current = prompt.flow;
        const revision = promptRevision;
        clearResponse();
        if (!liveRequest || prompt.flow !== current || promptRevision !== revision) return;
        waiting = false;
        if (!liveRequest || prompt.flow !== current || promptRevision !== revision) return;
        current.cancelAuthenticationRequest();
    }
    function chooseNextIdentity() {
        if (responseGate.retiring || !liveRequest) return false;
        const current = prompt.flow;
        const revision = promptRevision;
        const next = Logic.nextIdentity(current);
        if (!next) return false;
        clearResponse();
        if (!liveRequest || prompt.flow !== current || promptRevision !== revision) return false;
        waiting = false;
        if (!liveRequest || prompt.flow !== current || promptRevision !== revision || Logic.nextIdentity(current)!==next) return false;
        current.selectedIdentity = next;
        focusField();
        return true;
    }

    component AuthActionButton: Shell.TouchButton {
        id: guarded
        readonly property var currentRevision: Logic.actionRevision(prompt.liveRequest,enabled,visible,prompt.promptRevision)
        property var heldAction: null
        signal acceptedAction()
        onPressed: heldAction=Logic.beginAction(currentRevision)
        onCurrentRevisionChanged: heldAction=Logic.observeAction(heldAction,currentRevision)
        onCanceled: heldAction=null
        onClicked: {
            const allowed=Logic.acceptsAction(heldAction,currentRevision);
            heldAction=null;
            if (allowed) acceptedAction();
        }
    }

    function resetFlow() {
        retireResponse();
        failures = 0;
        waiting = false;
        if (flow) Qt.callLater(prompt.focusField);
    }
    function authenticationFailed() {
        retireResponse();
        failures += 1;
        waiting = false;
        focusField();
    }
    onFlowChanged: resetFlow()
    onShownChanged: {
        if (shown) Qt.callLater(prompt.focusField);
        else retireResponse();
    }
    onLiveRequestChanged: {
        if (liveRequest) return;
        retireResponse();
        // The next request starts without the keyboard, as the first one did.
        keyboardOpen = false;
    }
    Component.onDestruction: clearResponse()

    Connections {
        target: prompt.flow
        ignoreUnknownSignals: true
        function onAuthenticationFailed() {
            prompt.authenticationFailed();
        }
        // A PAM conversation can replace the challenge without replacing
        // AuthFlow. Clear the field even if the new prompt is still required.
        function onIsResponseRequiredChanged() { prompt.promptChanged(); }
        function onInputPromptChanged() { prompt.promptChanged(); }
        function onResponseVisibleChanged() { prompt.promptChanged(); }
        function onSelectedIdentityChanged() { prompt.promptChanged(); }
        function onIsCompletedChanged() {
            if (prompt.flow && prompt.flow.isCompleted === true) {
                prompt.waiting = false;
                prompt.clearResponse();
            }
        }
        function onAuthenticationRequestCancelled() {
            prompt.waiting = false;
            prompt.clearResponse();
        }
    }

    Keys.onEscapePressed: event => {
        event.accepted = true;
        prompt.cancel();
    }

    Shell.MotionStyle { id: motion; theme: prompt.theme; channel: "sheet" }

    // A quiet veil. A stray tap must not cancel an authentication request.
    Rectangle {
        anchors.fill: parent
        color: prompt.theme.ink
        opacity: 0.18 * Math.max(0, Math.min(1, revealPose.reveal))
        TapHandler {}
    }

    Shell.MaterialSurface {
        id: panel
        objectName: "polkitPanel"
        theme: prompt.theme
        surfaceRole: "panel"
        readonly property real pad: prompt.narrow ? 18 : 24
        // Centred in what the open keyboard leaves of the dialog.
        readonly property real room: Math.max(0, prompt.height - prompt.keyboardInset)
        width: Math.min(460, prompt.width - 32)
        height: Math.min(content.implicitHeight + 2 * pad, Math.max(0, room - 32))
        anchors.horizontalCenter: parent.horizontalCenter
        y: Math.round((room - height) / 2)
        radius: Math.min(28, prompt.theme.radius + 8)
        scale: motion.spatial ? revealPose.poseScale : 1
        transform: Translate {
            x: motion.spatial ? revealPose.poseX : 0
            y: motion.spatial ? revealPose.poseY : 0
        }
        opacity: revealPose.fadeAmount
        Accessible.role: Accessible.Dialog
        Accessible.name: title.text
        Accessible.description: message.text
        TapHandler {}

        Shell.MotionTransition {
            id: revealPose
            style: motion
            shown: prompt.shown
            animateOnCompleted: true
        }

        // Short landscape screens scroll instead of cutting off the buttons.
        Flickable {
            id: scroller
            anchors.fill: parent
            anchors.margins: panel.pad
            contentWidth: width
            contentHeight: content.implicitHeight
            clip: contentHeight > height
            interactive: contentHeight > height
            onInteractiveChanged: if (!interactive) contentY = 0
            // The room above the keys changes with the screen and the text.
            onHeightChanged: if (prompt.keyboardOpen) Qt.callLater(prompt.revealResponse)
            onContentHeightChanged: if (prompt.keyboardOpen) Qt.callLater(prompt.revealResponse)
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: content
                width: scroller.width
                spacing: 14

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12
                    Shell.ShellGlyph {
                        theme: prompt.theme
                        tone: prompt.theme.berry
                        source: Fluent.urlFor("lock")
                        Layout.preferredWidth: 28
                        Layout.preferredHeight: 28
                        Accessible.ignored: true
                    }
                    Text {
                        id: title
                        objectName: "polkitTitle"
                        Layout.fillWidth: true
                        text: "관리자 인증"
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        color: prompt.theme.ink
                        font.family: prompt.theme.fontFamily
                        font.variableAxes: prompt.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: prompt.theme.typeScale.section
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                }

                Text {
                    id: message
                    objectName: "polkitMessage"
                    Layout.fillWidth: true
                    text: Logic.actionMessage(prompt.flow ? prompt.flow.message : "")
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: prompt.theme.ink
                    font.family: prompt.theme.fontFamily
                    font.variableAxes: prompt.theme.fontAxes(Font.Normal)
                    font.pixelSize: prompt.theme.typeScale.body
                    lineHeight: 1.15
                    Accessible.role: Accessible.StaticText
                    Accessible.name: text
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Text {
                        id: identity
                        objectName: "polkitIdentity"
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: Logic.identityLabel(prompt.flow ? prompt.flow.selectedIdentity : null)
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        color: prompt.theme.secondary
                        font.family: prompt.theme.fontFamily
                        font.variableAxes: prompt.theme.fontAxes(Font.DemiBold)
                        font.weight: Font.DemiBold
                        font.pixelSize: prompt.theme.typeScale.control
                        Accessible.role: Accessible.StaticText
                        Accessible.name: "계정 " + text
                    }
                    AuthActionButton {
                        objectName: "polkitSwitchIdentity"
                        theme: prompt.theme
                        visible: Logic.identityCount(prompt.flow) > 1
                        enabled: prompt.liveRequest
                        plain: true
                        text: "다른 계정"
                        onAcceptedAction: prompt.chooseNextIdentity()
                    }
                }

                Shell.ToolField {
                    id: field
                    objectName: "polkitResponse"
                    theme: prompt.theme
                    Layout.fillWidth: true
                    label: Logic.promptLabel(prompt.flow ? prompt.flow.inputPrompt : "",
                                             prompt.flow ? prompt.flow.responseVisible === true : false)
                    placeholderText: label
                    maximumLength: 1024
                    enabled: prompt.responseRequired && !prompt.waiting
                    echoMode: prompt.flow && prompt.flow.responseVisible === true ? TextInput.Normal : TextInput.Password
                    passwordCharacter: "●"
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                                      | (echoMode === TextInput.Password ? Qt.ImhHiddenText : 0)
                    selectByMouse: true
                    // A new prompt and the field becoming available arrive in
                    // no fixed order. Whichever is last, the field ends up
                    // with the keyboard, not the button that held it meanwhile.
                    onEnabledChanged: if (enabled) prompt.focusField()
                    // Enter submits from the field; the dialog's Esc cancels.
                    Keys.onReturnPressed: event => { event.accepted = true; prompt.submit(); }
                    Keys.onEnterPressed: event => { event.accepted = true; prompt.submit(); }
                    KeyNavigation.tab: keyboardToggle.enabled ? keyboardToggle
                                                              : (confirmButton.enabled ? confirmButton : cancelButton)
                }

                // For a device without a keyboard. A tap leaves the keyboard
                // focus in the field; Tab still reaches the button.
                Shell.TouchButton {
                    id: keyboardToggle
                    objectName: "polkitKeyboardToggle"
                    theme: prompt.theme
                    Layout.fillWidth: true
                    plain: true
                    focusPolicy: Qt.TabFocus
                    enabled: prompt.keyboardUsable
                    text: prompt.keyboardOpen ? "자판 닫기" : "화면 자판"
                    onClicked: prompt.toggleKeyboard()
                    KeyNavigation.tab: confirmButton.enabled ? confirmButton : cancelButton
                }

                Text {
                    id: feedback
                    objectName: "polkitFeedback"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: prompt.notice.text
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: prompt.notice.error ? prompt.theme.berry : prompt.theme.secondary
                    font.family: prompt.theme.fontFamily
                    font.variableAxes: prompt.theme.fontAxes(prompt.notice.error ? Font.DemiBold : Font.Normal)
                    font.weight: prompt.notice.error ? Font.DemiBold : Font.Normal
                    font.pixelSize: prompt.theme.typeScale.control
                    Accessible.role: prompt.notice.error ? Accessible.AlertMessage : Accessible.StaticText
                    Accessible.name: text
                    transform: Translate { y: motion.spatial ? feedbackPose.poseY : 0 }
                    Shell.MotionTransition {
                        id: feedbackPose
                        style: motion
                        shown: prompt.notice.text !== ""
                        presentationActive: prompt.shown
                        animateOnCompleted: false
                        entryX: 0
                        entryY: -Math.min(6, motion.travel)
                        entryScale: 1
                    }
                }
                Text {
                    objectName: "polkitDetail"
                    Layout.fillWidth: true
                    visible: text !== ""
                    text: prompt.notice.detail
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: prompt.theme.secondary
                    font.family: prompt.theme.fontFamily
                    font.pixelSize: prompt.theme.typeScale.caption
                    Accessible.role: Accessible.StaticText
                    Accessible.name: text
                }

                GridLayout {
                    Layout.fillWidth: true
                    Layout.topMargin: 4
                    columns: prompt.narrow ? 1 : 2
                    columnSpacing: 10
                    rowSpacing: 10
                    AuthActionButton {
                        id: cancelButton
                        objectName: "polkitCancel"
                        theme: prompt.theme
                        Layout.fillWidth: true
                        // In one column (portrait) the main action comes first.
                        Layout.row: prompt.narrow ? 1 : 0
                        Layout.column: 0
                        text: "취소"
                        enabled: prompt.liveRequest
                        onAcceptedAction: prompt.cancel()
                        KeyNavigation.tab: field.enabled ? field : (confirmButton.enabled ? confirmButton : cancelButton)
                    }
                    AuthActionButton {
                        id: confirmButton
                        objectName: "polkitConfirm"
                        theme: prompt.theme
                        Layout.fillWidth: true
                        Layout.row: 0
                        Layout.column: prompt.narrow ? 0 : 1
                        strong: true
                        enabled: prompt.canSubmit
                        text: prompt.waiting ? "확인 중…" : "확인"
                        onAcceptedAction: prompt.submit()
                        KeyNavigation.tab: cancelButton
                    }
                }
            }
        }
    }

    // Above the veil and below nothing: the keys are the last thing drawn.
    Loader {
        id: touchKeyboard
        objectName: "polkitKeyboard"
        // The response field under another name: inside the keyboard,
        // `field` is the keyboard's own property.
        readonly property TextInput target: field
        active: prompt.keyboardOpen && prompt.liveRequest
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        width: Math.min(740, prompt.width)
        // A short screen keeps room for the field; the keys scroll instead.
        height: active && item ? Math.min(item.implicitHeight, Math.max(0, prompt.height - 200)) : 0
        sourceComponent: Component {
            TouchKeyboard {
                theme: prompt.theme
                field: touchKeyboard.target
                enabled: prompt.keyboardUsable
                onAccepted: prompt.submit()
                onDismissed: prompt.keyboardOpen = false
            }
        }
    }
}
