import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: pane
    required property var host
    readonly property bool composing: folder.inputMethodComposing || splitSearch.inputMethodComposing
    readonly property bool available: !host.busy && !host.previewBusy && !host.copySelectionMode
    function refilter() { host.filterSplit(splitSearch.text, hiddenButton.checked, splitSort.currentValue) }

    Connections {
        target: pane.host
        function onSplitPathChanged() { folder.text = pane.host.splitPath }
        function onSplitChanged() { entries.currentIndex = -1 }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 8
        spacing: 6
        MallowLabel {
            theme: pane.theme
            heading: true
            text: qsTr("다른 폴더")
            Layout.fillWidth: true
        }
        RowLayout {
            Layout.fillWidth: true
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
            MallowLabel {
                theme: pane.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
                text: pane.host.splitPath
                Accessible.name: qsTr("다른 폴더: %1").arg(text)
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
                placeholderText: qsTr("오른쪽 검색")
                Accessible.name: placeholderText
                enabled: pane.available
                onTextEdited: if (!inputMethodComposing) pane.refilter()
                onInputMethodComposingChanged: if (!inputMethodComposing) pane.refilter()
                function focusResults() {
                    if (inputMethodComposing || entries.count === 0) return false
                    if (entries.currentIndex < 0) entries.currentIndex = 0
                    entries.forceActiveFocus(Qt.TabFocusReason)
                    return true
                }
                onAccepted: focusResults()
                Keys.onDownPressed: event => {
                    event.accepted = event.modifiers === Qt.NoModifier && focusResults()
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
        ListView {
            id: entries
            objectName: "filesSplitListing"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: pane.theme.target
            clip: true
            model: pane.host.splitRows
            currentIndex: -1
            activeFocusOnTab: true
            keyNavigationEnabled: true
            enabled: pane.available
            spacing: 4
            Accessible.name: qsTr("다른 폴더의 파일 및 폴더")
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
        MallowLabel {
            theme: pane.theme
            Layout.fillWidth: true
            visible: pane.available && entries.count === 0
            text: qsTr("표시할 항목이 없습니다.")
        }
        MallowLabel {
            theme: pane.theme
            Layout.fillWidth: true
            visible: text.length > 0
            wrapMode: Text.Wrap
            text: pane.host.splitError
            Accessible.role: Accessible.AlertMessage
        }
    }
}
