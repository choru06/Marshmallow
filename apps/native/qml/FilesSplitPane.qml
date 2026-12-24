import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: pane
    required property var host
    property string selectedLeftPath: ""
    signal transferRequested(string path, bool fromRight, bool moving)
    readonly property string selectedRightPath: entries.currentItem?.modelData.kind === "file"
        ? entries.currentItem.modelData.path : ""
    readonly property bool transferReady: available && !composing && host.currentPath.length > 0
        && host.splitPath.length > 0 && host.currentPath !== host.splitPath
    readonly property bool composing: folder.inputMethodComposing || splitSearch.inputMethodComposing
    readonly property bool available: !host.busy && !host.previewBusy && !host.copySelectionMode
    function refilter() { host.filterSplit(splitSearch.text, hiddenButton.checked, splitSort.currentValue) }

    // Keep both the verb and its direction visible at large text sizes.
    component TransferAction: MallowButton {
        Layout.minimumWidth: theme.target
        Layout.preferredWidth: theme.target
        Layout.fillWidth: true
        leftPadding: theme.spacing[0]
        rightPadding: leftPadding
    }

    Connections {
        target: pane.host
        function onSplitPathChanged() { folder.text = pane.host.splitPath }
        function onSplitChanged() { entries.currentIndex = -1 }
    }
    ColumnLayout {
        id: panel
        anchors.fill: parent
        anchors.margins: pane.theme.spacing[1]
        spacing: pane.theme.spacing[0]
        // The folder tools may scroll; the transfer row must never spill
        // through the pane into the file-open buttons below it.
        Flickable {
            id: toolsView
            objectName: "filesSplitTools"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(tools.implicitHeight, Math.max(0,
                panel.height - transfers.implicitHeight - entries.Layout.minimumHeight - panel.spacing * 2))
            Layout.maximumHeight: Layout.preferredHeight
            contentHeight: tools.implicitHeight
            contentWidth: width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollBar.vertical: ScrollBar { id: toolsBar }

            function reveal(item) {
                for (let ancestor = item; ancestor; ancestor = ancestor.parent) {
                    if (ancestor !== tools) continue
                    cancelFlick()
                    const top = item.mapToItem(tools, 0, 0).y
                    if (top < contentY) contentY = top
                    else if (top + item.height > contentY + height)
                        contentY = Math.max(0, top + item.height - height)
                    break
                }
            }
            onHeightChanged: if (visible && Window.window) Qt.callLater(reveal, Window.window.activeFocusItem)
            Connections {
                target: toolsView.Window.window
                function onActiveFocusItemChanged() {
                    if (toolsView.visible) toolsView.reveal(toolsView.Window.window.activeFocusItem)
                }
            }
            ColumnLayout {
                id: tools
                width: Math.max(0, toolsView.width - toolsBar.implicitWidth)
                spacing: panel.spacing
                MallowLabel {
                    theme: pane.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    heading: true
                    text: qsTr("다른 폴더: %1").arg(pane.host.splitPath)
                    wrapMode: Text.NoWrap
                    elide: Text.ElideMiddle
                    Accessible.name: text
                }
                MallowLabel {
                    theme: pane.theme
                    Layout.fillWidth: true
                    visible: text.length > 0
                    wrapMode: Text.Wrap
                    text: pane.host.splitError
                    Accessible.role: Accessible.AlertMessage
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: pane.theme
                        text: "↑"
                        Accessible.name: qsTr("다른 폴더의 상위 폴더")
                        enabled: pane.host.splitCanUp && pane.available
                        onClicked: pane.host.splitUp()
                    }
                    MallowField {
                        id: folder
                        objectName: "filesSplitPath"
                        theme: pane.theme
                        text: pane.host.splitPath
                        Accessible.name: qsTr("다른 폴더 경로")
                        Layout.fillWidth: true
                        enabled: pane.available
                        onAccepted: if (!inputMethodComposing) pane.host.openSplit(text)
                    }
                    MallowButton {
                        theme: pane.theme
                        text: qsTr("이동")
                        enabled: pane.available && !folder.inputMethodComposing && folder.text.length > 0
                        onClicked: pane.host.openSplit(folder.text)
                    }
                    MallowButton {
                        theme: pane.theme
                        text: "↻"
                        Accessible.name: qsTr("다른 폴더 새로고침")
                        enabled: pane.available
                        onClicked: pane.host.refreshSplit()
                    }
                }
                MallowLabel {
                    theme: pane.theme
                    Layout.fillWidth: true
                    visible: pane.host.splitLimited
                    text: qsTr("일부 항목만 표시합니다.")
                }
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: splitSearch
                        objectName: "filesSplitSearch"
                        theme: pane.theme
                        Layout.fillWidth: true
                        maximumLength: 256
                        placeholderText: qsTr("오른쪽 단어 검색")
                        Accessible.name: qsTr("오른쪽 폴더 이름 검색")
                        Accessible.description: qsTr("공백으로 구분한 모든 단어를 찾습니다. 전체 검색어를 큰따옴표로 묶으면 연속된 문구를 찾습니다.")
                        enabled: pane.available
                        onTextEdited: if (!inputMethodComposing) pane.refilter()
                        onInputMethodComposingChanged: if (!inputMethodComposing) pane.refilter()
                        function focusResults() {
                            if (!pane.available || pane.composing || entries.count === 0) return false
                            if (entries.currentIndex < 0) entries.currentIndex = 0
                            entries.cancelFlick()
                            entries.positionViewAtIndex(entries.currentIndex, ListView.Contain)
                            entries.forceActiveFocus(Qt.TabFocusReason)
                            return true
                        }
                        onAccepted: focusResults()
                        Keys.onDownPressed: event => {
                            event.accepted = (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier && focusResults()
                        }
                    }
                    MallowButton {
                        theme: pane.theme
                        text: qsTr("같은 폴더")
                        enabled: pane.available && !!pane.host.currentPath
                        onClicked: pane.host.openSplit(pane.host.currentPath)
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    ComboBox {
                        id: splitSort
                        objectName: "filesSplitSort"
                        Layout.fillWidth: true
                        Layout.minimumHeight: pane.theme.target
                        enabled: pane.available && !pane.composing
                        textRole: "label"
                        valueRole: "value"
                        model: [
                            {label: qsTr("이름순"), value: "name"},
                            {label: qsTr("큰 파일순"), value: "size"},
                            {label: qsTr("최근 수정순"), value: "modified"}
                        ]
                        Accessible.name: qsTr("오른쪽 정렬")
                        onActivated: if (!pane.composing) pane.refilter()
                    }
                    MallowButton {
                        id: hiddenButton
                        theme: pane.theme
                        text: qsTr("숨김")
                        Accessible.name: qsTr("오른쪽의 숨김 파일 표시")
                        checkable: true
                        primary: checked
                        enabled: pane.available && !pane.composing
                        onToggled: pane.refilter()
                    }
                }
            }
        }
        ListView {
            id: entries
            objectName: "filesSplitListing"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: pane.theme.target
            clip: true
            MallowLabel {
                theme: pane.theme
                width: entries.width
                anchors.centerIn: parent
                visible: pane.available && entries.count === 0
                text: qsTr("표시할 항목이 없습니다.")
            }
            model: pane.host.splitRows
            currentIndex: -1
            activeFocusOnTab: true
            keyNavigationEnabled: true
            enabled: pane.available
            spacing: 4
            Accessible.name: qsTr("다른 폴더의 파일 및 폴더")
            Accessible.description: qsTr("방향키, Home, End, Page Up, Page Down으로 이동합니다. 검색 중에는 Esc로 검색창에 돌아갑니다.")
            Keys.onPressed: event => {
                event.accepted = false
                if (!pane.available || pane.composing
                        || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return
                if (event.key === Qt.Key_Escape && splitSearch.text.length) {
                    splitSearch.forceActiveFocus(Qt.TabFocusReason)
                    splitSearch.selectAll()
                    event.accepted = true
                    return
                }
                if (count === 0) return
                let target
                if (event.key === Qt.Key_Home) target = 0
                else if (event.key === Qt.Key_End) target = count - 1
                else if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
                    const rowHeight = currentItem ? currentItem.height : pane.theme.target
                    const page = Math.max(1, Math.floor((height + spacing) / (rowHeight + spacing)))
                    const offset = event.key === Qt.Key_PageDown ? page : -page
                    target = currentIndex < 0 ? 0 : Math.max(0, Math.min(count - 1, currentIndex + offset))
                } else return
                cancelFlick()
                currentIndex = target
                positionViewAtIndex(target, ListView.Contain)
                event.accepted = true
            }
            Keys.onReturnPressed: if (currentItem && pane.available) pane.host.activateSplit(currentItem.modelData.path)
            Keys.onEnterPressed: if (currentItem && pane.available) pane.host.activateSplit(currentItem.modelData.path)
            Keys.onSpacePressed: if (currentItem && pane.available) pane.host.activateSplit(currentItem.modelData.path)
            ScrollBar.vertical: ScrollBar {}
            delegate: MallowButton {
                id: item
                required property int index
                required property var modelData
                objectName: "filesSplitEntry" + index
                theme: pane.theme
                width: entries.width
                height: Math.max(theme.target, implicitHeight)
                text: (modelData.kind === "directory" ? "▱  " : "▤  ") + modelData.name
                Accessible.name: modelData.name
                Accessible.description: modelData.kind === "directory" ? qsTr("폴더") : qsTr("파일 또는 항목")
                primary: ListView.isCurrentItem
                focusPolicy: Qt.NoFocus
                onClicked: {
                    entries.currentIndex = index
                    entries.forceActiveFocus()
                    if (modelData.kind === "directory") pane.host.activateSplit(modelData.path)
                }
            }
        }
        RowLayout {
            id: transfers
            Layout.fillWidth: true
            TransferAction {
                objectName: "filesCopyToRight"
                theme: pane.theme
                text: qsTr("복사 →")
                Accessible.name: qsTr("왼쪽 선택 파일을 오른쪽으로 복사")
                enabled: pane.transferReady && pane.selectedLeftPath.length > 0
                onClicked: pane.transferRequested(pane.selectedLeftPath, false, false)
            }
            TransferAction {
                objectName: "filesCopyToLeft"
                theme: pane.theme
                text: qsTr("← 복사")
                Accessible.name: qsTr("오른쪽 선택 파일을 왼쪽으로 복사")
                enabled: pane.transferReady && pane.selectedRightPath.length > 0
                onClicked: pane.transferRequested(pane.selectedRightPath, true, false)
            }
            TransferAction {
                objectName: "filesMoveToRight"
                theme: pane.theme
                text: qsTr("이동 →")
                Accessible.name: qsTr("왼쪽 선택 파일을 오른쪽으로 이동")
                enabled: pane.transferReady && pane.selectedLeftPath.length > 0
                onClicked: pane.transferRequested(pane.selectedLeftPath, false, true)
            }
            TransferAction {
                objectName: "filesMoveToLeft"
                theme: pane.theme
                text: qsTr("← 이동")
                Accessible.name: qsTr("오른쪽 선택 파일을 왼쪽으로 이동")
                enabled: pane.transferReady && pane.selectedRightPath.length > 0
                onClicked: pane.transferRequested(pane.selectedRightPath, true, true)
            }
        }
    }
}
