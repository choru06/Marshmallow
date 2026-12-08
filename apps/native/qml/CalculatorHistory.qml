import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "CalculatorFormat.js" as CalculatorFormat

// Session-local history; the host owns the records and resolves stable IDs.
Dialog {
    id: history
    required property var theme
    required property var entries
    required property var copyText
    property string copyStatus: ""
    function copyResult(entryId) {
        const entry = entries.find(row => row.id === entryId)
        if (!entry || !entry.answer) {
            copyStatus = qsTr("기록을 찾지 못했습니다")
            return false
        }
        const copied = copyText(entry.answer)
        copyStatus = copied ? qsTr("결과를 복사했습니다") : qsTr("복사하지 못했습니다")
        return copied
    }
    onEntriesChanged: copyStatus = ""
    property bool restoreInputFocus: false
    signal reuseRequested(int entryId, bool useAnswer)
    signal clearRequested()
    objectName: "calculationHistoryDialog"
    title: qsTr("계산 기록")
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    anchors.centerIn: parent
    width: Math.min(420, parent ? parent.width - 24 : 320)
    height: Math.min(520, parent ? parent.height - 24 : 360)
    padding: 12
    standardButtons: Dialog.NoButton
    background: Rectangle {
        color: history.theme.window
        radius: Math.min(history.theme.radius, width / 2, height / 2)
        border.width: 1
        border.color: history.theme.tint
    }
    header: MallowLabel {
        theme: history.theme
        heading: true
        text: history.title
        padding: 12
    }

    function reveal(item) {
        const y = item.mapToItem(rows, 0, 0).y
        if (y < historyList.contentY)
            historyList.contentY = y
        else if (y + item.height > historyList.contentY + historyList.height)
            historyList.contentY = Math.min(Math.max(0, historyList.contentHeight - historyList.height),
                                            y + item.height - historyList.height)
    }

    contentItem: ColumnLayout {
        spacing: 8
        MallowLabel {
            theme: history.theme
            Layout.fillWidth: true
            text: qsTr("최근 %1/20개 · 앱을 닫으면 지워집니다.").arg(history.entries.length)
        }
        MallowLabel {
            objectName: "historyCopyFeedback"
            theme: history.theme
            Layout.fillWidth: true
            visible: text.length > 0
            text: history.copyStatus
            Accessible.role: Accessible.AlertMessage
        }
        Flickable {
            id: historyList
            objectName: "calculationHistoryList"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: rows.height
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}
            ColumnLayout {
                id: rows
                width: historyList.width
                height: implicitHeight
                spacing: 8
                MallowLabel {
                    theme: history.theme
                    Layout.fillWidth: true
                    visible: history.entries.length === 0
                    text: qsTr("아직 계산 기록이 없습니다.")
                }
                Repeater {
                    model: history.entries
                    MallowCard {
                        id: entry
                        required property var modelData
                        required property int index
                        theme: history.theme
                        Layout.fillWidth: true
                        implicitHeight: entryContent.implicitHeight + 16
                        ColumnLayout {
                            id: entryContent
                            anchors.fill: parent
                            anchors.margins: 8
                            spacing: 4
                            MallowLabel {
                                theme: history.theme
                                Layout.fillWidth: true
                                text: entry.modelData.expression
                                wrapMode: Text.WrapAnywhere
                            }
                            MallowLabel {
                                theme: history.theme
                                heading: true
                                Layout.fillWidth: true
                                objectName: "historyResult" + entry.index
                                text: "= " + CalculatorFormat.displayAnswer(entry.modelData.answer)
                                wrapMode: Text.WrapAnywhere
                            }
                            GridLayout {
                                id: actions
                                objectName: "historyActions" + entry.index
                                Layout.fillWidth: true
                                columnSpacing: 8
                                rowSpacing: 8
                                // Intrinsic label widths reflect font scale and translation.
                                // Keep the same buttons (and focus) across reflows.
                                columns: width >= useExpression.implicitWidth + useResult.implicitWidth
                                                  + copyResultButton.implicitWidth + 2 * columnSpacing ? 3
                                    : width >= Math.max(useExpression.implicitWidth + useResult.implicitWidth
                                                       + columnSpacing, copyResultButton.implicitWidth) ? 2 : 1
                                MallowButton {
                                    id: useExpression
                                    theme: history.theme
                                    objectName: "historyExpression" + entry.index
                                    text: qsTr("식 사용")
                                    Accessible.name: qsTr("%1 식 사용").arg(entry.modelData.expression)
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: implicitWidth
                                    onActiveFocusChanged: if (activeFocus) history.reveal(useExpression)
                                    onClicked: history.reuseRequested(entry.modelData.id, false)
                                }
                                MallowButton {
                                    id: useResult
                                    theme: history.theme
                                    objectName: "historyAnswer" + entry.index
                                    text: qsTr("결과 사용")
                                    Accessible.name: qsTr("%1 결과 사용").arg(entry.modelData.answer)
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: implicitWidth
                                    onActiveFocusChanged: if (activeFocus) history.reveal(useResult)
                                    onClicked: history.reuseRequested(entry.modelData.id, true)
                                }
                                MallowButton {
                                    id: copyResultButton
                                    Layout.columnSpan: actions.columns === 2 ? 2 : 1
                                    theme: history.theme
                                    objectName: "historyCopy" + entry.index
                                    text: qsTr("복사")
                                    Accessible.name: qsTr("%1 결과 복사").arg(entry.modelData.answer)
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: implicitWidth
                                    onActiveFocusChanged: if (activeFocus) history.reveal(copyResultButton)
                                    onClicked: {
                                        history.copyResult(entry.modelData.id)
                                        history.reveal(copyResultButton)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                id: clearHistory
                objectName: "clearCalculationHistory"
                theme: history.theme
                text: qsTr("모두 지우기")
                enabled: history.entries.length > 0
                Layout.fillWidth: true
                onClicked: confirmClear.open()
            }
            MallowButton {
                id: closeHistory
                objectName: "closeCalculationHistory"
                theme: history.theme
                text: qsTr("닫기")
                Layout.fillWidth: true
                onClicked: history.close()
            }
        }
    }
    MallowConfirmDialog {
        id: confirmClear
        parent: history.parent
        theme: history.theme
        title: qsTr("계산 기록을 지울까요?")
        message: qsTr("기록만 지워집니다. 현재 입력과 결과는 유지됩니다.")
        confirmationText: qsTr("지우기")
        width: Math.min(360, parent ? parent.width - 24 : 300)
        anchors.centerIn: parent
        onAccepted: history.clearRequested()
        onClosed: {
            if (history.opened) {
                if (clearHistory.enabled) clearHistory.forceActiveFocus()
                else closeHistory.forceActiveFocus()
            }
        }
    }
    onOpened: {
        copyStatus = ""
        historyList.contentY = 0
        closeHistory.forceActiveFocus()
    }
}
