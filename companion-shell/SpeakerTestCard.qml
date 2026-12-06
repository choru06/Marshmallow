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
    readonly property string serial: Logic.target(audio.ready,audio.outputs,sink,audio.outputRequest)
    readonly property bool stereo: Logic.stereo(sink)
    readonly property bool eligible: requested && visible && enabled && serial !== ""
    property var target: null
    property string targetSerial: ""
    property bool targetStereo: false
    property bool awaitingExit: false
    property bool cancelled: false
    property string message: ""
    readonly property bool busy: awaitingExit || worker.running
    readonly property bool validTarget: eligible && target !== null && sink === target
        && serial === targetSerial && stereo === targetStereo
    Layout.fillWidth: true
    spacing: 6

    onValidTargetChanged: if (!validTarget && awaitingExit && !cancelled)
        stop(qsTr("출력 장치 상태가 바뀌어 테스트를 중지했습니다."))
    onSinkChanged: if (!awaitingExit) message = ""
    onSerialChanged: if (!awaitingExit) message = ""
    onRequestedChanged: if (!requested) stop("")
    onVisibleChanged: if (!visible) stop("")
    onEnabledChanged: if (!enabled) stop("")

    function start(channel) {
        if (!eligible || busy || !Logic.allowedMode(channel,stereo)) return false;
        target = sink;
        targetSerial = serial;
        targetStereo = stereo;
        cancelled = false;
        awaitingExit = true;
        message = qsTr("테스트 음 재생 요청 중…");
        worker.command = ["python3","-B",Quickshell.shellPath("speaker_test.py"),targetSerial,channel];
        worker.running = true;
        launchCheck.restart();
        deadline.restart();
        return true;
    }
    function stop(reason) {
        message = reason;
        if (!awaitingExit || cancelled) return;
        cancelled = true;
        if (worker && worker.running) {
            try { worker.write("STOP\n"); } catch (_) {}
            worker.signal(15);
        }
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
        awaitingExit = false;
        target = null;
        targetSerial = "";
        if (!aborted) message = completed
            ? qsTr("재생 요청이 끝났습니다. 실제로 소리가 들렸는지 확인하세요.")
            : qsTr("테스트 음을 재생하지 못했습니다. 장치 연결과 PipeWire 지원을 확인하세요.");
    }
    Process {
        id: worker
        objectName: "speakerTestWorker"
        stdinEnabled: true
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
            if (card.awaitingExit && worker.running) worker.signal(9);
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
        TouchButton {
            objectName: "speakerTestLeft"
            theme: card.theme
            Layout.fillWidth: true
            enabled: card.eligible && !card.busy && card.stereo
            text: qsTr("왼쪽 테스트")
            onClicked: card.start("left")
        }
        TouchButton {
            objectName: "speakerTestRight"
            theme: card.theme
            Layout.fillWidth: true
            enabled: card.eligible && !card.busy && card.stereo
            text: qsTr("오른쪽 테스트")
            onClicked: card.start("right")
        }
    }
    TouchButton {
        objectName: "speakerTestBoth"
        theme: card.theme
        Layout.fillWidth: true
        enabled: card.eligible && !card.busy
        text: card.stereo ? qsTr("양쪽 테스트") : qsTr("출력 테스트")
        onClicked: card.start("both")
    }
    TouchButton {
        objectName: "speakerTestStop"
        theme: card.theme
        Layout.fillWidth: true
        visible: card.busy
        enabled: !card.cancelled
        text: card.cancelled ? qsTr("중지하는 중…") : qsTr("테스트 중지")
        onClicked: card.stop(qsTr("테스트를 중지했습니다."))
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
