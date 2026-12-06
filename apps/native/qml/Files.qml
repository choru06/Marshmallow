import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 파일")
    width: 840
    height: 620
    property bool gridMode: false
    property string copyStatus: ""
    readonly property string selectedPath: listing.currentItem ? listing.currentItem.modelData.path : ""
    readonly property bool canPreview: listing.currentItem !== null && listing.currentItem !== undefined
        && !!listing.currentItem.modelData.previewKind && !host.busy && !host.previewBusy
    function showPreview() {
        if (canPreview && !previewDialog.visible && host.requestPreview(selectedPath)) {
            previewDialog.targetPath = selectedPath
            previewDialog.open()
        }
    }
    function activateCurrent(previewFile) {
        if (!listing.currentItem || host.busy) return
        if (listing.currentItem.modelData.kind === "directory")
            host.activateEntry(listing.currentItem.modelData.path)
        else if (previewFile) showPreview()
    }
    function copyPath() {
        copyStatus = host.copyEntryPath(selectedPath || host.currentPath)
                   ? qsTr("경로를 복사했습니다.") : qsTr("복사하지 못했습니다.")
        copyTimer.restart()
    }
    Timer {
        id: copyTimer
        interval: 2000
        onTriggered: root.copyStatus = ""
    }
    MallowConfirmDialog {
        id: previewDialog
        objectName: "filesPreviewDialog"
        parent: Overlay.overlay
        theme: root.theme
        property string targetPath: ""
        width: Math.min(680, parent.width - 32)
        height: Math.min(580, parent.height - 32)
        title: qsTr("빠른 미리보기")
        cancelText: qsTr("닫기")
        confirmationText: qsTr("경로 복사")
        onAccepted: root.host.copyEntryPath(targetPath)
        onClosed: {
            root.host.cancelPreview()
            if (root.visible) listing.forceActiveFocus()
        }
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: root.host.preview.name || ""
                textFormat: Text.PlainText
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
            }
            MallowLabel {
                theme: root.theme
                objectName: "filesPreviewStatus"
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.host.preview.kind === "loading" ? qsTr("미리보기를 읽는 중…")
                    : root.host.preview.kind === "error" ? root.host.preview.message
                    : root.host.preview.kind === "image" ? qsTr("%1 × %2 px · 축소 미리보기").arg(root.host.preview.width).arg(root.host.preview.height)
                    : root.host.preview.truncated ? qsTr("앞부분 64 KiB만 표시합니다.") : ""
            }
            ScrollView {
                visible: root.host.preview.kind === "text"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                MallowTextArea {
                    objectName: "filesPreviewText"
                    theme: root.theme
                    readOnly: true
                    textFormat: TextEdit.PlainText
                    text: root.host.preview.text || ""
                    Accessible.name: qsTr("읽기 전용 파일 미리보기")
                }
            }
            Image {
                objectName: "filesPreviewImage"
                readonly property bool previewReady: status === Image.Ready
                visible: root.host.preview.kind === "image"
                Layout.fillWidth: true
                Layout.fillHeight: true
                fillMode: Image.PreserveAspectFit
                source: root.host.preview.source || ""
                cache: false
                Accessible.name: qsTr("이미지 미리보기")
            }
            Item {
                Layout.fillHeight: true
                visible: root.host.preview.kind !== "text" && root.host.preview.kind !== "image"
            }
        }
    }
    Component.onCompleted: host.goHome()
    onClosing: host.closeBrowser()
    Connections {
        target: root.host
        function onPathChanged() {
            pathField.text = root.host.currentPath
            listing.currentIndex = -1
            listing.positionViewAtBeginning()
            root.copyStatus = ""
        }
        function onSnapshotChanged() {
            listing.currentIndex = -1
        }
    }
    Shortcut {
        sequence: "Ctrl+L"
        enabled: !previewDialog.visible
        onActivated: { pathField.forceActiveFocus(); pathField.selectAll() }
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: !previewDialog.visible
        onActivated: { searchField.forceActiveFocus(); searchField.selectAll() }
    }
    Shortcut { sequence: "Alt+Left"; enabled: !previewDialog.visible && !root.host.busy && root.host.canBack; onActivated: root.host.goBack() }
    Shortcut { sequence: "Alt+Right"; enabled: !previewDialog.visible && !root.host.busy && root.host.canForward; onActivated: root.host.goForward() }
    Shortcut { sequence: "Alt+Up"; enabled: !previewDialog.visible && !root.host.busy && root.host.canUp; onActivated: root.host.goUp() }
    Shortcut { sequence: "F5"; enabled: !previewDialog.visible && !root.host.busy; onActivated: root.host.refreshFiles() }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("파일")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "filesHome"
                theme: root.theme
                text: qsTr("홈")
                enabled: !root.host.busy
                onClicked: root.host.goHome()
            }
            MallowButton {
                objectName: "filesRefresh"
                theme: root.theme
                text: qsTr("새로고침")
                enabled: !root.host.busy
                onClicked: root.host.refreshFiles()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            MallowButton {
                objectName: "filesBack"
                theme: root.theme
                text: "←"
                Accessible.name: qsTr("이전 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canBack
                onClicked: root.host.goBack()
            }
            MallowButton {
                objectName: "filesForward"
                theme: root.theme
                text: "→"
                Accessible.name: qsTr("다음 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canForward
                onClicked: root.host.goForward()
            }
            MallowButton {
                objectName: "filesUp"
                theme: root.theme
                text: "↑"
                Accessible.name: qsTr("상위 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canUp
                onClicked: root.host.goUp()
            }
            MallowField {
                id: pathField
                objectName: "filesPath"
                theme: root.theme
                text: root.host.homePath
                Accessible.name: qsTr("폴더 절대 경로")
                Layout.fillWidth: true
                enabled: !root.host.busy
                onAccepted: if (!inputMethodComposing) root.host.openDirectory(text)
            }
            MallowButton {
                objectName: "filesGo"
                theme: root.theme
                text: qsTr("이동")
                enabled: !root.host.busy && !pathField.inputMethodComposing && pathField.text.length > 0
                onClicked: root.host.openDirectory(pathField.text)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowField {
                id: searchField
                objectName: "filesSearch"
                theme: root.theme
                placeholderText: qsTr("이 폴더에서 찾기")
                Accessible.name: qsTr("이 폴더의 이름 검색")
                Layout.fillWidth: true
                maximumLength: 256
                onTextEdited: if (!inputMethodComposing) root.host.filterFiles(text, hiddenSwitch.checked)
                onInputMethodComposingChanged: if (!inputMethodComposing) root.host.filterFiles(text, hiddenSwitch.checked)
                Keys.onEscapePressed: event => {
                    if (inputMethodComposing || !text.length) { event.accepted = false; return }
                    clear()
                    root.host.filterFiles("", hiddenSwitch.checked)
                    event.accepted = true
                }
            }
            MallowButton {
                objectName: "filesViewMode"
                theme: root.theme
                text: root.gridMode ? qsTr("목록") : qsTr("격자")
                Accessible.name: root.gridMode ? qsTr("목록 보기로 전환") : qsTr("격자 보기로 전환")
                onClicked: root.gridMode = !root.gridMode
            }
        }
        MallowSwitch {
            id: hiddenSwitch
            objectName: "filesHidden"
            theme: root.theme
            text: qsTr("숨김 파일 표시")
            Layout.fillWidth: true
            onToggled: root.host.filterFiles(searchField.text, checked)
        }
        MallowLabel {
            theme: root.theme
            objectName: "filesError"
            visible: root.host.error.length > 0
            text: root.host.error
            Accessible.role: Accessible.AlertMessage
            Layout.fillWidth: true
        }
        MallowCard {
            theme: root.theme
            Layout.fillWidth: true
            Layout.fillHeight: true
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 8
                spacing: 4
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.host.currentPath.length > 0
                    text: root.host.currentPath
                    color: root.theme.muted
                    font.pixelSize: root.theme.caption
                    wrapMode: Text.NoWrap
                    elide: Text.ElideMiddle
                    Accessible.name: qsTr("현재 폴더: %1").arg(text)
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.host.limited || root.host.skipped > 0
                    text: (root.host.limited ? qsTr("최대 5,000개 항목만 조회했습니다. ") : "")
                        + (root.host.skipped ? qsTr("%1개 항목을 표시하지 못했습니다.").arg(root.host.skipped) : "")
                }
                GridView {
                    id: listing
                    objectName: "filesListing"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    enabled: !root.host.busy
                    activeFocusOnTab: true
                    keyNavigationEnabled: true
                    model: root.host.rows
                    cellWidth: root.gridMode ? width / Math.max(1, Math.floor(width / 136)) : width
                    cellHeight: root.gridMode ? Math.max(108, root.theme.body * 4 + 48) : Math.max(64, root.theme.body * 2 + 28)
                    Accessible.name: qsTr("파일 및 폴더")
                    Accessible.description: qsTr("방향키로 이동하고 Enter 또는 Space로 폴더를 열거나 지원 파일을 미리 봅니다.")
                    ScrollBar.vertical: ScrollBar {}
                    function handleActivationKey(event) {
                        if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)
                                && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier) {
                            event.accepted = true
                            if (!event.isAutoRepeat) root.activateCurrent(true)
                        }
                    }
                    Keys.onPressed: event => handleActivationKey(event)
                    delegate: MallowButton {
                        id: entry
                        required property var modelData
                        required property int index
                        objectName: "fileEntry" + index
                        theme: root.theme
                        width: listing.cellWidth - 4
                        height: listing.cellHeight - 4
                        focusPolicy: Qt.NoFocus
                        Keys.onPressed: event => listing.handleActivationKey(event)
                        text: modelData.name
                        primary: GridView.isCurrentItem
                        Accessible.name: modelData.name
                        Accessible.description: metadata
                        readonly property string metadata: modelData.kind === "directory" ? qsTr("폴더")
                            : modelData.kind === "link" ? qsTr("심볼릭 링크")
                            : modelData.kind === "file" ? qsTr("파일 · %1 B").arg(modelData.size)
                            : qsTr("특수 항목")
                        readonly property color ink: down && enabled ? pressedInk : restingInk
                        onClicked: {
                            listing.currentIndex = index
                            listing.forceActiveFocus()
                            root.activateCurrent(false)
                        }
                        contentItem: GridLayout {
                            columns: root.gridMode ? 1 : 2
                            rowSpacing: 3
                            columnSpacing: 10
                            transform: Translate { y: entry.paintedY }
                            Item {
                                Layout.preferredWidth: 36
                                Layout.preferredHeight: 32
                                Layout.alignment: root.gridMode ? Qt.AlignHCenter : Qt.AlignVCenter
                                Accessible.ignored: true
                                Rectangle {
                                    visible: entry.modelData.kind === "directory"
                                    x: 3; y: 2; width: 15; height: 9
                                    radius: 3; color: entry.ink
                                }
                                Rectangle {
                                    x: entry.modelData.kind === "directory" ? 1 : 7
                                    y: entry.modelData.kind === "directory" ? 7 : 1
                                    width: entry.modelData.kind === "directory" ? 34 : 22
                                    height: entry.modelData.kind === "directory" ? 22 : 29
                                    radius: 4
                                    color: "transparent"
                                    border.width: 2
                                    border.color: entry.ink
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    Layout.fillWidth: true
                                    text: entry.modelData.name
                                    textFormat: Text.PlainText
                                    color: entry.ink
                                    font: entry.font
                                    elide: Text.ElideRight
                                    horizontalAlignment: root.gridMode ? Text.AlignHCenter : Text.AlignLeft
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: entry.metadata
                                    textFormat: Text.PlainText
                                    color: entry.ink
                                    font.family: entry.font.family
                                    font.pixelSize: root.theme.caption
                                    elide: Text.ElideRight
                                    horizontalAlignment: root.gridMode ? Text.AlignHCenter : Text.AlignLeft
                                }
                            }
                        }
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    visible: root.host.busy || listing.count === 0
                    text: root.host.busy ? qsTr("폴더를 읽는 중…")
                        : searchField.text.length ? qsTr("검색 결과가 없습니다.")
                        : qsTr("표시할 항목이 없습니다.")
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: root.copyStatus || qsTr("%1개 항목").arg(listing.count)
                color: root.theme.muted
            }
            MallowButton {
                objectName: "filesPreview"
                theme: root.theme
                text: qsTr("미리보기")
                enabled: root.canPreview
                onClicked: root.showPreview()
            }
            MallowButton {
                objectName: "filesCopyPath"
                theme: root.theme
                text: qsTr("경로 복사")
                Accessible.name: root.selectedPath ? qsTr("선택 항목 경로 복사") : qsTr("현재 폴더 경로 복사")
                enabled: !root.host.busy && root.host.currentPath.length > 0
                onClicked: root.copyPath()
            }
        }
    }
}
