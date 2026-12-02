// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Item {
    id: panel
    required property var theme
    required property var captureState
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
            Heading { text: "필요한 만큼 담기" }
            Caption {
                text: panel.captureState.available ? "캡처를 시작하면 이 화면을 닫고 사진 폴더의 Screenshots에 저장합니다."
                                                   : "이 기능에는 Spectacle이 필요합니다. 설치 후 셸을 다시 열어 주세요."
            }
            Heading { text: "캡처 범위"; font.pixelSize: panel.theme.typeScale.control }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [["full", "전체"], ["region", "영역"], ["window", "활성 창"]]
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
                text: panel.captureState.mode === "region" ? "Spectacle에서 영역을 고르고 Enter를 누르세요. Esc로 취소합니다. 선택은 최대 2분 동안 기다립니다."
                    : panel.captureState.mode === "window" ? "촬영 순간 맨 앞의 창을 담습니다. 3초 또는 5초를 고르면 다른 창으로 옮길 수 있습니다."
                    : "연결된 모든 화면을 한 장으로 저장합니다."
            }
            Heading { text: "기다리는 시간"; font.pixelSize: panel.theme.typeScale.control }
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
                text: panel.captureState.includePointer ? "마우스 포인터 포함 · 켜짐" : "마우스 포인터 포함 · 꺼짐"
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
                baseHeight: 52
                symbol: "camera"
                text: panel.captureState.busy ? (panel.captureState.remainingSeconds > 0
                      ? panel.captureState.remainingSeconds + "초 뒤 캡처" : "캡처 중") : "캡처 시작"
                accent: true
                enabled: panel.captureState.available && !panel.captureState.busy && !panel.captureState.opening
                onClicked: panel.captureState.start(panel.captureState.mode, panel.captureState.delaySeconds, panel.captureState.includePointer)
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
                text: panel.captureState.statusText
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Caption {
                objectName: "captureError"
                visible: text !== ""
                text: panel.captureState.errorMessage
                color: panel.theme.ink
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
                    Repeater {
                        model: [["file", "이미지 열기"], ["folder", "저장 폴더 열기"], ["copy", "파일 경로 복사"]]
                        TouchButton {
                            required property var modelData
                            objectName: "captureResult_" + modelData[0]
                            theme: panel.theme
                            text: modelData[1]
                            Layout.fillWidth: true
                            baseHeight: 50
                            enabled: !panel.captureState.busy && !panel.captureState.opening
                            onClicked: {
                                if (modelData[0] === "file") panel.captureState.openLastFile();
                                else if (modelData[0] === "folder") panel.captureState.openLastFolder();
                                else panel.captureState.copyLastPath();
                            }
                        }
                    }
                    Caption { text: "최근 결과는 셸을 켜 둔 동안만 표시합니다. 저장된 이미지는 종료 후에도 남습니다." }
                }
            }
        }
    }
}
