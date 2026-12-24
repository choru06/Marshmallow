// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import "design.js" as Design

// The top-bar recording chip, beside the privacy chip in the same surface
// (PrivacyIndicatorWindow.qml). While a recording runs it shows the elapsed
// time and a 중지 button that takes RecordingState's own stop path. After it
// ends, a short card says what happened ("녹화를 저장했습니다: 파일 이름" or why
// not) with 폴더 열기 for a saved file. A cancel leaves no card.
FocusScope {
    id: chip
    objectName: "recordingChip"
    required property var theme
    // RecordingState, or null.
    property var recording: null
    // Where the 32px pill sits inside the 48px touch target, as for the status chip.
    property real pillY: 8
    // How long the result card stays up when nobody is pointing at or focusing it.
    property int resultTimeout: 12000
    readonly property bool live: !!recording && recording.busy === true
    readonly property var result: recording && !live ? recording.lastResult : null
    readonly property bool shown: live || !!result
    readonly property bool motionAllowed: theme.motionEnabled === true && theme.reducedMotion !== true
    readonly property string phase: live ? recording.phase : ""
    readonly property string statusText: phase === "recording" ? recording.elapsedLabel
        : phase === "stopping" ? "저장 중" : phase === "connecting" ? "연결 중" : "녹화 준비"
    readonly property string stopText: phase === "selecting" || phase === "connecting" ? "취소" : "중지"
    implicitWidth: live ? liveRow.width : result ? card.width : 0
    implicitHeight: live ? Design.touchTarget : result ? card.y + card.height : 0
    visible: shown

    function stop() {
        // RecordingState.stop() refuses a finished, finishing or revoked lease itself.
        return live && recording.stoppable === true ? recording.stop() : false;
    }
    function openFolder() {
        if (!result || result.kind !== "saved") return false;
        const opened = recording.openFolder(result.path);
        if (opened) recording.dismissResult(result.serial);
        return opened;
    }
    function dismiss() {
        if (result) recording.dismissResult(result.serial);
    }
    onResultChanged: if (result) dismissal.restart(); else dismissal.stop()
    Timer {
        id: dismissal
        objectName: "recordingResultTimer"
        interval: chip.resultTimeout
        onTriggered: {
            // Never pull a report away from someone reading or using it.
            if (card.engaged) restart();
            else chip.dismiss();
        }
    }

    Item {
        id: liveRow
        objectName: "recordingLive"
        visible: chip.live
        width: status.width + stopButton.width
        height: Design.touchTarget
        Rectangle {
            id: pill
            objectName: "recordingPill"
            y: chip.pillY
            width: parent.width
            height: 32
            radius: height / 2
            antialiasing: true
            color: chip.theme.card
            border.width: chip.theme.highContrast === true ? 2 : 1
            border.color: chip.theme.highContrast === true ? chip.theme.ink : chip.theme.berry
        }
        Item {
            id: status
            width: statusRow.implicitWidth + 24
            height: parent.height
            Accessible.role: Accessible.StaticText
            Accessible.name: chip.phase === "recording" ? "녹화 중, " + chip.recording.elapsedLabel + " 경과" : chip.statusText
            Row {
                id: statusRow
                x: 14
                y: chip.pillY + 16 - height / 2
                spacing: 6
                Rectangle {
                    id: dot
                    objectName: "recordingDot"
                    anchors.verticalCenter: parent.verticalCenter
                    width: 8
                    height: 8
                    radius: 4
                    color: chip.theme.berry
                    // A slow breath while recording; still under reduced motion.
                    SequentialAnimation on opacity {
                        running: chip.phase === "recording" && chip.motionAllowed
                        loops: Animation.Infinite
                        alwaysRunToEnd: true
                        NumberAnimation { to: 0.35; duration: 900; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1; duration: 900; easing.type: Easing.InOutSine }
                    }
                }
                Text {
                    objectName: "recordingElapsed"
                    anchors.verticalCenter: parent.verticalCenter
                    text: chip.statusText
                    textFormat: Text.PlainText
                    color: chip.theme.ink
                    font.family: chip.theme.fontFamily
                    font.pixelSize: Design.typeScale.control
                    font.features: ({"tnum": 1})
                    Accessible.ignored: true
                }
            }
        }
        QQC.AbstractButton {
            id: stopButton
            objectName: "recordingStopButton"
            x: status.width
            width: Math.max(Design.touchTarget, stopLabel.implicitWidth + 28)
            height: Design.touchTarget
            focus: true
            focusPolicy: Qt.StrongFocus
            hoverEnabled: true
            enabled: chip.live && chip.recording.stoppable === true
            text: chip.stopText
            Accessible.role: Accessible.Button
            Accessible.name: chip.phase === "recording" ? "녹화 중지, " + chip.recording.elapsedLabel + " 경과"
                : chip.phase === "stopping" ? "녹화 저장 중" : "녹화 취소"
            onClicked: chip.stop()
            Keys.onReturnPressed: event => { event.accepted = true; if (!event.isAutoRepeat) chip.stop(); }
            Keys.onEnterPressed: event => { event.accepted = true; if (!event.isAutoRepeat) chip.stop(); }
            contentItem: null
            background: Rectangle {
                objectName: "recordingStopFace"
                x: 3
                y: chip.pillY + 3
                width: stopButton.width - 6
                height: 26
                radius: height / 2
                antialiasing: true
                color: stopButton.down ? chip.theme.pressed : stopButton.hovered ? chip.theme.hover : "transparent"
                border.width: stopButton.visualFocus ? (chip.theme.highContrast === true ? 3 : 2) : 0
                border.color: chip.theme.ink
                Text {
                    id: stopLabel
                    anchors.centerIn: parent
                    text: stopButton.text
                    textFormat: Text.PlainText
                    color: stopButton.enabled ? chip.theme.berry : chip.theme.secondary
                    font.family: chip.theme.fontFamily
                    font.pixelSize: Design.typeScale.control
                    font.weight: Font.Bold
                    font.variableAxes: chip.theme.fontAxes ? chip.theme.fontAxes(Font.Bold) : ({})
                    Accessible.ignored: true
                }
            }
        }
    }

    Rectangle {
        id: card
        objectName: "recordingResultCard"
        // Pointed at, or one of its buttons has keyboard focus.
        readonly property bool engaged: cardHover.hovered || folderButton.activeFocus || closeButton.activeFocus
        visible: !!chip.result
        y: chip.pillY
        width: 300
        height: cardColumn.implicitHeight + 24
        radius: Design.radius
        color: chip.theme.card
        border.width: chip.theme.highContrast === true ? 2 : 1
        border.color: chip.theme.highContrast === true ? chip.theme.ink
            : chip.result && chip.result.kind === "error" ? chip.theme.berry : Qt.rgba(0, 0, 0, 0.12)
        Accessible.role: Accessible.AlertMessage
        Accessible.name: chip.result ? chip.result.text : ""
        HoverHandler { id: cardHover }
        Keys.onEscapePressed: chip.dismiss()
        ColumnLayout {
            id: cardColumn
            x: 12
            y: 12
            width: parent.width - 24
            spacing: 8
            Text {
                objectName: "recordingResultText"
                Layout.fillWidth: true
                text: chip.result ? chip.result.text : ""
                textFormat: Text.PlainText
                wrapMode: Text.WrapAnywhere
                maximumLineCount: 4
                elide: Text.ElideRight
                color: chip.theme.ink
                font.family: chip.theme.fontFamily
                font.pixelSize: Design.typeScale.control
                Accessible.ignored: true
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    id: folderButton
                    objectName: "recordingOpenFolder"
                    theme: chip.theme
                    Layout.fillWidth: true
                    visible: !!chip.result && chip.result.kind === "saved"
                    text: "폴더 열기"
                    strong: true
                    onClicked: chip.openFolder()
                }
                TouchButton {
                    id: closeButton
                    objectName: "recordingResultClose"
                    theme: chip.theme
                    Layout.fillWidth: true
                    text: "닫기"
                    plain: true
                    onClicked: chip.dismiss()
                }
            }
        }
    }
}
