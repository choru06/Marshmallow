// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "AudioDeviceLogic.js" as Logic
import "AudioMeterLogic.js" as MeterLogic

ColumnLayout {
    id: meter
    required property var theme
    required property var audio
    property bool requested: false
    readonly property var source: audio.defaultSource
    readonly property string serial: Logic.microphoneTestSerial(audio.ready,audio.nodes,source,audio.inputRequest)
    property var target: null
    property string targetSerial: ""
    property bool accepting: false
    property bool awaitingExit: false
    property int runId: 0
    property bool stopRequested: false
    property bool hasSample: false
    property int peak: 0
    property int maximum: 0
    property int sampleCount: 0
    property int nearFullCount: 0
    property bool completedMeasurement: false
    property bool measurementCopied: false
    readonly property bool measurementReady: eligible && !busy && completedMeasurement && hasSample
    property string message: ""
    property string endReason: ""
    readonly property bool busy: awaitingExit || worker.running || accepting
    readonly property bool presentationActive: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property bool eligible: presentationActive && serial !== ""
    function toggleSnapshot() {
        return {run:runId, source:source, serial:serial, accepting:accepting,busy:busy,eligible:eligible};
    }
    readonly property bool validTarget: eligible && target !== null && source === target && serial === targetSerial
    Layout.fillWidth: true
    spacing: 6

    onValidTargetChanged: if (!validTarget && accepting) stop(qsTr("마이크 상태가 바뀌어 테스트를 중지했습니다."))
    onSerialChanged: if (!accepting && hasSample) { clearReading(); message = ""; }
    onSourceChanged: if (!accepting && hasSample) { clearReading(); message = ""; }
    onPresentationActiveChanged: if (!presentationActive) stop("")

    function clearReading() {
        hasSample = false;
        peak = 0;
        maximum = 0;
        sampleCount = 0;
        nearFullCount = 0;
        completedMeasurement = false;
        measurementCopied = false;
    }
    function start() {
        if (!eligible || busy) return false;
        clearReading();
        target = source;
        targetSerial = serial;
        endReason = "";
        message = qsTr("마이크 신호를 기다리는 중…");
        accepting = true;
        awaitingExit = true;
        stopRequested = false;
        runId = runId >= 2147483647 ? 1 : runId + 1;
        worker.command = ["python3","-B",Quickshell.shellPath("microphone_test.py"),targetSerial,String(runId)];
        worker.running = true;
        deadline.restart();
        launchCheck.restart();
        return true;
    }
    function terminateWorker() {
        if (!worker || !worker.running) return;
        stopRequested = true;
        try { worker.write("STOP\n"); } catch (_) {}
        worker.signal(15);
        stopCheck.restart();
    }
    function stop(reason) {
        accepting = false;
        clearReading();
        target = null;
        targetSerial = "";
        endReason = "";
        message = reason;
        if (!stopRequested) terminateWorker();
        if (awaitingExit && !stopCheck.running) stopCheck.restart();
        if (launchCheck && !awaitingExit) launchCheck.stop();
        if (deadline) deadline.stop();
    }
    function measurementText() {
        if (!measurementReady) return "";
        return qsTr("수신한 0.1초 신호 구간: %1개").arg(sampleCount) + "\n"
            + qsTr("최대 신호: %1%").arg(maximum) + "\n"
            + qsTr("95% 이상 구간: %1개").arg(nearFullCount);
    }
    function copyMeasurement() {
        if (!measurementReady) return false;
        Quickshell.clipboardText = qsTr("Marshmallow 마이크 신호 점검") + "\n" + measurementText();
        measurementCopied = true;
        return true;
    }
    function measurementAdvice() {
        if (!measurementReady) return "";
        if (maximum === 0) return qsTr("입력 신호가 0%였습니다. 입력 장치와 연결을 확인하세요.");
        if (nearFullCount > 0) return qsTr("일부 신호가 디지털 최대치에 가까웠습니다. 소리가 왜곡된다면 입력 감도를 낮추고 다시 확인하세요.");
        if (maximum <= 5) return qsTr("이번 측정의 신호가 작았습니다. 말하는 거리와 입력 감도를 확인하세요.");
        return qsTr("입력 신호를 확인했습니다. 이 검사는 음질이나 실제 녹음의 성공을 보장하지 않습니다.");
    }
    function read(line) {
        if (!accepting || !validTarget || endReason !== "") return;
        let record;
        try { record = JSON.parse(line); } catch (_) { return; }
        if (!record || record.run !== String(runId)) return;
        const value = Logic.microphoneTestLevel(record);
        if (value !== null) {
            // The helper emits at most 100 complete 100ms blocks.
            if (sampleCount >= 100) return;
            sampleCount++;
            if (value >= 95) nearFullCount++;
            hasSample = true;
            peak = value;
            maximum = Math.max(maximum,value);
            message = value > 0 ? qsTr("입력 신호가 전달되고 있습니다.") : qsTr("샘플 수신 · 현재 신호 0%");
        } else if (record && record.event === "end" && ["finished","no-samples","disconnected","unavailable","stopped"].includes(record.reason))
            endReason = record.reason;
    }
    function finish(code,status) {
        launchCheck.stop();
        deadline.stop();
        stopCheck.stop();
        if (!awaitingExit) return;
        awaitingExit = false;
        if (!accepting) return;
        const measured = validTarget && code === 0 && status === 0 && endReason === "finished" && hasSample;
        accepting = false;
        target = null;
        targetSerial = "";
        peak = 0;
        if (measured) {
            completedMeasurement = true;
            message = maximum > 0 ? qsTr("테스트 완료 · 최대 신호 %1%").arg(maximum)
                : qsTr("샘플은 받았지만 신호가 0%였습니다. 마이크와 입력 감도를 확인하세요.");
        } else {
            clearReading();
            message = qsTr("마이크 신호를 확인하지 못했습니다. 장치와 PipeWire 지원을 확인하세요.");
        }
        endReason = "";
    }
    Process {
        id: worker
        objectName: "microphoneTestWorker"
        stdinEnabled: true
        stdout: SplitParser { onRead: line => meter.read(line) }
        // A start acknowledgement can follow cancellation. A signal sent
        // to a not-yet-started child is not proof that capture has stopped.
        onStarted: if (!meter.accepting || !meter.awaitingExit) meter.terminateWorker()
        onExited: (code,status) => meter.finish(code,status)
    }
    Timer {
        id: launchCheck
        interval: 1000
        onTriggered: if (meter.awaitingExit && !worker.running) meter.finish(-1,0)
    }
    // A wedged helper must not leave a capture alive indefinitely.
    Timer {
        id: stopCheck
        interval: 1000
        onTriggered: {
            if (worker.running && (!meter.accepting || !meter.awaitingExit)) worker.signal(9);
            else if (meter.awaitingExit) meter.finish(-1,0);
        }
    }
    Timer {
        id: deadline
        interval: 12000
        onTriggered: if (meter.accepting) meter.stop(qsTr("마이크 응답 시간이 초과되었습니다."))
    }

    ToolLabel {
        theme: meter.theme
        heading: true
        text: qsTr("마이크 테스트")
    }
    ToolLabel {
        theme: meter.theme
        text: qsTr("선택한 마이크의 실제 입력 신호를 최대 10초간 확인합니다. 음성 파일을 저장하거나 재생하지 않습니다.")
    }
    ToolLabel {
        theme: meter.theme
        visible: meter.source !== null
        text: qsTr("대상: %1").arg(Logic.deviceLabel(meter.source))
    }
    TouchButton {
        objectName: "microphoneTestToggle"
        id: toggle
        property var pressedSnapshot: null
        property bool invalidatedPress: false
        readonly property var currentSnapshot: meter.toggleSnapshot()
        onCurrentSnapshotChanged: if (pressedSnapshot && !MeterLogic.sameToggle(pressedSnapshot,currentSnapshot))
            invalidatedPress = true
        onPressed: { pressedSnapshot = currentSnapshot; invalidatedPress = false; }
        onCanceled: { pressedSnapshot = null; invalidatedPress = false; }
        theme: meter.theme
        Layout.fillWidth: true
        accent: !meter.busy
        enabled: meter.accepting || (meter.eligible && !meter.busy)
        text: meter.accepting ? qsTr("마이크 테스트 중지") : meter.busy ? qsTr("중지하는 중…") : qsTr("마이크 테스트 시작")
        onClicked: {
            const valid = !invalidatedPress && (!pressedSnapshot || MeterLogic.sameToggle(pressedSnapshot,currentSnapshot));
            pressedSnapshot = null;
            invalidatedPress = false;
            if (!valid || !meter.presentationActive || !enabled) return;
            if (meter.accepting) meter.stop(qsTr("테스트를 중지했습니다."));
            else meter.start();
        }
    }
    ToolLabel {
        theme: meter.theme
        visible: !meter.eligible && !meter.busy
        text: qsTr("음소거되지 않은 실제 기본 마이크를 확인할 수 있을 때 테스트할 수 있습니다.")
    }
    Rectangle {
        id: track
        objectName: "microphoneSignalTrack"
        Layout.fillWidth: true
        Layout.preferredHeight: 16
        visible: meter.accepting && meter.hasSample
        color: meter.theme.tint
        border.color: meter.theme.highContrast === true ? meter.theme.ink : meter.theme.stroke
        border.width: meter.theme.highContrast === true ? 2 : 1
        radius: height / 2
        Accessible.role: Accessible.ProgressBar
        Accessible.name: qsTr("현재 마이크 신호 %1%, 이번 최대 %2%").arg(meter.peak).arg(meter.maximum)
        Item {
            id: signalWell
            anchors.fill: parent
            anchors.margins: track.border.width
            readonly property var pose: MeterLogic.signalGeometry(width,meter.peak,meter.maximum,meter.LayoutMirroring.enabled)
            Rectangle {
                objectName: "microphoneSignalFill"
                width: signalWell.pose.fillWidth
                x: signalWell.pose.fillX
                height: signalWell.height
                color: meter.theme.berry
                radius: Math.min(width/2,height/2)
                Accessible.ignored: true
            }
            // An outlined static tick marks 95%, not a fabricated warning.
            Rectangle {
                objectName: "microphoneSignalThreshold"
                x: signalWell.pose.thresholdX
                width: signalWell.pose.markerWidth
                height: Math.max(0,signalWell.height-4)
                y: 2
                radius: width/2
                visible: signalWell.width >= 12
                color: meter.theme.paper
                border.color: meter.theme.ink
                border.width: 1
                Accessible.ignored: true
            }
            Rectangle {
                objectName: "microphoneSignalMaximum"
                x: signalWell.pose.markerX
                width: signalWell.pose.markerWidth
                height: signalWell.height
                radius: width/2
                visible: signalWell.pose.markerVisible
                color: meter.theme.ink
                border.color: meter.theme.paper
                border.width: 1
                Accessible.ignored: true
            }
        }
    }
    ToolLabel {
        objectName: "microphoneSignalText"
        theme: meter.theme
        visible: meter.accepting && meter.hasSample
        text: qsTr("신호 %1% · 최대 %2% · 95% 기준선").arg(meter.peak).arg(meter.maximum)
    }
    ToolLabel {
        objectName: "microphoneTestProgress"
        theme: meter.theme
        visible: meter.accepting && meter.hasSample
        text: qsTr("수신한 신호 구간 %1/100").arg(meter.sampleCount)
    }
    ToolLabel {
        objectName: "microphoneMeasurementSummary"
        theme: meter.theme
        visible: meter.measurementReady
        text: meter.measurementText()
    }
    ToolLabel {
        objectName: "microphoneMeasurementAdvice"
        theme: meter.theme
        visible: meter.measurementReady
        text: meter.measurementAdvice()
    }
    TouchButton {
        objectName: "microphoneMeasurementCopy"
        theme: meter.theme
        Layout.fillWidth: true
        visible: meter.measurementReady
        enabled: meter.measurementReady
        plain: true
        text: qsTr("측정 결과 복사")
        label: qsTr("장치 이름 없이 마이크 신호 측정 결과 복사")
        onClicked: meter.copyMeasurement()
    }
    ToolLabel {
        theme: meter.theme
        visible: meter.measurementReady && meter.measurementCopied
        text: qsTr("측정 결과를 복사했습니다.")
        Accessible.role: Accessible.AlertMessage
    }
    ToolLabel {
        objectName: "microphoneTestMessage"
        theme: meter.theme
        visible: meter.message !== ""
        text: meter.message
    }
}
