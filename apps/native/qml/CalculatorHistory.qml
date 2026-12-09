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
    property string clearStatus: ""
    property double historyGeneration: 0
    property var clearApproval: null
    readonly property bool clearApprovalValid: visible && validClearIntent(clearApproval)
    function clearIntent() {
        return {generation: historyGeneration, count: entries.length};
    }
    function validClearIntent(expected) {
        return !!expected && expected.count > 0 && expected.count === entries.length
            && expected.generation === historyGeneration;
    }
    function askClear(expected) {
        if (!visible || confirmClear.visible || !validClearIntent(expected)) {
            clearStatus = qsTr("기록이 바뀌었습니다. 다시 확인하세요.");
            return false;
        }
        clearStatus = "";
        clearApproval = expected;
        confirmClear.open();
        return true;
    }
    function finishClear() {
        const expected = clearApproval;
        clearApproval = null;
        if (!visible || !validClearIntent(expected)) {
            clearStatus = qsTr("기록이 바뀌었습니다. 다시 확인하세요.");
            return false;
        }
        clearRequested();
        return true;
    }
    property bool searchActive: false
    property bool returnToExpression: false
    readonly property string searchQuery: searchActive ? searchField.text : ""
    readonly property var filteredEntries: CalculatorFormat.filterHistory(entries, searchQuery)
    onSearchQueryChanged: {
        copyStatus = ""
        if (historyList) historyList.contentY = 0
    }

    function toggleSearch() {
        if (searchField.inputMethodComposing) return
        searchActive = !searchActive
        if (searchActive) {
            searchField.forceActiveFocus()
        } else {
            searchField.clear()
            searchToggle.forceActiveFocus()
        }
    }
    function focusFirstMatch() {
        if (searchField.inputMethodComposing || historyRepeater.count === 0) return
        const entry = historyRepeater.itemAt(0)
        if (entry) entry.focusFirstAction()
    }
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
    onEntriesChanged: {
        historyGeneration += 1;
        copyStatus = "";
        clearStatus = "";
    }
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
    header: RowLayout {
        spacing: 8
        MallowLabel {
            theme: history.theme
            heading: true
            text: history.title
            Layout.fillWidth: true
            Layout.leftMargin: 12
        }
        MallowButton {
            id: searchToggle
            objectName: "toggleHistorySearch"
            theme: history.theme
            text: history.searchActive ? qsTr("검색 닫기") : qsTr("검색")
            Accessible.name: history.searchActive ? qsTr("계산 기록 검색 닫기") : qsTr("계산 기록 검색")
            Layout.rightMargin: 12
            onClicked: history.toggleSearch()
        }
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
        RowLayout {
            visible: history.searchActive
            Layout.fillWidth: true
            MallowField {
                id: searchField
                objectName: "historySearchField"
                theme: history.theme
                Layout.fillWidth: true
                maximumLength: 128
                placeholderText: qsTr("식이나 결과 찾기")
                Accessible.name: qsTr("계산 기록 검색어")
                Accessible.description: qsTr("Enter 또는 아래 방향키로 첫 결과의 식 사용 버튼으로 이동합니다.")
                onAccepted: history.focusFirstMatch()
                Keys.onDownPressed: event => {
                    if (!inputMethodComposing && event.modifiers === Qt.NoModifier && historyRepeater.count > 0) {
                        history.focusFirstMatch()
                        event.accepted = true
                    } else event.accepted = false
                }
            }
            MallowButton {
                objectName: "clearHistorySearch"
                theme: history.theme
                text: qsTr("지우기")
                Accessible.name: qsTr("검색어 지우기")
                enabled: searchField.text.length > 0 && !searchField.inputMethodComposing
                onClicked: {
                    searchField.clear()
                    searchField.forceActiveFocus()
                }
            }
        }
        MallowLabel {
            objectName: "historyCount"
            theme: history.theme
            Layout.fillWidth: true
            text: history.searchActive
                  ? qsTr("%1/%2개 일치 · 앱을 닫으면 지워집니다.").arg(history.filteredEntries.length).arg(history.entries.length)
                  : qsTr("최근 %1/20개 · 앱을 닫으면 지워집니다.").arg(history.entries.length)
        }
        MallowLabel {
            objectName: "historyCopyFeedback"
            theme: history.theme
            Layout.fillWidth: true
            visible: text.length > 0
            text: history.copyStatus
            Accessible.role: Accessible.AlertMessage
        }
        MallowLabel {
            objectName: "historyClearFeedback"
            theme: history.theme
            Layout.fillWidth: true
            visible: text.length > 0
            text: history.clearStatus
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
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
                MallowLabel {
                    theme: history.theme
                    Layout.fillWidth: true
                    visible: history.entries.length > 0 && history.filteredEntries.length === 0
                    text: qsTr("일치하는 기록이 없어요. 검색어를 바꿔 보세요.")
                }
                Repeater {
                    id: historyRepeater
                    model: history.filteredEntries
                    MallowCard {
                        id: entry
                        required property var modelData
                        required property int index
                        function focusFirstAction() { useExpression.forceActiveFocus() }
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
                property var heldIntent: undefined
                onPressed: heldIntent = history.clearIntent()
                onCanceled: heldIntent = undefined
                onClicked: {
                    const expected = heldIntent === undefined ? history.clearIntent() : heldIntent;
                    heldIntent = undefined;
                    history.askClear(expected);
                }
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
        objectName: "historyClearConfirmation"
        message: history.clearApprovalValid
            ? qsTr("검색 결과와 관계없이 현재 기록 %1개를 모두 지웁니다. 현재 입력과 결과는 유지됩니다.").arg(history.clearApproval.count)
            : qsTr("확인하는 동안 기록이 바뀌었습니다. 취소하고 다시 확인하세요.")
        confirmationText: qsTr("지우기")
        confirmationEnabled: history.clearApprovalValid
        width: Math.min(360, parent ? parent.width - 24 : 300)
        anchors.centerIn: parent
        onAccepted: history.finishClear()
        onClosed: {
            history.clearApproval = null;
            if (history.opened) {
                if (clearHistory.enabled) clearHistory.forceActiveFocus()
                else closeHistory.forceActiveFocus()
            }
        }
    }
    onAboutToHide: {
        clearApproval = null;
        if (confirmClear.visible) confirmClear.reject();
    }
    onOpened: {
        copyStatus = ""
        clearStatus = ""
        historyList.contentY = 0
        if (searchActive) searchField.forceActiveFocus()
        else closeHistory.forceActiveFocus()
    }
}
