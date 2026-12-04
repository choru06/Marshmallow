import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 계산기")
    width: 390
    height: 620
    property string answer: ""
    property string errorText: ""

    function evaluate() {
        const result = host.calculate(expression.text)
        answer = result.ok ? result.text : ""
        errorText = result.error
    }
    function key(text) {
        if (text === "AC") {
            expression.clear()
        } else if (text === "=") {
            evaluate()
            return
        } else if (text === "⌫") {
            if (expression.selectionStart !== expression.selectionEnd)
                expression.remove(expression.selectionStart, expression.selectionEnd)
            else if (expression.cursorPosition > 0)
                expression.remove(expression.cursorPosition - 1, expression.cursorPosition)
        } else {
            const start = expression.selectionStart
            const end = expression.selectionEnd
            if (expression.text.length - (end - start) + text.length <= expression.maximumLength) {
                expression.remove(start, end)
                expression.insert(start, text)
                expression.cursorPosition = start + text.length
            }
        }
        expression.forceActiveFocus()
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 10
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("계산기")
                Layout.fillWidth: true
                Layout.margins: 12
            }
            MallowCard {
                theme: root.theme
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                implicitHeight: display.implicitHeight + 24
                ColumnLayout {
                    id: display
                    anchors.fill: parent
                    anchors.margins: 12
                    MallowField {
                        id: expression
                        objectName: "expression"
                        theme: root.theme
                        Layout.fillWidth: true
                        maximumLength: 128
                        placeholderText: qsTr("예: (128 + 64) × 1.5")
                        Accessible.name: qsTr("계산할 식")
                        onAccepted: root.evaluate()
                        onTextChanged: {
                            root.answer = ""
                            root.errorText = ""
                        }
                        Keys.onEscapePressed: clear()
                    }
                    MallowLabel {
                        objectName: "result"
                        theme: root.theme
                        heading: true
                        text: root.answer || "—"
                        horizontalAlignment: Text.AlignRight
                        wrapMode: Text.WrapAnywhere
                        Layout.fillWidth: true
                        Accessible.name: qsTr("계산 결과: %1").arg(text)
                    }
                    MallowLabel {
                        theme: root.theme
                        objectName: "error"
                        visible: root.errorText.length > 0
                        text: root.errorText
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        MallowButton {
                            theme: root.theme
                            text: qsTr("복사")
                            objectName: "copy"
                            enabled: root.answer.length > 0
                            Layout.fillWidth: true
                            onClicked: root.host.copyText(root.answer)
                        }
                        MallowButton {
                            theme: root.theme
                            text: qsTr("결과 사용")
                            enabled: root.answer.length > 0
                            Layout.fillWidth: true
                            onClicked: {
                                const previous = root.answer
                                expression.text = previous
                                expression.cursorPosition = previous.length
                                expression.forceActiveFocus()
                            }
                        }
                    }
                }
            }
            GridLayout {
                columns: 4
                columnSpacing: 8
                rowSpacing: 8
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Repeater {
                    model: ["AC", "(", ")", "⌫", "7", "8", "9", "÷",
                            "4", "5", "6", "×", "1", "2", "3", "−",
                            "0", ".", "=", "+"]
                    MallowButton {
                        required property string modelData
                        objectName: "key" + modelData
                        theme: root.theme
                        text: modelData
                        primary: modelData === "="
                        Layout.fillWidth: true
                        Layout.preferredWidth: 48
                        Accessible.name: modelData === "⌫" ? qsTr("한 글자 지우기")
                                         : modelData === "AC" ? qsTr("모두 지우기")
                                         : modelData === "=" ? qsTr("계산") : text
                        onClicked: root.key(modelData)
                    }
                }
            }
            Item { Layout.preferredHeight: 12 }
        }
    }
}
