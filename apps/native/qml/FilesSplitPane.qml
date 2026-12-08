import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: pane
    required property var host
    required property string leftPath
    required property bool leftIsFile
    readonly property string rightPath: entries.currentItem ? entries.currentItem.modelData.path : ""
    readonly property bool rightIsFile: !!entries.currentItem && entries.currentItem.modelData.kind === "file"
    readonly property bool canCopy: !host.busy && !host.previewBusy && host.splitPath.length > 0
        && host.currentPath.length > 0 && host.splitPath !== host.currentPath

    property string pendingPath: ""
    property string query: ""
    property bool showHidden: false
    property string sortOrder: "name"
    function refilter() { host.filterSplit(query, showHidden, sortOrder) }
    property string pendingDestination: ""
    property bool pendingFromRight: false
    function confirmMove(path, fromRight) {
        pendingPath = path
        pendingFromRight = fromRight
        pendingDestination = fromRight ? host.currentPath : host.splitPath
        moveDialog.open()
    }
    MallowConfirmDialog {
        id: moveDialog
        theme: pane.theme
        width: Math.min(420, pane.width - 16)
        title: qsTr("파일 이동")
        message: qsTr("%1을 다음 폴더로 이동합니다. 원래 위치에서는 사라집니다.\n%2")
            .arg(pane.pendingPath).arg(pane.pendingDestination)
        confirmationText: qsTr("이동")
        onAccepted: {
            const destination = pane.pendingFromRight ? pane.host.currentPath : pane.host.splitPath
            if (destination === pane.pendingDestination)
                pane.host.moveBetween(pane.pendingPath, pane.pendingFromRight)
        }
    }

    Connections {
        target: pane.host
        function onSplitChanged() {
            folder.text = pane.host.splitPath
            entries.currentIndex = -1
        }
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
                enabled: !pane.host.busy
                onAccepted: if (!inputMethodComposing) pane.host.openSplit(text)
            }
            MallowButton {
                theme: pane.theme
                text: qsTr("이동")
                enabled: !pane.host.busy && !folder.inputMethodComposing && folder.text.length > 0
                onClicked: pane.host.openSplit(folder.text)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: pane.theme
                text: "↑"
                Accessible.name: qsTr("다른 폴더의 상위 폴더")
                enabled: pane.host.splitCanUp && !pane.host.busy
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
                enabled: !pane.host.busy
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
                theme: pane.theme
                Layout.fillWidth: true
                maximumLength: 256
                placeholderText: qsTr("오른쪽 검색")
                Accessible.name: placeholderText
                enabled: !pane.host.busy
                onTextEdited: if (!inputMethodComposing) { pane.query = text; pane.refilter() }
                onInputMethodComposingChanged: if (!inputMethodComposing) { pane.query = text; pane.refilter() }
            }
            MallowButton {
                theme: pane.theme
                text: qsTr("같은 폴더")
                enabled: !pane.host.busy && !!pane.host.currentPath
                onClicked: pane.host.openSplit(pane.host.currentPath)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                Layout.fillWidth: true
                Layout.minimumHeight: pane.theme.target
                enabled: !pane.host.busy
                textRole: "label"
                valueRole: "value"
                model: [{label:qsTr("이름순"),value:"name"},{label:qsTr("크기순"),value:"size"},{label:qsTr("최근 수정순"),value:"modified"}]
                Accessible.name: qsTr("오른쪽 정렬")
                onActivated: { pane.sortOrder = currentValue; pane.refilter() }
            }
            MallowButton {
                theme: pane.theme
                text: qsTr("숨김")
                primary: pane.showHidden
                enabled: !pane.host.busy
                onClicked: { pane.showHidden = !pane.showHidden; pane.refilter() }
            }
        }
        ListView {
            id: entries
            objectName: "filesSplitListing"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: pane.host.splitRows
            currentIndex: -1
            activeFocusOnTab: true
            keyNavigationEnabled: true
            enabled: !pane.host.busy
            spacing: 4
            Accessible.name: qsTr("다른 폴더의 파일 및 폴더")
            Keys.onReturnPressed: if (currentItem && !pane.host.busy) pane.host.activateSplit(currentItem.modelData.path)
            Keys.onEnterPressed: if (currentItem && !pane.host.busy) pane.host.activateSplit(currentItem.modelData.path)
            Keys.onSpacePressed: if (currentItem && !pane.host.busy) pane.host.activateSplit(currentItem.modelData.path)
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
            visible: !pane.host.busy && entries.count === 0
            text: qsTr("표시할 항목이 없습니다.")
        }
        GridLayout {
            columns: 2
            Layout.fillWidth: true
            columnSpacing: 4
            rowSpacing: 4
            MallowButton {
                objectName: "filesCopyToRight"
                theme: pane.theme
                Layout.fillWidth: true
                text: qsTr("복사 →")
                Accessible.name: qsTr("왼쪽 파일을 오른쪽으로 복사")
                enabled: pane.canCopy && pane.leftIsFile
                onClicked: pane.host.copyBetween(pane.leftPath, false)
            }
            MallowButton {
                objectName: "filesCopyToLeft"
                theme: pane.theme
                Layout.fillWidth: true
                text: qsTr("← 복사")
                Accessible.name: qsTr("오른쪽 파일을 왼쪽으로 복사")
                enabled: pane.canCopy && pane.rightIsFile
                onClicked: pane.host.copyBetween(pane.rightPath, true)
            }
            MallowButton {
                objectName: "filesMoveToRight"
                theme: pane.theme
                Layout.fillWidth: true
                text: qsTr("이동 →")
                Accessible.name: qsTr("왼쪽 파일을 오른쪽으로 이동")
                enabled: pane.canCopy && pane.leftIsFile
                onClicked: pane.confirmMove(pane.leftPath, false)
            }
            MallowButton {
                objectName: "filesMoveToLeft"
                theme: pane.theme
                Layout.fillWidth: true
                text: qsTr("← 이동")
                Accessible.name: qsTr("오른쪽 파일을 왼쪽으로 이동")
                enabled: pane.canCopy && pane.rightIsFile
                onClicked: pane.confirmMove(pane.rightPath, true)
            }
        }
    }
}
