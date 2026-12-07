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
    readonly property bool widePlaces: width >= 800
    property bool placesOpen: false
    readonly property bool showingCompactPlaces: !widePlaces && placesOpen
    function togglePlaces() {
        if (widePlaces) return
        placesOpen = !placesOpen
        if (placesOpen) {
            host.reloadPlaces()
            placesHome.forceActiveFocus()
        } else listing.forceActiveFocus()
    }
    function returnToFiles() {
        if (!widePlaces) {
            placesOpen = false
            listing.forceActiveFocus()
        }
    }
    onWidePlacesChanged: if (widePlaces) placesOpen = false
    property string copyStatus: ""
    readonly property string selectedPath: listing.currentItem ? listing.currentItem.modelData.path : ""
    readonly property bool canPreview: listing.currentItem !== null && listing.currentItem !== undefined
        && !!listing.currentItem.modelData.previewKind && !host.busy && !host.previewBusy
    readonly property bool selectedFile: !!listing.currentItem
        && listing.currentItem.modelData.kind === "file"
    readonly property bool canOpen: selectedFile && listing.currentItem.modelData.canOpen === true
        && !host.busy && !host.previewBusy && !previewDialog.visible && !showingCompactPlaces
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
    readonly property bool canStageCopy: !!listing.currentItem && listing.currentItem.modelData.kind === "file"
        && !host.busy && !host.previewBusy && !previewDialog.visible && !copyDialog.visible
    readonly property bool canPasteCopy: !!host.copySource.path && !!host.currentPath
        && !host.busy && !host.previewBusy && !previewDialog.visible && !copyDialog.visible
    function confirmPaste() {
        if (!canPasteCopy) return
        copyDialog.sourcePath = host.copySource.path
        copyDialog.destinationPath = host.currentPath
        copyDialog.open()
    }

    function changeOrder(order) {
        // A row index can refer to a different file after reordering.
        const path = selectedPath
        if (!host.sortFiles(order)) return
        listing.forceLayout()
        const index = path ? host.rows.findIndex(row => row.path === path) : -1
        listing.currentIndex = index
        if (index >= 0) listing.positionViewAtIndex(index, GridView.Contain)
        else listing.positionViewAtBeginning()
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
    MallowConfirmDialog {
        id: copyDialog
        objectName: "filesCopyDialog"
        parent: Overlay.overlay
        theme: root.theme
        property string sourcePath: ""
        property string destinationPath: ""
        width: Math.min(440, parent.width - 32)
        height: Math.min(380, parent.height - 32)
        title: qsTr("파일 복사")
        confirmationText: qsTr("복사")
        message: qsTr("다음 폴더에 복사합니다. 같은 이름의 파일은 덮어쓰지 않습니다.")
        contentItem: ScrollView {
            id: copyDetails
            contentWidth: availableWidth
            clip: true
            ColumnLayout {
                width: copyDetails.availableWidth
                height: implicitHeight
                spacing: 8
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: copyDialog.message
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    textFormat: Text.PlainText
                    text: qsTr("원본: %1").arg(copyDialog.sourcePath)
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    textFormat: Text.PlainText
                    text: qsTr("대상: %1").arg(copyDialog.destinationPath)
                }
            }
        }
        onAccepted: root.host.pasteCopy(sourcePath, destinationPath)
        onClosed: if (root.visible && !root.host.busy) listing.forceActiveFocus()
    }
    Component.onCompleted: host.goHome()
    onClosing: host.closeBrowser()
    Connections {
        target: root.host
        function onPathChanged() {
            pathField.text = root.host.currentPath
            listing.currentIndex = -1
            listing.positionViewAtBeginning()
            root.returnToFiles()
            root.copyStatus = ""
        }
        function onSnapshotChanged() {
            listing.currentIndex = -1
        }
    }
    Shortcut {
        sequence: "Ctrl+L"
        enabled: !previewDialog.visible && !copyDialog.visible
        onActivated: { root.returnToFiles(); pathField.forceActiveFocus(); pathField.selectAll() }
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: !previewDialog.visible && !copyDialog.visible
        onActivated: { root.returnToFiles(); searchField.forceActiveFocus(); searchField.selectAll() }
    }
    Shortcut { sequence: "Alt+Left"; enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canBack; onActivated: root.host.goBack() }
    Shortcut { sequence: "Alt+Right"; enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canForward; onActivated: root.host.goForward() }
    Shortcut { sequence: "Alt+Up"; enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canUp; onActivated: root.host.goUp() }
    Shortcut { sequence: "Ctrl+C"; enabled: listing.activeFocus && root.canStageCopy; onActivated: root.host.stageCopy(root.selectedPath) }
    Shortcut { sequence: "Ctrl+V"; enabled: listing.activeFocus && root.canPasteCopy; onActivated: root.confirmPaste() }
    Shortcut { sequence: "F5"; enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy; onActivated: root.host.refreshFiles() }
    Shortcut { sequence: "Ctrl+O"; enabled: root.canOpen && !copyDialog.visible; onActivated: root.host.openEntry(root.selectedPath) }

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
                objectName: "filesPlaces"
                theme: root.theme
                visible: !root.widePlaces
                text: root.placesOpen ? qsTr("파일") : qsTr("장소")
                Accessible.name: root.placesOpen ? qsTr("파일 목록으로 돌아가기") : qsTr("빠른 이동 장소 보기")
                onClicked: root.togglePlaces()
            }
            MallowButton {
                objectName: "filesHome"
                theme: root.theme
                text: qsTr("홈")
                enabled: !root.host.busy
                onClicked: { root.returnToFiles(); root.host.goHome() }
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
                enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canBack
                onClicked: root.host.goBack()
            }
            MallowButton {
                objectName: "filesForward"
                theme: root.theme
                text: "→"
                Accessible.name: qsTr("다음 폴더")
                enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canForward
                onClicked: root.host.goForward()
            }
            MallowButton {
                objectName: "filesUp"
                theme: root.theme
                text: "↑"
                Accessible.name: qsTr("상위 폴더")
                enabled: !previewDialog.visible && !copyDialog.visible && !root.host.busy && root.host.canUp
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
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 8
            MallowCard {
                id: placesCard
                objectName: "filesPlacesPanel"
                theme: root.theme
                visible: root.widePlaces || root.placesOpen
                enabled: visible
                Accessible.ignored: !visible
                Layout.fillWidth: !root.widePlaces
                Layout.preferredWidth: root.widePlaces ? 228 : 0
                Layout.fillHeight: true
                ScrollView {
                    id: placesScroll
                    anchors.fill: parent
                    anchors.margins: 8
                    contentWidth: availableWidth
                    clip: true
                    ColumnLayout {
                        width: placesScroll.availableWidth
                        height: implicitHeight
                        spacing: 4
                        MallowLabel {
                            theme: root.theme
                            heading: true
                            text: qsTr("빠른 이동")
                            Layout.fillWidth: true
                        }
                        MallowButton {
                            id: placesHome
                            objectName: "placesHome"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("홈 폴더")
                            primary: root.host.currentPath === root.host.homePath
                            enabled: !root.host.busy
                            onClicked: { root.returnToFiles(); root.host.goHome() }
                        }
                        MallowButton {
                            objectName: "placesRoot"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("파일 시스템 /")
                            primary: root.host.currentPath === "/"
                            enabled: !root.host.busy
                            onClicked: { root.returnToFiles(); root.host.openDirectory("/") }
                        }
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("즐겨찾기")
                            heading: true
                            Layout.fillWidth: true
                        }
                        MallowButton {
                            objectName: "filesToggleFavorite"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: root.host.currentFavorite ? qsTr("현재 폴더 해제") : qsTr("현재 폴더 추가")
                            Accessible.name: root.host.currentFavorite ? qsTr("현재 폴더 즐겨찾기 해제") : qsTr("현재 폴더 즐겨찾기 추가")
                            enabled: !root.host.busy && root.host.currentPath.length > 0
                            onClicked: root.host.toggleCurrentFavorite()
                        }
                        Repeater {
                            model: root.host.favorites
                            delegate: RowLayout {
                                id: favoriteRow
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                spacing: 4
                                MallowButton {
                                    id: favoriteButton
                                    objectName: "favoriteOpen" + favoriteRow.index
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    text: favoriteRow.modelData.name
                                    primary: root.host.currentPath === favoriteRow.modelData.path
                                    enabled: !root.host.busy
                                    Accessible.name: favoriteRow.modelData.name
                                    Accessible.description: favoriteRow.modelData.path
                                    contentItem: ColumnLayout {
                                            spacing: 2
                                            transform: Translate { y: favoriteButton.paintedY }
                                            Text {
                                                Layout.fillWidth: true
                                                textFormat: Text.PlainText
                                                text: favoriteRow.modelData.name
                                                color: favoriteButton.down && favoriteButton.enabled ? favoriteButton.pressedInk : favoriteButton.restingInk
                                                font: favoriteButton.font
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                textFormat: Text.PlainText
                                                text: favoriteRow.modelData.path
                                                color: favoriteButton.down && favoriteButton.enabled ? favoriteButton.pressedInk : favoriteButton.restingInk
                                                font.family: favoriteButton.font.family
                                                font.pixelSize: root.theme.caption
                                                elide: Text.ElideMiddle
                                            }
                                        }
                                    onClicked: {
                                        root.returnToFiles()
                                        root.host.openFavorite(favoriteRow.modelData.path)
                                    }
                                }
                                MallowButton {
                                    objectName: "favoriteRemove" + favoriteRow.index
                                    theme: root.theme
                                    text: "×"
                                    Accessible.name: qsTr("%1 즐겨찾기 해제").arg(favoriteRow.modelData.path)
                                    enabled: !root.host.busy
                                    onClicked: {
                                        placesHome.forceActiveFocus()
                                        root.host.removeFavorite(favoriteRow.modelData.path)
                                    }
                                }
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            visible: root.host.favorites.length === 0
                            text: qsTr("자주 쓰는 폴더를 추가하세요.")
                        }
                        MallowButton {
                            objectName: "filesReloadPlaces"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("즐겨찾기 새로고침")
                            onClicked: root.host.reloadPlaces()
                        }
                    }
                }
            }
            MallowCard {
                theme: root.theme
                visible: !root.showingCompactPlaces
                enabled: visible
                Accessible.ignored: !visible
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
                    GridLayout {
                        objectName: "filesSortGrid"
                        Layout.fillWidth: true
                        columns: width >= Math.max(300, root.theme.body * 20) ? 3 : 2
                        columnSpacing: 4
                        rowSpacing: 4
                        Repeater {
                            model: [
                                {order: "name", key: "filesSortName", label: qsTr("이름순"), spoken: qsTr("이름 오름차순 정렬")},
                                {order: "size", key: "filesSortSize", label: qsTr("큰 파일순"), spoken: qsTr("파일 크기 내림차순 정렬")},
                                {order: "modified", key: "filesSortModified", label: qsTr("최근 수정순"), spoken: qsTr("최근 수정한 파일 먼저 정렬")}
                            ]
                            MallowButton {
                                required property var modelData
                                objectName: modelData.key
                                theme: root.theme
                                Layout.fillWidth: true
                                enabled: !root.host.busy && !previewDialog.visible
                                primary: root.host.order === modelData.order
                                text: modelData.label
                                Accessible.name: modelData.spoken
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: primary
                                Accessible.onToggleAction: if (enabled) root.changeOrder(modelData.order)
                                onClicked: root.changeOrder(modelData.order)
                            }
                        }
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
                                : modelData.kind === "file" ? (root.host.order === "modified"
                                    ? qsTr("수정 · %1").arg(Qt.formatDateTime(new Date(modelData.modifiedMs), "yyyy-MM-dd hh:mm"))
                                    : qsTr("파일 · %1 B").arg(modelData.size))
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
                        text: root.host.copyBusy ? qsTr("파일을 복사하는 중…")
                            : root.host.busy ? qsTr("폴더를 읽는 중…")
                            : searchField.text.length ? qsTr("검색 결과가 없습니다.")
                            : qsTr("표시할 항목이 없습니다.")
                    }
                }
            }
        }
        MallowLabel {
            theme: root.theme
            objectName: "filesPlacesError"
            Layout.fillWidth: true
            visible: root.host.placesError.length > 0
            text: root.host.placesError
        }
        ColumnLayout {
            visible: !root.showingCompactPlaces || root.host.copyBusy
            Layout.fillWidth: true
            spacing: 4
            MallowLabel {
                theme: root.theme
                objectName: "filesCopyMessage"
                visible: !!root.host.copySource.path || !!root.host.copyMessage
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: root.host.copyBusy && root.host.copySource.size > 0
                    ? qsTr("%1 · %2%").arg(root.host.copyMessage).arg(Math.floor(root.host.copyProgress * 100))
                    : root.host.copyMessage || qsTr("복사할 파일: %1").arg(root.host.copySource.name || "")
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            RowLayout {
                Layout.fillWidth: true
                visible: root.host.copyBusy
                ProgressBar {
                    objectName: "filesCopyProgress"
                    Layout.fillWidth: true
                    from: 0
                    to: 1
                    value: root.host.copyProgress
                    indeterminate: root.host.copySource.size === 0
                    Accessible.name: qsTr("파일 복사 진행률")
                }
                MallowButton {
                    objectName: "filesCancelCopy"
                    theme: root.theme
                    text: qsTr("취소")
                    onClicked: root.host.cancelCopy()
                }
            }
            RowLayout {
                visible: !root.host.copyBusy
                Layout.fillWidth: true
                MallowButton {
                    objectName: "filesStageCopy"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("파일 복사")
                    enabled: root.canStageCopy
                    onClicked: root.host.stageCopy(root.selectedPath)
                }
                MallowButton {
                    objectName: "filesPasteCopy"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("붙여넣기")
                    enabled: root.canPasteCopy
                    onClicked: root.confirmPaste()
                }
                MallowButton {
                    objectName: "filesClearCopy"
                    theme: root.theme
                    text: "×"
                    Accessible.name: qsTr("복사 대상 선택 해제")
                    visible: !!root.host.copySource.path
                    enabled: !root.host.busy
                    onClicked: root.host.clearCopy()
                }
            }
        }
        MallowButton {
            objectName: "filesOpen"
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.showingCompactPlaces && root.selectedFile
            enabled: root.canOpen
            text: qsTr("기본 앱으로 열기")
            Accessible.name: text
            Accessible.description: enabled ? qsTr("Ctrl+O") : qsTr("지원하는 일반 파일만 열 수 있습니다.")
            onClicked: root.host.openEntry(root.selectedPath)
        }
        MallowLabel {
            objectName: "filesOpenStatus"
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.showingCompactPlaces && root.host.openMessage.length > 0
            text: root.host.openMessage
            Accessible.role: Accessible.AlertMessage
        }
        RowLayout {
            visible: !root.showingCompactPlaces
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
