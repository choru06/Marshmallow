// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "AudioDeviceLogic.js" as Device
import "OutputTestLogic.js" as Logic

ColumnLayout {
    id: card
    required property var theme
    required property var audio
    property bool requested: false
    readonly property var sink: audio.defaultSink
    readonly property string serial: Logic.target(audio.ready,audio.outputs,sink,audio.outputRequest,audio.nodes)
    readonly property bool stereo: Logic.stereo(sink)
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool eligible: presentationActive && serial !== ""
    property var target: null
    property string targetSerial: ""
    property bool targetStereo: false
    property string targetChannel: ""
    property string pendingChannel: ""
    property var results: Logic.freshResults()
    property int feedbackEpoch: 0
    property bool resultsCopied: false
    onResultsChanged: resultsCopied = false
    readonly property bool resultsReady: eligible && !busy && Object.values(results).some(value => value !== "untested")
    readonly property bool feedbackReady: eligible && !busy && pendingChannel !== ""
    property bool awaitingExit: false
    property bool cancelled: false
    property string message: ""
    property Item returnFocus: null
    readonly property bool busy: awaitingExit || worker.running
    readonly property bool validTarget: eligible && target !== null && sink === target
        && serial === targetSerial && stereo === targetStereo
    Layout.fillWidth: true
    spacing: 6

    onValidTargetChanged: if (!validTarget && awaitingExit && !cancelled)
        stop(qsTr("출력 장치 상태가 바뀌어 테스트를 중지했습니다."))
    onSinkChanged: { resetFeedback(); if (!awaitingExit) message = ""; }
    onSerialChanged: { resetFeedback(); if (!awaitingExit) message = ""; }
    onStereoChanged: resetFeedback()
    onPresentationActiveChanged: if (!presentationActive) { resetFeedback(); stop(""); }

    function resetFeedback() {
        feedbackEpoch++;
        pendingChannel = "";
        results = Logic.freshResults();
    }
    function confirmHearing(outcome) {
        if (!feedbackReady) return false;
        const next = Logic.recordResult(results,pendingChannel,outcome,stereo);
        if (next === results) return false;
        results = next;
        feedbackEpoch++;
        pendingChannel = "";
        message = "";
        return true;
    }
    function channelLabel(channel) {
        switch (channel) {
        case "left": return qsTr("왼쪽");
        case "right": return qsTr("오른쪽");
        default: return stereo ? qsTr("양쪽") : qsTr("일반 출력");
        }
    }
    function outcomeLabel(outcome) {
        switch (outcome) {
        case "heard": return qsTr("들림");
        case "not-heard": return qsTr("들리지 않음");
        default: return qsTr("미확인");
        }
    }

    function resultsText() {
        const lines = [];
        for (const channel of (stereo ? ["left","right","both"] : ["both"]))
            lines.push(qsTr("%1: %2").arg(channelLabel(channel)).arg(outcomeLabel(results[channel])));
        return lines.join("\n");
    }
    function copyResults() {
        if (!resultsReady) return false;
        Quickshell.clipboardText = qsTr("Marshmallow 스피커 청취 점검 (직접 확인)") + "\n" + resultsText();
        resultsCopied = true;
        return true;
    }

    function start(channel) {
        if (!eligible || busy || !Logic.allowedMode(channel,stereo)) return false;
        target = sink;
        targetSerial = serial;
        targetStereo = stereo;
        targetChannel = channel;
        feedbackEpoch++;
        pendingChannel = "";
        results = Logic.clearResult(results,channel,stereo);
        cancelled = false;
        awaitingExit = true;
        message = qsTr("테스트 음 재생 요청 중…");
        worker.command = ["python3","-B",Quickshell.shellPath("speaker_test.py"),targetSerial,channel];
        worker.running = true;
        launchCheck.restart();
        deadline.restart();
        return true;
    }
    function terminateWorker() {
        if (!worker || !worker.running) return;
        try { worker.write("STOP\n"); } catch (_) {}
        worker.signal(15);
        stopCheck.restart();
    }
    function stop(reason) {
        message = reason;
        if (!awaitingExit || cancelled) return;
        cancelled = true;
        terminateWorker();
        deadline.stop();
        stopCheck.restart();
    }
    function finish(code,status) {
        if (!awaitingExit) return;
        launchCheck.stop();
        deadline.stop();
        stopCheck.stop();
        const completed = !cancelled && validTarget && code === 0 && status === 0;
        const aborted = cancelled;
        const completedChannel = targetChannel;
        const restore = stopButton.activeFocus;
        const previous = returnFocus;
        returnFocus = null;
        awaitingExit = false;
        target = null;
        targetSerial = "";
        targetChannel = "";
        if (completed) {
            feedbackEpoch++;
            pendingChannel = completedChannel;
        }
        if (!aborted) message = completed
            ? qsTr("재생 요청이 끝났습니다. 실제로 소리가 들렸는지 확인하세요.")
            : qsTr("테스트 음을 재생하지 못했습니다. 장치 연결과 PipeWire 지원을 확인하세요.");
        if (restore && requested && visible && enabled) Qt.callLater(() => {
            if (!card.busy && card.presentationActive) {
                const next = previous && previous.visible && previous.enabled ? previous : bothButton;
                if (next.visible && next.enabled) next.forceActiveFocus(Qt.TabFocusReason);
            }
        });
    }

    // Hold the observed output throughout a mouse/touch/key press. Releasing
    // after a target change must not play a tone on the replacement device.
    component TestButton: TouchButton {
        id: button
        required property string channel
        property var pressedSink: null
        property string pressedSerial: ""
        property bool pressedStereo: false
        property bool held: false
        property bool invalidated: false
        property bool hadFocus: false
        readonly property var liveSink: card.sink
        readonly property string liveSerial: card.serial
        readonly property bool liveStereo: card.stereo
        theme: card.theme
        Layout.fillWidth: true
        enabled: card.eligible && !card.busy && Logic.allowedMode(channel,card.stereo)
        onLiveSinkChanged: if (held) invalidated = true
        onLiveSerialChanged: if (held) invalidated = true
        onLiveStereoChanged: if (held) invalidated = true
        onEnabledChanged: if (held && !enabled) invalidated = true
        onVisibleChanged: if (held && !visible) invalidated = true
        onPressed: {
            pressedSink = liveSink;
            pressedSerial = liveSerial;
            pressedStereo = liveStereo;
            hadFocus = activeFocus;
            invalidated = false;
            held = true;
        }
        function clearPress() {
            held = false;
            pressedSink = null;
            pressedSerial = "";
            invalidated = false;
            hadFocus = false;
        }
        onCanceled: clearPress()
        onClicked: {
            const valid = enabled && visible && (!held || (!invalidated && pressedSink === liveSink
                && pressedSerial === liveSerial && pressedStereo === liveStereo));
            const moveFocus = hadFocus || activeFocus;
            clearPress();
            if (valid && card.start(channel) && moveFocus) {
                card.returnFocus = button;
                stopButton.forceActiveFocus(Qt.TabFocusReason);
            }
        }
    }
    // A delayed release must not confirm a different playback result.
    component FeedbackButton: TouchButton {
        required property string outcome
        property int pressedEpoch: -1
        theme: card.theme
        Layout.fillWidth: true
        enabled: card.feedbackReady
        onPressed: pressedEpoch = card.feedbackEpoch
        onCanceled: pressedEpoch = -1
        onClicked: {
            // Return/accessibility click can activate without a pressed signal.
            // A captured pointer/Space press must still match its observation.
            const valid = card.feedbackReady && (pressedEpoch < 0 || pressedEpoch === card.feedbackEpoch);
            pressedEpoch = -1;
            const channel = card.pendingChannel;
            if (valid && card.confirmHearing(outcome)) {
                const next = channel === "left" ? leftButton : channel === "right" ? rightButton : bothButton;
                if (next.visible && next.enabled) next.forceActiveFocus(Qt.TabFocusReason);
            }
        }
    }

    Process {
        id: worker
        objectName: "speakerTestWorker"
        stdinEnabled: true
        onStarted: if (card.cancelled || !card.awaitingExit) card.terminateWorker()
        onExited: (code,status) => card.finish(code,status)
    }
    Timer {
        id: launchCheck
        interval: 1000
        onTriggered: if (card.awaitingExit && !worker.running) card.finish(-1,0)
    }
    Timer {
        id: deadline
        interval: 5000
        onTriggered: card.stop(qsTr("출력 응답 시간이 초과되었습니다."))
    }
    Timer {
        id: stopCheck
        interval: 1000
        onTriggered: {
            if (worker.running && (card.cancelled || !card.awaitingExit)) worker.signal(9);
            else if (card.awaitingExit) card.finish(-1,0);
        }
    }

    ToolLabel { theme: card.theme; heading: true; text: qsTr("스피커 테스트") }
    ToolLabel {
        theme: card.theme
        text: qsTr("기본 출력에서 0.6초 동안 낮은 진폭의 테스트 음을 재생합니다. 헤드폰을 쓰고 있다면 먼저 음량을 낮추세요.")
    }
    ToolLabel {
        theme: card.theme
        text: card.sink ? qsTr("대상: %1").arg(Device.deviceLabel(card.sink)) : qsTr("기본 출력 미확인")
    }
    ToolLabel {
        theme: card.theme
        visible: !card.stereo
        text: qsTr("좌우 채널 구성을 확인할 수 없어 일반 출력 테스트만 제공합니다.")
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 380 && card.theme.typeScale.control <= 18 ? 2 : 1
        columnSpacing: 6
        rowSpacing: 6
        visible: card.stereo
        TestButton {
            id: leftButton
            objectName: "speakerTestLeft"
            channel: "left"
            text: qsTr("왼쪽 테스트")
        }
        TestButton {
            id: rightButton
            objectName: "speakerTestRight"
            channel: "right"
            text: qsTr("오른쪽 테스트")
        }
    }
    TestButton {
        id: bothButton
        objectName: "speakerTestBoth"
        channel: "both"
        text: card.stereo ? qsTr("양쪽 테스트") : qsTr("출력 테스트")
    }
    TouchButton {
        id: stopButton
        objectName: "speakerTestStop"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.busy
        enabled: !card.cancelled
        text: card.cancelled ? qsTr("중지하는 중…") : qsTr("테스트 중지")
        onClicked: card.stop(qsTr("테스트를 중지했습니다."))
    }
    ToolLabel {
        objectName: "speakerTestFeedbackPrompt"
        theme: card.theme
        visible: card.feedbackReady
        text: qsTr("%1 테스트 음이 실제로 들렸나요?").arg(card.channelLabel(card.pendingChannel))
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 380 && card.theme.typeScale.control <= 18 ? 2 : 1
        visible: card.feedbackReady
        FeedbackButton {
            objectName: "speakerTestHeard"
            outcome: "heard"
            text: qsTr("들렸어요")
        }
        FeedbackButton {
            objectName: "speakerTestNotHeard"
            outcome: "not-heard"
            text: qsTr("들리지 않았어요")
        }
    }
    ToolLabel {
        objectName: "speakerTestResults"
        theme: card.theme
        visible: card.eligible
        text: card.resultsText()
    }
    ToolLabel {
        theme: card.theme
        visible: card.eligible && Object.values(card.results).includes("not-heard")
        text: qsTr("들리지 않은 경우 출력 장치 선택, 음량, 케이블 또는 헤드폰 연결을 확인하고 다시 테스트하세요.")
    }
    TouchButton {
        objectName: "speakerTestCopyResults"
        theme: card.theme
        Layout.fillWidth: true
        plain: true
        visible: card.eligible
        enabled: card.resultsReady
        text: qsTr("청취 결과 복사")
        label: qsTr("장치 이름 없이 청취 결과 복사")
        onClicked: card.copyResults()
    }
    ToolLabel {
        theme: card.theme
        visible: card.resultsReady && card.resultsCopied
        text: qsTr("청취 결과를 복사했습니다.")
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        theme: card.theme
        visible: !card.eligible && !card.busy
        text: qsTr("음소거되지 않은 실제 기본 출력 장치가 확인되어야 테스트할 수 있습니다.")
    }
    ToolLabel {
        objectName: "speakerTestMessage"
        theme: card.theme
        visible: card.message !== ""
        text: card.message
        Accessible.role: Accessible.AlertMessage
    }
}
