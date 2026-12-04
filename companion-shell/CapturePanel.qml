// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: panel
    required property var theme
    required property var captureState
    property string requestingOutput: captureState.outputName || ""
    implicitHeight: Math.min(580, content.implicitHeight)

    component Caption: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        color: panel.theme.secondary
        font.family: panel.theme.fontFamily
        font.pixelSize: panel.theme.typeScale.caption + 1
    }
    component Heading: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: panel.theme.ink
        font.family: panel.theme.fontFamily
        font.pixelSize: panel.theme.typeScale.body
        font.weight: Font.Bold
    }

    Flickable {
        id: scroller
        objectName: "captureScroller"
        anchors.fill: parent
        contentWidth: width
        contentHeight: content.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollIndicator.vertical: ScrollIndicator {}
        Connections {
            target: panel.Window.window
            function onActiveFocusItemChanged() {
                const focused = panel.Window.window.activeFocusItem;
                if (!focused) return;
                let ancestor = focused;
                while (ancestor && ancestor !== content) ancestor = ancestor.parent;
                if (!ancestor) return;
                const pos = focused.mapToItem(content, 0, 0);
                if (pos.y < scroller.contentY) scroller.contentY = Math.max(0, pos.y - 4);
                else if (pos.y + focused.height > scroller.contentY + scroller.height)
                    scroller.contentY = Math.min(Math.max(0, scroller.contentHeight - scroller.height),
                                                pos.y + focused.height - scroller.height + 4);
            }
        }
        ColumnLayout {
            id: content
            width: scroller.width
            spacing: 12
            Caption {
                objectName: "captureUnavailable"
                visible: !panel.captureState.available
                text: panel.captureState.standaloneMode ? "grim과 slurp를 설치한 뒤 셸을 다시 여세요." : "Spectacle이 없어 캡처할 수 없습니다. 설치한 뒤 셸을 다시 여세요."
                color: panel.theme.ink
            }
            Caption { text: "범위" }
            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: [["full", "전체 화면"], ["current", panel.captureState.standaloneMode ? "이 화면" : "현재 화면"], ["region", "영역 선택"], ["window", "활성 창"]].filter(row => !panel.captureState.standaloneMode || row[0] !== "window")
                    TouchButton {
                        required property var modelData
                        objectName: "captureMode_" + modelData[0]
                        theme: panel.theme
                        text: modelData[1]
                        label: modelData[1] + " 캡처"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 48
                        baseHeight: 50
                        accent: panel.captureState.mode === modelData[0]
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        onClicked: panel.captureState.mode = modelData[0]
                    }
                }
            }
            Caption {
                objectName: "captureOutputHint"
                visible: panel.captureState.standaloneMode === true && panel.captureState.mode === "current"
                text: panel.requestingOutput ? "캡처할 화면: " + panel.requestingOutput : "화면을 확인할 수 없습니다."
            }
            Caption {
                objectName: "captureModeHint"
                visible: panel.captureState.mode === "region"
                text: "영역을 끌어 고른 뒤 Enter. 취소는 Esc."
            }
            Caption { text: "지연" }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [[0, "바로"], [3, "3초"], [5, "5초"]]
                    TouchButton {
                        required property var modelData
                        objectName: "captureDelay_" + modelData[0]
                        theme: panel.theme
                        text: modelData[1]
                        label: modelData[0] ? modelData[1] + " 뒤 캡처" : "바로 캡처"
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.minimumWidth: 48
                        baseHeight: 50
                        accent: panel.captureState.delaySeconds === modelData[0]
                        enabled: !panel.captureState.busy && !panel.captureState.opening
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        onClicked: panel.captureState.delaySeconds = modelData[0]
                    }
                }
            }
            TouchButton {
                objectName: "capturePointer"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 50
                plain: !panel.captureState.includePointer
                text: "마우스 포인터 포함"
                label: "마우스 포인터 포함"
                accent: panel.captureState.includePointer
                enabled: !panel.captureState.busy && !panel.captureState.opening
                Accessible.role: Accessible.CheckBox
                Accessible.checkable: true
                Accessible.checked: panel.captureState.includePointer
                Accessible.onToggleAction: clicked()
                onClicked: panel.captureState.includePointer = !panel.captureState.includePointer
            }
            TouchButton {
                objectName: "captureStart"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 56
                symbol: "camera"
                text: panel.captureState.busy ? (panel.captureState.remainingSeconds > 0
                      ? panel.captureState.remainingSeconds + "초 뒤 캡처" : "캡처 중") : "캡처"
                label: panel.captureState.busy ? text : "캡처 시작"
                strong: true
                enabled: panel.captureState.available && !panel.captureState.busy && !panel.captureState.opening
                onClicked: panel.captureState.startForOutput(panel.captureState.mode, panel.captureState.delaySeconds, panel.captureState.includePointer, panel.requestingOutput)
            }
            TouchButton {
                objectName: "captureCancel"
                theme: panel.theme
                Layout.fillWidth: true
                baseHeight: 50
                visible: panel.captureState.busy
                enabled: panel.captureState.phase !== "cancelling"
                text: "캡처 취소"
                onClicked: panel.captureState.cancel()
            }
            Caption {
                objectName: "captureStatus"
                visible: text !== ""
                text: panel.captureState.statusText
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Caption {
                objectName: "captureError"
                visible: text !== ""
                text: panel.captureState.errorMessage
                color: panel.theme.berry
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: recent.implicitHeight + 24
                radius: panel.theme.radius
                color: panel.theme.card
                visible: !!panel.captureState.lastCapture
                ColumnLayout {
                    id: recent
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 12
                    spacing: 8
                    Heading { text: "최근 캡처" }
                    Caption {
                        text: panel.captureState.lastCapture ? panel.captureState.lastCapture.file : ""
                        wrapMode: Text.WrapAnywhere
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: recent.width >= 400 ? 4 : 2
                        columnSpacing: 8
                        rowSpacing: 8
                        Repeater {
                            model: [["image", "이미지 복사", "최근 캡처 이미지 복사"],
                                    ["file", "열기", "최근 캡처 열기"],
                                    ["folder", "폴더", "저장 폴더 열기"],
                                    ["copy", "경로 복사", "파일 경로 복사"]]
                            TouchButton {
                                required property var modelData
                                objectName: "captureResult_" + modelData[0]
                                theme: panel.theme
                                text: modelData[1]
                                label: modelData[2]
                                strong: modelData[0] === "image"
                                Layout.fillWidth: true
                                Layout.preferredWidth: 1
                                Layout.minimumWidth: 48
                                baseHeight: 50
                                enabled: !panel.captureState.busy && !panel.captureState.opening
                                onClicked: {
                                    if (modelData[0] === "image") panel.captureState.copyLastImage();
                                    else if (modelData[0] === "file") panel.captureState.openLastFile();
                                    else if (modelData[0] === "folder") panel.captureState.openLastFolder();
                                    else panel.captureState.copyLastPath();
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
