import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "FileTypes.js" as FileTypes
import "FileViewport.js" as FileViewport
import "../../../companion-shell/Format.js" as Format

MallowWindow {
    id: root
    title: qsTr("마시멜로 파일")
    width: 840
    height: 620
    // Budget against the natural controls, not the live listing height: the
    // latter changes when the header folds, a file is selected or tools open.
    readonly property real navigationHeight: Math.max(theme.target, pathField.implicitHeight,
        searchField.implicitHeight)
    readonly property real commandHeight: Math.max(navigationHeight, filterButton.implicitHeight)
    // Two lines, a target-sized face, and a gap between adjacent cells.
    readonly property real rowHeight: Math.max(theme.target + theme.spacing[2],
        2 * theme.body + 2 * theme.spacing[2]) + theme.spacing[0]
    readonly property real thumbnailHeight: theme.target + theme.spacing[4]
    readonly property real preferredCellHeight: gridMode
        ? rowHeight + thumbnailHeight + 2 * theme.spacing[1] : rowHeight
    readonly property real fileChrome: resultRow.implicitHeight + toolsRow.implicitHeight
        + 2 * theme.spacing[0] + fileDetails.implicitHeight
    // Four navigation rows, the file pane and a one-line footer. The open
    // filter band adds the hidden-file switch. Keep the existing short-window
    // policy and fold earlier if a full tile won't fit.
    readonly property int navigationRows: toolPanel === "filter" ? 5 : 4
    readonly property real expandedSpace: height - 2 * theme.spacing[2] - navigationRows * commandHeight
        - (navigationRows + 1) * theme.spacing[1] - 2 * theme.spacing[1] - fileChrome
    readonly property bool compactHeader: height < 2 * theme.spacing[2]
        + 5 * navigationHeight + 4 * theme.spacing[1] + 6 * (theme.target + theme.spacing[0])
        || expandedSpace < preferredCellHeight
            + (toolPanel === "filter" ? filterButton.implicitHeight + theme.spacing[1] : 0)
    // Reset shares the filter band. Offer spare space in whole rows after
    // reserving one result, and never shrink an interactive filter target.
    readonly property real filterBudget: Math.max(filterButton.implicitHeight, (compactHeader
        ? height - commandHeight - 7 * theme.spacing[0] - fileChrome
        : expandedSpace - theme.spacing[1]) - preferredCellHeight)
    readonly property real navigationInset: compactHeader ? navigation.width + theme.spacing[0] : 0
    property Item navigationRow: homeRow
    onActiveFocusItemChanged: {
        // Remember the focused row *before* a resize, including an IME preedit.
        for (let item = activeFocusItem; item; item = item.parent) {
            if (item === homeRow || item === tabsRow || item === pathRow
                    || item === searchRow || item === filterRow) {
                navigationRow = item
                break
            }
        }
    }
    function showSearch(reason) {
        navigationRow = searchRow
        searchField.forceActiveFocus(reason)
    }
    function editLocation(search) {
        if (compactHeader) closeTools()
        returnToFiles()
        if (search) {
            showSearch(Qt.ShortcutFocusReason)
            searchField.selectAll()
        } else {
            navigationRow = pathRow
            pathField.forceActiveFocus(Qt.ShortcutFocusReason)
            pathField.selectAll()
        }
    }
    readonly property bool gridMode: host.gridMode
    property bool splitOpen: false
    // No hidden right-hand controls at startup. Once requested, keep the
    // pane alive across close/resize so its editing and navigation survive.
    property bool splitEverOpened: false
    onSplitOpenChanged: if (splitOpen) splitEverOpened = true
    readonly property bool splitComposing: !!splitLoader.item && splitLoader.item.composing
    readonly property bool splitVisible: splitOpen && width >= 720 && height >= 720
    onSplitVisibleChanged: if (!splitVisible && host.copyRecovery.split) host.dismissCopyRecovery()
    function toggleSplit() {
        const hadSplitFocus = !!splitLoader.item && splitLoader.item.activeFocus
        splitOpen = !splitOpen
        if (splitOpen) {
            placesOpen = false
            if (!host.splitPath) host.refreshSplit()
        } else if (hadSplitFocus) {
            listing.forceActiveFocus(Qt.TabFocusReason)
        }
    }
    function moveTab(delta) {
        if (host.moveActiveTab(delta))
            Qt.callLater(() => root.revealTab(root.host.activeTab))
    }
    property bool restoringTab: false
    property string refreshSelectionPath: ""
    readonly property var filterChoices: [
        {category: "all", label: qsTr("전체")},
        {category: "folder", label: qsTr("폴더")},
        {category: "file", label: qsTr("일반 파일")},
        {category: "3d", label: qsTr("3D 에셋")},
        {category: "image", label: qsTr("이미지")},
        {category: "document", label: qsTr("문서")},
        {category: "media", label: qsTr("미디어")},
        {category: "archive", label: qsTr("압축")},
        {category: "preview", label: qsTr("미리보기")}
    ]
    readonly property string filterLabel: {
        for (const choice of filterChoices)
            if (choice.category === host.filterCategory) return choice.label
        return qsTr("전체")
    }
    readonly property bool filtersActive: host.searchQuery.length > 0 || host.filterCategory !== "all"
    readonly property bool automaticRefreshBlocked: previewDialog.visible || propertiesDialog.visible || nameDialog.visible
        || transferDialog.visible || recoveryDialog.visible || openWithDialog.visible || compatDialog.visible
        || trashConfirm.visible || trashDialog.visible || navigationMenu.visible
    onAutomaticRefreshBlockedChanged: host.setAutoRefreshBlocked(automaticRefreshBlocked)
    readonly property bool thumbnailsEnabled: root.visible && listing.visible && gridMode
        && !host.busy && !host.previewBusy && !root.automaticRefreshBlocked
    function scheduleThumbnails() {
        if (!thumbnailTimer) return
        if (!thumbnailsEnabled) {
            thumbnailTimer.stop()
            host.suspendThumbnails()
        } else if (!thumbnailTimer.running) {
            thumbnailTimer.start()
        }
    }
    onThumbnailsEnabledChanged: scheduleThumbnails()
    Timer {
        id: thumbnailTimer
        interval: 80
        repeat: false
        onTriggered: {
            if (!root.thumbnailsEnabled) return
            const range = FileViewport.thumbnailRange(listing.count, listing.width, listing.height,
                listing.cellWidth, listing.cellHeight, listing.contentY, listing.originY,
                listing.atYBeginning, listing.atYEnd)
            root.host.setThumbnailRange(range[0], range[1], !listing.moving)
        }
    }
    readonly property bool canChangeTabs: !host.busy && !host.previewBusy && !root.automaticRefreshBlocked
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing
    function revealTab(index) {
        const tab = tabRepeater.itemAt(index)
        if (!tab) return
        if (tab.x < tabsFlick.contentX)
            tabsFlick.contentX = tab.x
        else if (tab.x + tab.width > tabsFlick.contentX + tabsFlick.width)
            tabsFlick.contentX = Math.max(0, tab.x + tab.width - tabsFlick.width)
    }
    function cycleTab(step) {
        const count = host.tabs.length
        if (canChangeTabs && count > 1)
            host.selectTab((host.activeTab + step + count) % count)
    }
    readonly property bool widePlaces: width >= 800
    property bool placesOpen: false
    readonly property bool showingCompactPlaces: !splitVisible && !widePlaces && placesOpen
    function togglePlaces() {
        if (widePlaces) return
        closeTools()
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
    readonly property bool canPreview: !propertiesDialog.visible && !host.copySelectionMode && listing.currentItem !== null && listing.currentItem !== undefined
        && !!listing.currentItem.modelData.previewKind && !host.busy && !host.previewBusy
    readonly property string propertiesTarget: selectedPath || host.currentPath
    readonly property bool canProperties: propertiesTarget.length > 0 && canChangeTabs
        && !host.copySelectionMode && !showingCompactPlaces
        && (!selectedPath || ["file", "directory"].includes(listing.currentItem.modelData.kind))
    function showProperties() {
        if (canProperties && host.requestProperties(propertiesTarget)) propertiesDialog.open()
    }
    function showBetween(path, fromRight, moving) {
        if (!canChangeTabs || host.copySelectionMode || root.splitComposing) return
        const token = host.prepareBetween(path, fromRight, moving)
        if (!token) return
        transferDialog.between = true
        transferDialog.moving = moving
        transferDialog.token = token
        transferDialog.source = path
        transferDialog.destination = fromRight ? host.currentPath : host.splitPath
        transferDialog.open()
    }
    readonly property bool selectedFile: !!listing.currentItem
        && listing.currentItem.modelData.kind === "file"
    readonly property bool openDocument: selectedFile && listing.currentItem.modelData.canOpen === true
    readonly property bool canOpen: !host.copySelectionMode && openDocument && !host.openWithPending
        && !host.busy && !host.previewBusy && !root.automaticRefreshBlocked && !showingCompactPlaces
    readonly property bool canCompat: !host.copySelectionMode && selectedFile && listing.currentIndex >= 0
        && listing.currentIndex < host.rows.length && host.rows[listing.currentIndex].path === selectedPath
        && host.rows[listing.currentIndex].canCompat === true
        && !host.busy && !host.previewBusy && !root.automaticRefreshBlocked && !showingCompactPlaces
    readonly property bool canMutate: !host.copySelectionMode && !host.busy && !host.previewBusy
        && host.mutationToken.length > 0 && !root.automaticRefreshBlocked && !showingCompactPlaces
    readonly property string trashStoreLabel: host.trashStore === "standard"
        ? qsTr("표준 홈 휴지통") : qsTr("마시멜로 전용 휴지통")
    readonly property bool trashEligible: selectedFile && listing.currentItem?.modelData?.canTrash === true
        && host.trashPathSupported(host.trashStore, selectedPath)
    readonly property bool canTrash: canMutate && trashEligible
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing && !root.splitComposing
    readonly property bool canRename: canMutate && !!listing.currentItem
        && ["file", "directory"].includes(listing.currentItem.modelData.kind)
    function askName(rename) {
        if (!canMutate || nameDialog.visible || (rename && !canRename)) return
        nameDialog.targetPath = rename ? selectedPath : ""
        nameDialog.directory = host.currentPath
        nameDialog.token = host.mutationToken
        nameDialog.originalName = rename ? listing.currentItem.modelData.name : ""
        nameDialog.entryKind = rename ? listing.currentItem.modelData.kind : "directory"
        nameField.text = nameDialog.originalName
        closeTools()
        nameDialog.open()
    }
    readonly property bool listingActionsReady: !host.busy && !host.previewBusy
        && !root.automaticRefreshBlocked && !showingCompactPlaces
    readonly property string copyTargetPath: selectedPath || host.currentPath
    readonly property bool canCopyPath: listingActionsReady && (host.copySelectionMode ? canCopySelected : copyTargetPath.length > 0)
    readonly property bool canSelectCopy: listingActionsReady && host.copyDestinationReady
    readonly property bool canCopyFile: canSelectCopy && !host.copySelectionMode && !!listing.currentItem
        && ["file", "directory"].includes(listing.currentItem.modelData.kind)
    readonly property bool canCutFile: canCopyFile && selectedFile
    readonly property bool canCopySelected: canSelectCopy && host.copySelectionMode
        && host.copySelectionPaths.length > 0
    readonly property bool canTrashSelected: canSelectCopy && host.copySelectionMode && host.trashSelectionReady
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing && !root.splitComposing
    readonly property bool canPasteFile: listingActionsReady && !host.copySelectionMode && host.copiedName.length > 0
        && host.copyDestinationReady
    // A split transfer need not have a clipboard, and a move can coexist
    // with an unrelated copy plan. Only the live job owns progress.
    readonly property bool copyInProgress: host.copying && !host.moving
    // Recovery is not paste. Only the host can identify a safe, unattempted
    // set or a refused move, and each review needs its own approval.
    readonly property var recovery: host.copyRecovery
    readonly property bool recoveryOffered: (recovery.kind === "move" || recovery.kind === "batch")
        && (!recovery.split || splitVisible) && !host.copySelectionMode
    readonly property bool canRecoverCopy: recoveryOffered && listingActionsReady
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing && !splitComposing
    function reviewCopyRecovery() {
        if (!canRecoverCopy) return
        const offer = recovery
        const token = host.prepareCopyRecovery()
        if (!token) {
            if (!host.busy) operationMessage = qsTr("파일이나 대상 폴더가 바뀌었습니다. 다시 선택하세요.")
            return
        }
        closeTools()
        recoveryDialog.offer = offer
        recoveryDialog.token = token
        recoveryDialog.open()
    }
    function pasteSelected() {
        if (!canPasteFile) return
        closeTools()
        const moving = host.cutMode
        if (!moving && !host.singleCopyStaged) { host.pasteEntry(); return }
        const token = moving ? host.prepareMove() : host.prepareCopy()
        if (!token) return
        transferDialog.moving = moving
        transferDialog.token = token
        transferDialog.between = false
        transferDialog.source = host.copySourcePath
        transferDialog.destination = host.currentPath
        transferDialog.open()
    }
    property string toolPanel: ""
    property string operationMessage: ""
    function toggleTools(panel) { toolPanel = toolPanel === panel ? "" : panel }
    function closeTools() { toolPanel = "" }
    function confirmTrash() {
        const batch = host.copySelectionMode
        if (batch ? !canTrashSelected : !canTrash) return
        const token = batch ? host.prepareTrashBatch() : host.prepareTrashEntry(selectedPath)
        if (!token) return
        trashConfirm.batchCount = batch ? host.copySelectionPaths.length : 0
        trashConfirm.targetPath = batch ? host.currentPath : selectedPath
        trashConfirm.storeLabel = root.trashStoreLabel
        trashConfirm.token = token
        closeTools()
        trashConfirm.open()
    }
    function showTrash() {
        if (!canChangeTabs || host.copySelectionMode || root.splitComposing) return
        trashDialog.open()
        if (!host.listTrash()) trashDialog.close()
    }
    function showPreview() {
        if (canPreview && !root.automaticRefreshBlocked && host.requestPreview(selectedPath)) {
            previewDialog.targetPath = selectedPath
            previewDialog.open()
        }
    }
    function showOpenWith() {
        if (canOpen && host.requestOpenWith(selectedPath)) {
            closeTools()
            openWithDialog.open()
        }
    }
    function showCompat() {
        if (canCompat && host.requestCompat(selectedPath)) {
            closeTools()
            compatDialog.open()
        }
    }
    function activateCurrent(previewFile) {
        if (!listing.currentItem || host.busy) return
        // Re-selecting the same row after scrolling does not change currentIndex.
        if (!previewFile) listing.followSelection = true
        if (host.copySelectionMode) { host.toggleCopySelection(selectedPath); return }
        if (listing.currentItem.modelData.kind === "directory")
            host.activateEntry(listing.currentItem.modelData.path)
        else if (previewFile) showPreview()
    }
    function toggleViewMode() {
        // Anchor the visible row independently of the selected entry.
        listing.cancelFlick()
        const index = listing.indexAt(listing.contentX + Math.min(listing.cellWidth, listing.width) / 2,
                                      listing.contentY + Math.min(listing.cellHeight, listing.height) / 2)
        const previous = gridMode
        host.setGridMode(!previous)
        if (gridMode === previous || index < 0 || index >= listing.count) return
        listing.forceLayout()
        listing.followSelection = false
        listing.positionViewAtIndex(index, GridView.Beginning)
    }
    function restoreSelection(path) {
        listing.forceLayout()
        const index = host.visibleRowIndex(path)
        listing.currentIndex = index
        if (index >= 0) listing.positionViewAtIndex(index, GridView.Contain)
    }
    function applyFilters(query, hidden, category) {
        if (restoringTab || host.tabRestoreBusy || searchField.inputMethodComposing) return
        // Model resets can reuse an index for a different file.
        const path = host.busy ? "" : selectedPath
        if (!host.filterFiles(query, hidden, category)) return
        if (!host.busy) {
            restoreSelection(path)
            if (listing.currentIndex < 0) listing.positionViewAtBeginning()
        }
        copyStatus = ""
    }
    function clearSearch(category) {
        if (host.tabRestoreBusy || searchField.inputMethodComposing) return
        applyFilters("", hiddenSwitch.checked, category)
        searchField.clear()
        showSearch(Qt.OtherFocusReason)
    }
    function resetFilters() {
        if (searchField.inputMethodComposing) return
        closeTools()
        clearSearch("all")
    }
    function focusSearchResult(event) {
        if (event.key !== Qt.Key_Down && event.key !== Qt.Key_Return && event.key !== Qt.Key_Enter)
            return false
        if (!listingActionsReady || searchField.inputMethodComposing || listing.count === 0
                || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return false
        const index = listing.currentIndex >= 0 && listing.currentIndex < listing.count ? listing.currentIndex : 0
        listing.cancelFlick()
        listing.currentIndex = index
        listing.positionViewAtIndex(index, GridView.Contain)
        listing.followSelection = true
        listing.forceActiveFocus(Qt.TabFocusReason)
        event.accepted = true
        return true
    }
    function changeOrder(order) {
        // A row index can refer to a different file after reordering.
        closeTools()
        const path = selectedPath
        if (!host.sortFiles(order)) return
        restoreSelection(path)
        if (listing.currentIndex < 0) listing.positionViewAtBeginning()
    }
    function copyCurrentPaths() {
        if (!host.copySelectionMode) { copyPath(copyTargetPath); return }
        const count = host.copySelectionPaths.length
        copyStatus = host.copySelectedPaths()
            ? qsTr("선택 경로 %1개를 복사했습니다.").arg(count)
            : qsTr("선택 경로를 복사하지 못했습니다. 목록 변경 또는 경로의 제어문자를 확인하세요.")
        copyTimer.restart()
    }
    function copyPath(path) {
        copyStatus = host.copyEntryPath(path)
                   ? qsTr("경로 복사됨") : qsTr("복사 실패")
        copyTimer.restart()
    }
    Timer {
        id: copyTimer
        interval: 2000
        onTriggered: root.copyStatus = ""
    }
    FilesPreviewDialog {
        id: previewDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onAccepted: root.copyPath(targetPath)
        onClosed: if (root.visible) listing.forceActiveFocus()
    }
    MallowConfirmDialog {
        id: trashConfirm
        objectName: "filesTrashConfirm"
        property int batchCount: 0
        property string targetPath: ""
        property string storeLabel: ""
        property string token: ""
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width - 32)
        title: qsTr("휴지통으로 이동")
        confirmationText: qsTr("이동")
        message: batchCount > 0
            ? qsTr("파일 %1개\n보관 위치: %2\n원래 폴더: %3\n\n옮긴 파일은 하나씩 복원할 수 있습니다.")
                .arg(batchCount).arg(storeLabel).arg(targetPath)
            : qsTr("보관 위치: %1\n원래 경로: %2\n\n원래 위치에 복원할 수 있습니다.").arg(storeLabel).arg(targetPath)
        onRejected: root.host.cancelTrashApproval()
        onAccepted: {
            const accepted = batchCount > 0 ? root.host.confirmTrashBatch(token)
                                            : root.host.confirmTrashEntry(token, targetPath)
            if (!accepted)
                root.operationMessage = qsTr("목록이 바뀌었습니다. 파일을 다시 선택하세요.")
        }
        onClosed: {
            root.host.cancelTrashApproval()
            token = ""
            targetPath = ""
            storeLabel = ""
            batchCount = 0
            if (root.visible) listing.forceActiveFocus()
        }
    }
    FilesTrashDialog {
        id: trashDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onClosed: {
            if (!root.visible || root.automaticRefreshBlocked) return
            // Resizing can hide Places while the dialog is open.
            if (placesTrash.visible && placesTrash.enabled) placesTrash.forceActiveFocus()
            else if (listing.visible && listing.enabled) listing.forceActiveFocus(Qt.TabFocusReason)
        }
    }
    FilesOpenWithDialog {
        id: openWithDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        selectedPath: root.selectedPath
        onClosed: if (root.visible) listing.forceActiveFocus(Qt.TabFocusReason)
    }
    FilesCompatDialog {
        id: compatDialog
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onClosed: {
            root.host.cancelCompat()
            if (root.visible) listing.forceActiveFocus()
        }
    }
    MallowConfirmDialog {
        id: nameDialog
        objectName: "filesNameDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(480, parent.width - 32)
        property string targetPath: ""
        property string directory: ""
        property string token: ""
        property string originalName: ""
        property string entryKind: "directory"
        readonly property var draft: FileTypes.nameDraft(nameField.text)
        readonly property bool suffixChanged: entryKind === "file" && targetPath.length > 0
            && FileTypes.renameSuffix(originalName, entryKind).toLowerCase()
                !== FileTypes.renameSuffix(nameField.text, entryKind).toLowerCase()
        confirmationEnabled: !nameField.inputMethodComposing && !draft.error
            && (!targetPath || nameField.text !== originalName)
        title: targetPath ? qsTr("이름 변경") : qsTr("새 폴더")
        confirmationText: targetPath ? qsTr("변경") : qsTr("만들기")
        onAccepted: if (confirmationEnabled)
            root.host.mutateEntry(token, targetPath, nameField.text)
        onOpened: {
            // Do not replace an edit made while the opening animation ran.
            if (nameField.text === originalName && !nameField.inputMethodComposing
                    && (root.activeFocusItem === nameField || !root.activeFocusItem
                        || root.activeFocusItem.objectName === "cancelButton")) {
                nameField.forceActiveFocus(Qt.TabFocusReason)
                nameField.select(0, FileTypes.renameSelectionEnd(originalName, entryKind))
            }
        }
        onClosed: {
            token = ""
            targetPath = ""
            directory = ""
            originalName = ""
            entryKind = "directory"
            nameField.clear()
            if (root.visible) listing.forceActiveFocus()
        }
        contentItem: ColumnLayout {
            spacing: 8
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: nameDialog.targetPath || nameDialog.directory
                wrapMode: Text.WrapAnywhere
            }
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("같은 이름의 항목은 덮어쓰지 않습니다.")
            }
            MallowField {
                id: nameField
                objectName: "filesNameField"
                theme: root.theme
                Layout.fillWidth: true
                // Leave room to display and correct an overlong paste;
                // truncation at 255 UTF-16 units can hide an invalid input.
                maximumLength: 4096
                placeholderText: qsTr("새 이름")
                Accessible.name: qsTr("새 이름")
                onAccepted: if (nameDialog.confirmationEnabled) nameDialog.accept()
            }
            MallowLabel {
                theme: root.theme
                objectName: "filesNameFeedback"
                Layout.fillWidth: true
                text: qsTr("%1 / 255 바이트").arg(nameDialog.draft.bytes)
                    + (nameDialog.draft.error === "too-long" ? qsTr(" · 이름이 너무 깁니다.")
                    : nameDialog.draft.error && nameField.text.length ? qsTr(" · 사용할 수 없는 이름입니다.")
                    : nameDialog.targetPath && nameField.text === nameDialog.originalName ? qsTr(" · 변경할 이름을 입력하세요.") : "")
            }
            MallowLabel {
                theme: root.theme
                objectName: "filesSuffixWarning"
                Layout.fillWidth: true
                visible: nameDialog.suffixChanged
                text: qsTr("확장자가 변경됩니다. 파일 형식 자체는 변환되지 않습니다.")
            }
        }
    }
    MallowConfirmDialog {
        id: transferDialog
        objectName: moving ? "filesMoveConfirm" : "filesCopyConfirm"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(480, parent.width - 32)
        title: moving ? qsTr("파일 이동") : qsTr("파일 복사")
        confirmationText: moving ? qsTr("이동") : qsTr("복사")
        property bool moving: true
        property bool between: false
        property string token: ""
        property string source: ""
        property string destination: ""
        message: qsTr("원본: %1").arg(source) + "\n\n"
            + qsTr("대상 폴더: %1").arg(destination) + "\n\n"
            + qsTr("같은 이름의 항목은 덮어쓰지 않습니다.")
        onAccepted: {
            if (between) root.host.confirmBetween(token)
            else if (moving) root.host.confirmMove(token)
            else root.host.confirmCopy(token, source, destination)
        }
        onClosed: {
            if (between) root.host.cancelBetweenApproval(token)
            else if (moving) root.host.cancelMoveApproval()
            else root.host.cancelCopyApproval(token)
            token = ""
            source = ""
            destination = ""
            if (root.visible) listing.forceActiveFocus()
        }
    }
    MallowConfirmDialog {
        id: recoveryDialog
        objectName: "filesCopyRecoveryConfirm"
        parent: Overlay.overlay
        theme: root.theme
        width: parent ? Math.max(0, Math.min(theme.target * 10, parent.width - 2 * theme.spacing[1])) : 0
        property var offer: ({})
        property string token: ""
        readonly property bool batch: offer.kind === "batch"
        title: batch ? qsTr("남은 %1개 복사").arg(offer.count) : qsTr("이동 대신 복사")
        confirmationText: qsTr("복사")
        readonly property bool current: root.recoveryOffered && !root.host.busy && !root.host.previewBusy
        confirmationEnabled: !!token && current
        // Linux path components can contain control/bidi characters and '%2'.
        // Show a reversible literal representation without altering the request.
        function displayPath(value) {
            return value.replace(/[\\\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]/g,
                ch => ch === "\\" ? "\\\\" : "\\u" + ("0000" + ch.charCodeAt(0).toString(16)).slice(-4))
        }
        message: {
            if (!offer.kind) return ""
            const action = batch
                ? qsTr("아직 시도하지 않은 %1개만 복사합니다. 완료한 항목과 중단된 항목은 건너뜁니다.").arg(offer.count)
                : qsTr("원본은 그대로 두고 대상 폴더에 복사본을 만듭니다.")
            const heading = action + " " + qsTr("같은 이름의 항목은 덮어쓰지 않습니다.") + "\n\n"
                + qsTr("대상 폴더: %1").arg(displayPath(offer.destination)) + "\n\n"
            if (!batch) return heading + qsTr("원본: %1").arg(displayPath(offer.source))
            const folder = offer.source.slice(0, offer.source.lastIndexOf("/")) || "/"
            return heading + qsTr("원본 폴더: %1").arg(displayPath(folder)) + "\n"
                + offer.names.map(name => "• " + displayPath(name)).join("\n")
        }
        function revoke() {
            if (token) root.host.cancelCopyRecovery(token)
            token = ""
        }
        // Latch a lost offer immediately, but don't close inside the binding
        // that observed it: hiding the popup releases the refresh block.
        onCurrentChanged: if (!current && token && presentationRequested) {
            revoke()
            Qt.callLater(() => { if (presentationRequested && !token) reject() })
        }
        onRejected: revoke()
        onAccepted: {
            if (!confirmationEnabled) return
            const approval = token
            token = ""
            if (!root.host.confirmCopyRecovery(approval) && !root.host.busy)
                root.operationMessage = qsTr("파일이나 대상 폴더가 바뀌었습니다. 다시 선택하세요.")
        }
        onClosed: {
            revoke()
            offer = ({})
            if (root.visible) {
                if (recoverButton.visible && root.recoveryOffered) recoverButton.forceActiveFocus(Qt.TabFocusReason)
                else listing.forceActiveFocus()
            }
        }
    }
    FilesPropertiesDialog {
        id: propertiesDialog
        host: root.host
        theme: root.theme
        onDismissed: if (root.visible) listing.forceActiveFocus()
    }
    Shortcut {
        sequence: "Alt+Return"
        enabled: root.canProperties && listing.activeFocus
        onActivated: root.showProperties()
    }
    Component.onCompleted: {
        host.goHome()
        root.scheduleThumbnails()
    }
    onClosing: host.closeBrowser()
    Connections {
        target: root.host
        function onMutationChanged() { if (root.host.mutationMessage) root.operationMessage = root.host.mutationMessage }
        function onCopyChanged() {
            if (root.host.copyMessage) root.operationMessage = root.host.copyMessage
            // A split transfer can finish after a resize hid the other pane.
            if (!root.splitVisible && root.host.copyRecovery.split) root.host.dismissCopyRecovery()
        }
        function onTrashChanged() {
            if (!trashDialog.visible && root.host.trashMessage)
                root.operationMessage = root.host.trashMessage
        }
        function onPathChanged() {
            root.closeTools()
            pathField.text = root.host.currentPath
            listing.currentIndex = -1
            listing.positionViewAtBeginning()
            root.returnToFiles()
            root.copyStatus = ""
        }
        function onSnapshotChanged() {
            if (propertiesDialog.visible) propertiesDialog.close()
            listing.currentIndex = -1
            root.scheduleThumbnails()
        }
        function onAutoRefreshApplying() {
            const path = root.selectedPath
            root.refreshSelectionPath = root.host.retainsRefreshSelection(path) ? path : ""
        }
        function onAutoRefreshApplied() {
            root.restoreSelection(root.refreshSelectionPath)
            root.refreshSelectionPath = ""
        }
        function onManualRefreshApplied(path) { root.restoreSelection(path) }
        function onActiveTabChanged() {
            root.closeTools()
            root.operationMessage = ""
            root.restoringTab = true
            searchField.text = root.host.searchQuery
            hiddenSwitch.checked = root.host.showHidden
            root.restoringTab = false
            root.returnToFiles()
            listing.forceActiveFocus()
            Qt.callLater(() => root.revealTab(root.host.activeTab))
        }
    }
    Shortcut {
        sequence: "Ctrl+L"
        enabled: !root.automaticRefreshBlocked && !root.host.busy
            && !pathField.inputMethodComposing && !searchField.inputMethodComposing
        onActivated: root.editLocation(false)
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: !root.automaticRefreshBlocked
            && !root.host.tabRestoreBusy && !pathField.inputMethodComposing && !searchField.inputMethodComposing
        onActivated: root.editLocation(true)
    }
    Shortcut { sequence: "Alt+Left"; enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canBack; onActivated: root.host.goBack() }
    Shortcut { sequence: "Alt+Right"; enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canForward; onActivated: root.host.goForward() }
    Shortcut { sequence: "Alt+Up"; enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canUp; onActivated: root.host.goUp() }
    Shortcut { sequence: "Ctrl+O"; enabled: root.canOpen; onActivated: root.host.openEntry(root.selectedPath) }
    Shortcut {
        sequence: "Ctrl+Alt+O"
        autoRepeat: false
        enabled: root.canOpen && !pathField.inputMethodComposing && !searchField.inputMethodComposing
            && !root.splitComposing
        onActivated: root.showOpenWith()
    }
    Shortcut { sequence: "Ctrl+Shift+O"; enabled: root.canCompat; onActivated: root.showCompat() }
    Shortcut {
        sequence: "Ctrl+Shift+C"
        enabled: listing.activeFocus && root.canCopyPath
            && !pathField.inputMethodComposing && !searchField.inputMethodComposing
        autoRepeat: false
        onActivated: root.copyCurrentPaths()
    }
    Shortcut { sequence: "Delete"; autoRepeat: false; enabled: listing.activeFocus && (root.canTrash || root.canTrashSelected); onActivated: root.confirmTrash() }
    Shortcut { sequence: "Ctrl+Shift+N"; enabled: root.canMutate && !nameDialog.visible; onActivated: root.askName(false) }
    Shortcut { sequence: "F2"; enabled: root.canRename && !nameDialog.visible; onActivated: root.askName(true) }
    Shortcut { sequence: "Ctrl+C"; enabled: listing.activeFocus && (root.canCopyFile || root.canCopySelected); onActivated: {
        if (root.host.copySelectionMode) root.host.copySelected()
        else root.host.copyEntry(root.selectedPath)
    } }
    Shortcut { sequence: "Ctrl+A"; enabled: listing.activeFocus && root.canSelectCopy; onActivated: {
        root.closeTools(); root.host.selectAllCopyFiles()
    } }
    Shortcut { sequence: "Escape"; enabled: listing.activeFocus && root.host.copySelectionMode && root.canSelectCopy; onActivated: root.host.setCopySelectionMode(false) }
    Shortcut { sequence: "Ctrl+X"; enabled: listing.activeFocus && root.canCutFile; onActivated: root.host.cutEntry(root.selectedPath) }
    Shortcut { sequence: "Ctrl+V"; enabled: listing.activeFocus && root.canPasteFile; onActivated: root.pasteSelected() }
    Shortcut {
        sequence: "Ctrl+Alt+V"
        enabled: (listing.activeFocus || recoverButton.activeFocus) && root.canRecoverCopy
        autoRepeat: false
        onActivated: root.reviewCopyRecovery()
    }
    Shortcut { sequence: "F5"; enabled: !root.automaticRefreshBlocked && !root.host.busy; onActivated: root.host.refreshFiles(root.selectedPath) }
    Shortcut { sequence: "Ctrl+T"; autoRepeat: false; enabled: root.canChangeTabs && root.host.tabs.length < root.host.tabLimit && root.host.currentPath.length > 0; onActivated: root.host.newTab() }
    Shortcut { sequence: "Ctrl+W"; autoRepeat: false; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.host.closeTab() }
    Shortcut { sequence: "Ctrl+Shift+T"; autoRepeat: false; enabled: root.canChangeTabs && root.host.canReopenTab
        && !root.host.copySelectionMode && !pathField.inputMethodComposing && !searchField.inputMethodComposing
        && !root.splitComposing; onActivated: root.host.reopenTab() }
    Shortcut { sequence: "Ctrl+Alt+Left"; enabled: root.canChangeTabs && root.host.activeTab > 0
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing && !root.splitComposing
        && !tabActions.visible; onActivated: root.moveTab(-1) }
    Shortcut { sequence: "Ctrl+Alt+Right"; enabled: root.canChangeTabs && root.host.activeTab + 1 < root.host.tabs.length
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing && !root.splitComposing
        && !tabActions.visible; onActivated: root.moveTab(1) }
    Shortcut { sequence: "Ctrl+Tab"; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.cycleTab(1) }
    Shortcut { sequence: "Ctrl+Shift+Tab"; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.cycleTab(-1) }

    MallowButton {
        id: navigation
        objectName: "filesNavigation"
        theme: root.theme
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.margins: root.theme.spacing[0]
        horizontalPadding: root.theme.spacing[0]
        visible: root.compactHeader
        enabled: !pathField.inputMethodComposing && !searchField.inputMethodComposing && !root.splitComposing
        text: qsTr("탐색")
        Accessible.name: qsTr("탐색 도구 선택")
        onClicked: navigationMenu.open()
        onVisibleChanged: if (!visible && navigationMenu.visible) navigationMenu.close()
        Popup {
            id: navigationMenu
            y: navigation.height + root.theme.spacing[0]
            padding: root.theme.spacing[1]
            margins: root.theme.spacing[0]
            modal: true
            focus: true
            background: MallowCard { theme: root.theme }
            function choose(row) {
                close()
                root.closeTools()
                if (row === pathRow || row === searchRow) root.editLocation(row === searchRow)
                else root.navigationRow = row
            }
            onOpened: homeOption.forceActiveFocus(Qt.TabFocusReason)
            contentItem: ColumnLayout {
                spacing: root.theme.spacing[0]
                MallowButton {
                    id: homeOption
                    objectName: "filesNavigationHome"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.widePlaces ? qsTr("홈 · 새로고침") : qsTr("장소 · 홈 · 새로고침")
                    onClicked: navigationMenu.choose(homeRow)
                }
                MallowButton {
                    objectName: "filesNavigationTabs"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("탭 관리")
                    onClicked: navigationMenu.choose(tabsRow)
                }
                MallowButton {
                    objectName: "filesNavigationPath"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("이동 · 경로")
                    enabled: !root.host.busy
                    onClicked: navigationMenu.choose(pathRow)
                }
                MallowButton {
                    objectName: "filesNavigationSearch"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("검색 · 보기")
                    enabled: !root.host.tabRestoreBusy
                    onClicked: navigationMenu.choose(searchRow)
                }
                MallowButton {
                    objectName: "filesNavigationFilter"
                    theme: root.theme
                    Layout.fillWidth: true
                    text: qsTr("숨김 · 유형 필터")
                    onClicked: navigationMenu.choose(filterRow)
                }
            }
        }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.compactHeader ? root.theme.spacing[0] : root.theme.spacing[2]
        spacing: root.compactHeader ? root.theme.spacing[0] : root.theme.spacing[1]
        RowLayout {
            id: homeRow
            visible: !root.compactHeader || root.navigationRow === homeRow
            Layout.leftMargin: root.navigationInset
            Layout.fillWidth: true
            MallowLabel {
                visible: !root.compactHeader
                theme: root.theme
                heading: true
                text: qsTr("파일")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "filesPlaces"
                plain: true
                theme: root.theme
                visible: !root.widePlaces && !root.splitVisible
                text: root.placesOpen ? qsTr("파일") : qsTr("장소")
                Accessible.name: root.placesOpen ? qsTr("파일 목록으로 돌아가기") : qsTr("빠른 이동 장소 보기")
                onClicked: root.togglePlaces()
            }
            MallowButton {
                objectName: "filesHome"
                plain: true
                theme: root.theme
                text: qsTr("홈")
                enabled: !root.host.busy
                onClicked: { root.returnToFiles(); root.host.goHome() }
            }
            MallowButton {
                objectName: "filesSplit"
                plain: true
                theme: root.theme
                visible: root.width >= 720 && root.height >= 720
                enabled: root.canChangeTabs && !root.host.copySelectionMode && !root.splitComposing
                text: root.splitOpen ? qsTr("분할 닫기") : qsTr("분할 보기")
                checkable: true
                checked: root.splitOpen
                onClicked: root.toggleSplit()
            }
            MallowButton {
                objectName: "filesRefresh"
                plain: true
                theme: root.theme
                text: qsTr("새로고침")
                enabled: !root.host.busy
                onClicked: root.host.refreshFiles(root.selectedPath)
            }
        }
        RowLayout {
            id: tabsRow
            visible: !root.compactHeader || root.navigationRow === tabsRow
            Layout.leftMargin: root.navigationInset
            Layout.fillWidth: true
            spacing: 4
            Flickable {
                id: tabsFlick
                objectName: "filesTabs"
                Layout.fillWidth: true
                Layout.minimumWidth: root.theme.target
                Layout.preferredHeight: tabRow.implicitHeight
                clip: true
                contentWidth: tabRow.implicitWidth
                contentHeight: tabRow.implicitHeight
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds
                onWidthChanged: Qt.callLater(() => root.revealTab(root.host.activeTab))
                Accessible.name: qsTr("탐색 탭")
                Row {
                    id: tabRow
                    spacing: 4
                    Repeater {
                        id: tabRepeater
                        model: root.host.tabs
                        delegate: MallowButton {
                            id: tabButton
                            required property var modelData
                            required property int index
                            objectName: "filesTab" + index
                            theme: root.theme
                            width: Math.max(theme.target, Math.min(164, tabsFlick.width))
                            height: Math.max(theme.target, implicitHeight)
                            text: modelData.name
                            primary: index === root.host.activeTab
                            enabled: root.canChangeTabs
                            Accessible.role: Accessible.PageTab
                            Accessible.name: primary ? qsTr("%1번째 탭: %2, 선택됨").arg(index + 1).arg(modelData.name)
                                : qsTr("%1번째 탭: %2").arg(index + 1).arg(modelData.name)
                            Accessible.description: modelData.path
                            onClicked: root.host.selectTab(index)
                            onActiveFocusChanged: if (activeFocus) root.revealTab(index)
                        }
                    }
                }
            }
            MallowButton {
                objectName: "filesNewTab"
                plain: true
                theme: root.theme
                text: "+"
                Accessible.name: qsTr("새 탐색 탭 (Ctrl+T)")
                enabled: root.canChangeTabs && root.host.tabs.length < root.host.tabLimit && root.host.currentPath.length > 0
                onClicked: root.host.newTab()
            }
            MallowButton {
                objectName: "filesTabActions"
                plain: true
                theme: root.theme
                text: "…"
                Accessible.name: qsTr("탭 관리")
                enabled: root.canChangeTabs && !pathField.inputMethodComposing
                    && !searchField.inputMethodComposing && !root.splitComposing
                onClicked: tabActions.open()
                Menu {
                    id: tabActions
                    MenuItem {
                        text: qsTr("닫은 탭 다시 열기")
                        enabled: root.host.canReopenTab && !root.host.copySelectionMode
                        onTriggered: root.host.reopenTab()
                    }
                    MenuItem {
                        objectName: "filesDiscardFailedTab"
                        visible: root.host.tabRestoreFailed
                        height: visible ? Math.max(root.theme.target, implicitHeight) : 0
                        enabled: root.canChangeTabs && !root.host.copySelectionMode
                        text: qsTr("복원에 실패한 탭 건너뛰기")
                        onTriggered: root.host.discardFailedTab()
                    }
                    MenuItem {
                        text: qsTr("탭 왼쪽으로")
                        enabled: root.host.activeTab > 0
                        onTriggered: root.moveTab(-1)
                    }
                    MenuItem {
                        text: qsTr("탭 오른쪽으로")
                        enabled: root.host.activeTab + 1 < root.host.tabs.length
                        onTriggered: root.moveTab(1)
                    }
                }
            }
            MallowButton {
                objectName: "filesCloseTab"
                plain: true
                theme: root.theme
                text: "×"
                Accessible.name: qsTr("현재 탐색 탭 닫기 (Ctrl+W)")
                enabled: root.canChangeTabs && root.host.tabs.length > 1
                onClicked: root.host.closeTab()
            }
        }
        RowLayout {
            id: pathRow
            visible: !root.compactHeader || root.navigationRow === pathRow
            Layout.leftMargin: root.navigationInset
            Layout.fillWidth: true
            spacing: 4
            MallowButton {
                objectName: "filesBack"
                plain: true
                theme: root.theme
                text: "←"
                Accessible.name: qsTr("이전 폴더")
                enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canBack
                onClicked: root.host.goBack()
            }
            MallowButton {
                objectName: "filesForward"
                plain: true
                theme: root.theme
                text: "→"
                Accessible.name: qsTr("다음 폴더")
                enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canForward
                onClicked: root.host.goForward()
            }
            MallowButton {
                objectName: "filesUp"
                plain: true
                theme: root.theme
                text: "↑"
                Accessible.name: qsTr("상위 폴더")
                enabled: !root.automaticRefreshBlocked && !root.host.busy && root.host.canUp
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
                Keys.onEscapePressed: event => {
                    if (inputMethodComposing || text === root.host.currentPath
                            || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false
                        return
                    }
                    text = root.host.currentPath
                    event.accepted = true
                }
            }
            MallowButton {
                objectName: "filesGo"
                plain: true
                theme: root.theme
                horizontalPadding: root.compactHeader ? theme.spacing[0] : padding
                text: qsTr("이동")
                enabled: !root.host.busy && !pathField.inputMethodComposing && pathField.text.length > 0
                onClicked: root.host.openDirectory(pathField.text)
            }
        }
        RowLayout {
            id: searchRow
            visible: !root.compactHeader || root.navigationRow === searchRow
            Layout.leftMargin: root.navigationInset
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowField {
                id: searchField
                objectName: "filesSearch"
                theme: root.theme
                Layout.minimumWidth: root.theme.target * 2
                Layout.preferredWidth: root.theme.target * 3
                placeholderText: qsTr("검색")
                Accessible.name: qsTr("이 폴더의 이름 검색")
                Accessible.description: qsTr("공백으로 구분한 단어와 한글 초성(예: ㄱㅅ)을 모두 찾습니다. 전체 검색어를 큰따옴표로 묶으면 초성 변환 없이 연속된 문구를 찾습니다.")
                Layout.fillWidth: true
                maximumLength: 256
                enabled: !root.host.tabRestoreBusy
                onTextEdited: root.applyFilters(text, hiddenSwitch.checked, root.host.filterCategory)
                onInputMethodComposingChanged: if (!inputMethodComposing)
                    root.applyFilters(text, hiddenSwitch.checked, root.host.filterCategory)
                Keys.onPressed: event => {
                    if (root.focusSearchResult(event)) return
                    if (event.key === Qt.Key_Escape && !inputMethodComposing && text.length > 0
                            && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier) {
                        root.clearSearch(root.host.filterCategory)
                        event.accepted = true
                    } else event.accepted = false
                }
            }
            MallowButton {
                id: clearSearchButton
                objectName: "filesClearSearch"
                plain: true
                theme: root.theme
                text: "×"
                Accessible.name: qsTr("검색어 지우기")
                Accessible.description: qsTr("검색창의 Esc 키로도 지울 수 있습니다.")
                enabled: !root.host.tabRestoreBusy && searchField.text.length > 0 && !searchField.inputMethodComposing
                onClicked: root.clearSearch(root.host.filterCategory)
            }
            MallowButton {
                id: viewModeButton
                objectName: "filesViewMode"
                plain: true
                theme: root.theme
                text: root.gridMode ? qsTr("목록") : qsTr("격자")
                Accessible.name: root.gridMode ? qsTr("목록 보기로 전환") : qsTr("격자 보기로 전환")
                enabled: !root.host.tabRestoreBusy
                onClicked: root.toggleViewMode()
            }
        }
        RowLayout {
            id: filterRow
            visible: root.compactHeader ? root.navigationRow === filterRow
                : root.toolPanel === "filter" && !root.showingCompactPlaces
            Layout.leftMargin: root.navigationInset
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowSwitch {
                id: hiddenSwitch
                objectName: "filesHidden"
                theme: root.theme
                readonly property string fullLabel: qsTr("숨김 파일 표시")
                // Measure the unwrapped label, not the resulting row height:
                // wrapping must not itself switch the header mode.
                readonly property real fullWidth: Math.ceil(filterMetrics.advanceWidth(fullLabel))
                    + indicator.width + spacing + leftPadding + rightPadding
                text: !root.compactHeader && filterRow.width >= fullWidth ? fullLabel : qsTr("숨김")
                Accessible.name: fullLabel
                Layout.fillWidth: true
                enabled: !root.host.tabRestoreBusy && !searchField.inputMethodComposing
                onToggled: root.applyFilters(searchField.text, checked, root.host.filterCategory)
            }
            MallowButton {
                id: filterButton
                objectName: "filesFilterTools"
                plain: true
                theme: root.theme
                // One button, never two: it leaves the search row only when the
                // folded header gives the filters a row of their own.
                parent: root.compactHeader ? filterRow : searchRow
                readonly property string summary: root.host.filterCategory !== "all" ? root.filterLabel
                    : root.host.showHidden ? qsTr("숨김 포함") : qsTr("필터")
                // Measure against the window, not our assigned width: the label
                // must not oscillate when the row reflows around the editor.
                readonly property real summaryRowWidth: searchField.Layout.minimumWidth
                    + clearSearchButton.implicitWidth + viewModeButton.implicitWidth + searchRow.spacing * 3
                    + Math.max(theme.target, Math.ceil(filterMetrics.advanceWidth(summary)) + leftPadding + rightPadding)
                text: root.compactHeader ? (root.host.filterCategory !== "all" ? root.filterLabel : qsTr("유형: %1").arg(root.filterLabel))
                    : root.width - root.theme.spacing[2] * 2 >= summaryRowWidth ? summary : qsTr("필터")
                primary: root.toolPanel === "filter" || root.host.filterCategory !== "all" || root.host.showHidden
                enabled: !root.host.tabRestoreBusy && !searchField.inputMethodComposing && !root.showingCompactPlaces
                Accessible.name: qsTr("유형과 숨김 파일 필터, 현재 %1").arg(root.filterLabel)
                Accessible.description: root.host.showHidden ? qsTr("숨김 파일 표시 중") : qsTr("숨김 파일 제외")
                onClicked: {
                    root.navigationRow = filterRow
                    root.toggleTools("filter")
                }
            }
        }
        RowLayout {
            id: filterToolsRow
            objectName: "filesFilterToolsRow"
            visible: root.toolPanel === "filter" && !root.showingCompactPlaces
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            ScrollView {
                id: filterScroll
                objectName: "filesFilterScroll"
                Layout.fillWidth: true
                // Whole rows only. The reset action shares this band so a
                // query never costs another row of the results viewport.
                readonly property real panelHeight: {
                    const row = filterButton.implicitHeight
                    const gap = filterGrid.rowSpacing
                    const budget = Math.min(root.filterBudget, root.height * 0.24)
                    const rows = Math.max(1, Math.floor((budget + gap) / (row + gap)))
                    return Math.max(row, Math.min(filterGrid.implicitHeight, rows * (row + gap) - gap))
                }
                Layout.minimumHeight: panelHeight
                Layout.preferredHeight: panelHeight
                Layout.maximumHeight: panelHeight
                contentWidth: availableWidth
                contentHeight: filterGrid.implicitHeight
                clip: true
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                // A single visible row still advertises the remaining choices.
                rightPadding: ScrollBar.vertical.implicitWidth
                ScrollBar.vertical.policy: contentHeight > availableHeight ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                // Reflow changes both the column count and the viewport.
                // Reveal the focused control after layout without stealing focus.
                function revealChoice() {
                    const item = root.activeFocusItem
                    const view = contentItem
                    if (!visible || !view || !item || item.parent !== filterGrid) return
                    if (item.y < view.contentY) view.contentY = item.y
                    else if (item.y + item.height > view.contentY + view.height)
                        view.contentY = Math.max(0, item.y + item.height - view.height)
                }
                onHeightChanged: Qt.callLater(revealChoice)
                onContentHeightChanged: Qt.callLater(revealChoice)
                GridLayout {
                    id: filterGrid
                    objectName: "filesFilterGrid"
                    width: filterScroll.availableWidth
                    height: implicitHeight
                    columnSpacing: root.theme.spacing[0]
                    rowSpacing: root.theme.spacing[0]
                    FontMetrics {
                        id: filterMetrics
                        font: filterButton.font
                    }
                    readonly property real choicePadding: root.compactHeader ? root.theme.spacing[0] : filterButton.horizontalPadding
                    readonly property real choiceWidth: {
                        let widest = 0
                        for (const choice of root.filterChoices)
                            widest = Math.max(widest, filterMetrics.advanceWidth(choice.label))
                        return Math.max(root.theme.target, Math.ceil(widest) + 2 * choicePadding)
                    }
                    readonly property int maxColumns: Math.ceil(Math.sqrt(root.filterChoices.length))
                    readonly property real fullWidth: maxColumns * choiceWidth + (maxColumns - 1) * columnSpacing
                    columns: Math.max(1, Math.min(maxColumns, Math.floor((width + columnSpacing) / (choiceWidth + columnSpacing))))
                    Repeater {
                        model: root.filterChoices
                        MallowButton {
                            id: choiceButton
                            required property var modelData
                            objectName: "filesFilter_" + modelData.category
                            theme: root.theme
                            horizontalPadding: filterGrid.choicePadding
                            Layout.fillWidth: true
                            enabled: !root.host.tabRestoreBusy && !searchField.inputMethodComposing
                            primary: root.host.filterCategory === modelData.category
                            text: modelData.label
                            Accessible.name: qsTr("%1 항목 필터").arg(modelData.label)
                            Accessible.description: modelData.category === "preview"
                                ? qsTr("지원 확장자 기준 미리보기 후보. 실제 파일 내용은 열 때 검증합니다.") : ""
                            Accessible.role: Accessible.RadioButton
                            Accessible.checkable: true
                            Accessible.checked: primary
                            Accessible.onToggleAction: if (enabled) choose()
                            onClicked: choose()
                            function choose() {
                                root.applyFilters(searchField.text, hiddenSwitch.checked, modelData.category)
                                root.closeTools()
                                root.navigationRow = filterRow
                                filterButton.forceActiveFocus()
                            }
                            onActiveFocusChanged: if (activeFocus) filterScroll.revealChoice()
                        }
                    }
                }
            }
            MallowButton {
                objectName: "filesResetFilters"
                theme: root.theme
                horizontalPadding: filterGrid.choicePadding
                Layout.alignment: Qt.AlignTop
                Layout.minimumWidth: implicitWidth
                visible: root.filtersActive
                enabled: !root.host.tabRestoreBusy && !searchField.inputMethodComposing
                readonly property string fullLabel: qsTr("검색·유형 초기화")
                readonly property real fullWidth: Math.ceil(filterMetrics.advanceWidth(fullLabel))
                    + leftPadding + rightPadding
                text: filterToolsRow.width >= filterGrid.fullWidth + filterScroll.rightPadding
                    + filterToolsRow.spacing + fullWidth ? fullLabel : qsTr("초기화")
                Accessible.name: fullLabel
                onClicked: root.resetFilters()
            }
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
            id: filePanes
            spacing: 8
            MallowCard {
                id: placesCard
                objectName: "filesPlacesPanel"
                theme: root.theme
                visible: !root.splitVisible && (root.widePlaces || root.placesOpen)
                enabled: visible
                Accessible.ignored: !visible
                Layout.fillWidth: !root.widePlaces
                Layout.preferredWidth: root.widePlaces ? 228 : 0
                Layout.fillHeight: true
                ScrollView {
                    id: placesScroll
                    objectName: "filesPlacesScroll"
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
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 4
                            MallowButton {
                                objectName: "placesRoot"
                                plain: true
                                theme: root.theme
                                Layout.fillWidth: true
                                text: qsTr("파일 시스템 /")
                                primary: root.host.currentPath === "/"
                                enabled: !root.host.busy
                                onClicked: { root.returnToFiles(); root.host.openDirectory("/") }
                            }
                            MallowButton {
                                id: placesTrash
                                objectName: "filesShowTrash"
                                plain: true
                                theme: root.theme
                                Layout.fillWidth: true
                                text: qsTr("휴지통")
                                enabled: root.canChangeTabs && !root.host.copySelectionMode && !root.splitComposing
                                onClicked: root.showTrash()
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("즐겨찾기")
                            heading: true
                            Layout.fillWidth: true
                        }
                        MallowButton {
                            objectName: "filesToggleFavorite"
                            plain: true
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
                            plain: true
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
                Layout.preferredWidth: root.splitVisible ? Math.floor(root.width / 2) : -1
                Layout.fillHeight: true
                ColumnLayout {
                    id: fileStack
                    // A long receipt and a list share space even after expanding the tools.
                    readonly property bool constrained: root.compactHeader
                        || (receipt.visible && receipt.contentHeight > root.theme.target)
                    anchors.fill: parent
                    anchors.margins: root.compactHeader ? root.theme.spacing[0] : root.theme.spacing[1]
                    spacing: root.theme.spacing[0]
                    RowLayout {
                        id: resultRow
                        Layout.fillWidth: true
                        spacing: root.theme.spacing[0]
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            visible: root.host.currentPath.length > 0
                            text: root.host.currentPath
                            color: root.theme.muted
                            font.pixelSize: root.theme.caption
                            wrapMode: Text.NoWrap
                            elide: Text.ElideMiddle
                            Accessible.name: qsTr("현재 폴더: %1").arg(text)
                        }
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: root.host.limited || root.host.skipped > 0
                        text: (root.host.limited ? qsTr("최대 5,000개 항목만 조회했습니다. ") : "")
                            + (root.host.skipped ? qsTr("%1개 항목을 표시하지 못했습니다.").arg(root.host.skipped) : "")
                    }
                    RowLayout {
                        id: toolsRow
                        Layout.fillWidth: true
                        spacing: 4
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            objectName: "filesResultCount"
                            visible: !root.host.copySelectionMode || root.copyStatus.length > 0
                            font.pixelSize: root.theme.caption
                            wrapMode: Text.NoWrap
                            elide: Text.ElideRight
                            text: root.copyStatus || (root.filtersActive
                                ? qsTr("%1 / %2").arg(listing.count).arg(root.host.scannedCount)
                                : qsTr("%1개").arg(listing.count))
                            Accessible.name: root.copyStatus || (root.filtersActive
                                ? qsTr("조회한 %2개 항목 중 %1개 표시").arg(listing.count).arg(root.host.scannedCount)
                                : qsTr("%1개 항목").arg(listing.count))
                            color: root.theme.muted
                        }
                        MallowButton {
                            objectName: "filesSortTools"
                            plain: true
                            visible: !root.host.copySelectionMode
                            theme: root.theme
                            horizontalPadding: root.theme.spacing[1]
                            text: qsTr("정렬")
                            primary: root.toolPanel === "sort"
                            enabled: !root.host.busy
                            onClicked: root.toggleTools("sort")
                        }
                        MallowButton {
                            objectName: "filesActionTools"
                            Layout.minimumWidth: root.host.trashBatchRunning || root.host.copying ? implicitWidth : theme.target
                            visible: !root.host.copySelectionMode
                            theme: root.theme
                            horizontalPadding: root.theme.spacing[1]
                            text: root.host.trashBatchRunning ? qsTr("휴지통 이동 중단")
                                : root.host.copying ? (root.host.moving ? qsTr("이동 취소") : qsTr("복사 취소"))
                                : qsTr("작업")
                            Accessible.name: root.host.trashBatchRunning || root.host.copying ? text : qsTr("파일 작업")
                            primary: root.toolPanel === "actions"
                            enabled: root.host.trashBatchRunning ? !root.host.trashBatchCancelPending
                                : root.host.copying ? !root.host.copyCancelPending : !root.host.busy
                            onClicked: {
                                if (root.host.trashBatchRunning) root.host.cancelTrashBatch()
                                else if (root.host.copying) root.host.cancelCopy()
                                else root.toggleTools("actions")
                            }
                        }
                        MallowButton {
                            objectName: "filesSelectCopy"
                            plain: true
                            visible: !root.host.copySelectionMode
                            theme: root.theme
                            horizontalPadding: root.theme.spacing[1]
                            text: qsTr("선택")
                            Accessible.name: qsTr("작업할 파일 또는 폴더 선택")
                            enabled: root.canSelectCopy
                            onClicked: {
                                root.closeTools()
                                root.host.setCopySelectionMode(true)
                                listing.forceActiveFocus()
                            }
                        }
                        MallowButton {
                            objectName: "filesSelectionAll"
                            visible: root.host.copySelectionMode
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("전체 파일")
                            Accessible.description: qsTr("표시된 일반 파일 최대 100개 선택 · Ctrl+A")
                            enabled: root.canSelectCopy
                            onClicked: { root.host.selectAllCopyFiles(); listing.forceActiveFocus() }
                        }
                        MallowButton {
                            objectName: "filesSelectionCopy"
                            visible: root.host.copySelectionMode
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("복사 (%1)").arg(root.host.copySelectionPaths.length)
                            Accessible.description: qsTr("선택 항목 복사 · Ctrl+C")
                            enabled: root.canCopySelected
                            primary: true
                            onClicked: { root.host.copySelected(); listing.forceActiveFocus() }
                        }
                        MallowButton {
                            objectName: "filesSelectionExit"
                            visible: root.host.copySelectionMode
                            theme: root.theme
                            text: qsTr("종료")
                            Accessible.name: qsTr("선택 모드 종료")
                            enabled: root.canSelectCopy
                            onClicked: { root.host.setCopySelectionMode(false); listing.forceActiveFocus() }
                        }
                    }
                    RowLayout {
                        visible: root.host.copySelectionMode
                        Layout.fillWidth: true
                        spacing: 4
                        MallowButton {
                            objectName: "filesSelectionAllTrash"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("휴지통 대상 선택")
                            Accessible.description: qsTr("현재 휴지통에 옮길 수 있는 표시 파일 최대 100개 선택")
                            enabled: root.canSelectCopy
                            onClicked: { root.host.selectAllTrashFiles(); listing.forceActiveFocus() }
                        }
                        MallowButton {
                            objectName: "filesSelectionTrash"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("휴지통 이동 (%1)").arg(root.host.copySelectionPaths.length)
                            Accessible.description: root.host.copySelectionPaths.length > 0 && !root.host.trashSelectionReady
                                ? qsTr("선택에 휴지통으로 옮길 수 없는 항목이 있습니다.")
                                : qsTr("선택 파일 휴지통으로 이동 · Delete")
                            enabled: root.canTrashSelected
                            onClicked: root.confirmTrash()
                        }
                    }
                    GridLayout {
                        objectName: "filesSortGrid"
                        visible: root.toolPanel === "sort"
                        Layout.fillWidth: true
                        columns: width >= Math.max(300, root.theme.body * 20) ? 3 : 2
                        columnSpacing: 4
                        rowSpacing: 4
                        Repeater {
                            model: [
                                {order: "name", key: "filesSortName", label: qsTr("이름순"), spoken: qsTr("이름 오름차순 정렬")},
                                {order: "size", key: "filesSortSize", label: qsTr("큰 파일순"), spoken: qsTr("파일 크기 내림차순 정렬")},
                                {order: "modified", key: "filesSortModified", label: qsTr("최근 수정순"), spoken: qsTr("최근 수정한 파일 먼저 정렬")},
                                {order: "name-desc", key: "filesSortNameDesc", label: qsTr("이름 역순"), spoken: qsTr("이름 내림차순 정렬")},
                                {order: "size-asc", key: "filesSortSizeAsc", label: qsTr("작은 파일순"), spoken: qsTr("파일 크기 오름차순 정렬")},
                                {order: "modified-asc", key: "filesSortModifiedAsc", label: qsTr("오래된 수정순"), spoken: qsTr("오래전에 수정한 파일 먼저 정렬")}
                            ]
                            MallowButton {
                                required property var modelData
                                objectName: modelData.key
                                theme: root.theme
                                Layout.fillWidth: true
                                enabled: !root.host.busy && !root.automaticRefreshBlocked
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
                    // Keep paste and its staged target together. Let less frequent
                    // actions scroll rather than overlapping the footer at large type.
                    Flickable {
                        id: actionsView
                        Layout.fillHeight: true
                        visible: root.toolPanel === "actions"
                        Layout.fillWidth: true
                        Layout.preferredHeight: fileStack.constrained ? Layout.minimumHeight : actions.implicitHeight
                        Layout.maximumHeight: actions.implicitHeight
                        Layout.minimumHeight: Math.max(root.theme.target, transferRow.implicitHeight)
                        contentWidth: width
                        contentHeight: actions.implicitHeight
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        flickableDirection: Flickable.VerticalFlick
                        ScrollBar.vertical: ScrollBar { id: actionsBar }
                        onVisibleChanged: {
                            if (visible) {
                                contentY = 0
                                return
                            }
                            // Hidden descendants can keep focus across a resize and
                            // scroll the next opening back to the last destructive row.
                            for (let item = root.activeFocusItem; item; item = item.parent) {
                                if (item !== actions) continue
                                listing.forceActiveFocus(Qt.TabFocusReason)
                                break
                            }
                        }
                        function reveal(item) {
                            for (let ancestor = item; ancestor; ancestor = ancestor.parent) {
                                if (ancestor !== actions) continue
                                cancelFlick()
                                const top = item.mapToItem(actions, 0, 0).y
                                if (top < contentY) contentY = top
                                else if (top + item.height > contentY + height)
                                    contentY = Math.max(0, top + item.height - height)
                                break
                            }
                        }
                        function revealFocused() { if (visible) reveal(root.activeFocusItem) }
                        onHeightChanged: if (visible) Qt.callLater(revealFocused)
                        Connections {
                            target: root
                            function onActiveFocusItemChanged() {
                                if (actionsView.visible) actionsView.reveal(root.activeFocusItem)
                            }
                        }
                        ColumnLayout {
                            id: actions
                            width: Math.max(0, actionsView.width - actionsBar.implicitWidth)
                            spacing: root.theme.spacing[0]
                            RowLayout {
                                id: transferRow
                                Layout.fillWidth: true
                                visible: root.host.copiedName.length > 0
                                spacing: root.theme.spacing[0]
                                MallowButton {
                                    objectName: "filesPasteFile"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    text: root.host.copying ? (root.host.moving ? qsTr("이동 취소") : qsTr("복사 취소")) : qsTr("붙여넣기")
                                    Accessible.description: root.host.copying ? qsTr("진행 중인 작업 취소 요청") : qsTr("목록에서 Ctrl+V")
                                    enabled: root.host.copying ? !root.host.copyCancelPending : root.canPasteFile
                                    onClicked: {
                                        if (root.host.copying) root.host.cancelCopy()
                                        else root.pasteSelected()
                                    }
                                }
                                MallowButton {
                                    objectName: "filesClearCopy"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    enabled: root.listingActionsReady
                                    text: qsTr("선택 해제")
                                    Accessible.name: root.host.cutMode ? qsTr("이동 대상 선택 해제") : qsTr("복사 대상 선택 해제")
                                    Accessible.description: root.host.copiedName
                                    onClicked: {
                                        if (!root.host.clearCopy()) return
                                        root.closeTools()
                                        listing.forceActiveFocus()
                                    }
                                }
                            }
                            MallowLabel {
                                visible: root.host.copiedName.length > 0
                                theme: root.theme
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                text: (root.host.cutMode ? qsTr("이동 대상: %1") : qsTr("복사 대상: %1")).arg(root.host.copiedName)
                                wrapMode: Text.NoWrap
                                elide: Text.ElideMiddle
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: root.theme.spacing[0]
                                MallowButton {
                                    objectName: "filesCopyFile"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    text: qsTr("복사")
                                    Accessible.description: qsTr("목록에서 Ctrl+C")
                                    enabled: root.canCopyFile
                                    onClicked: { root.closeTools(); root.host.copyEntry(root.selectedPath) }
                                }
                                MallowButton {
                                    objectName: "filesCutFile"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    text: qsTr("잘라내기")
                                    Accessible.description: qsTr("목록에서 Ctrl+X")
                                    enabled: root.canCutFile
                                    onClicked: { root.closeTools(); root.host.cutEntry(root.selectedPath) }
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                MallowButton {
                                    objectName: "filesNewFolder"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    enabled: root.canMutate
                                    text: qsTr("새 폴더")
                                    Accessible.description: qsTr("Ctrl+Shift+N")
                                    onClicked: root.askName(false)
                                }
                                MallowButton {
                                    objectName: "filesRename"
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    enabled: root.canRename
                                    text: qsTr("이름 변경")
                                    Accessible.description: qsTr("F2")
                                    onClicked: root.askName(true)
                                }
                            }
                            MallowButton {
                                objectName: "filesTrashEntry"
                                theme: root.theme
                                Layout.fillWidth: true
                                visible: root.trashEligible
                                enabled: root.canTrash
                                text: qsTr("휴지통으로 이동")
                                Accessible.description: qsTr("목록에서 Delete")
                                onClicked: root.confirmTrash()
                            }
                        }
                    }
                    // Keep the cause and counts before a potentially very long path.
                    // A receipt cannot push the list, cancel or recovery off the screen.
                    Flickable {
                        id: receipt
                        objectName: "filesOperationReceipt"
                        visible: root.operationMessage.length > 0
                        Layout.fillWidth: true
                        // Leave the rest of the pane to navigation, commands and files.
                        Layout.preferredHeight: Math.min(contentHeight, Math.max(root.theme.target,
                            Math.floor(parent.height / (4 * lineStep)) * lineStep))
                        Layout.minimumHeight: Math.min(Layout.preferredHeight, root.theme.target)
                        clip: true
                        boundsBehavior: Flickable.StopAtBounds
                        flickableDirection: Flickable.VerticalFlick
                        contentWidth: width
                        contentHeight: operationStatus.implicitHeight
                        readonly property bool overflow: contentHeight > height
                        readonly property real lineStep: Math.max(1, Math.ceil(receiptFont.height))
                        FontMetrics { id: receiptFont; font: operationStatus.font }
                        activeFocusOnTab: overflow || activeFocus
                        ScrollBar.vertical: ScrollBar {
                            id: receiptBar
                            policy: receipt.overflow ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                        }
                        Keys.onPressed: event => {
                            if (!overflow || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return
                            let next = contentY
                            if (event.key === Qt.Key_Home) next = 0
                            else if (event.key === Qt.Key_End) next = contentHeight
                            else if (event.key === Qt.Key_Up) next -= lineStep
                            else if (event.key === Qt.Key_Down) next += lineStep
                            else if (event.key === Qt.Key_PageUp) next -= height
                            else if (event.key === Qt.Key_PageDown) next += height
                            else return
                            cancelFlick()
                            contentY = Math.max(0, Math.min(next, contentHeight - height))
                            event.accepted = true
                        }
                        MallowLabel {
                            id: operationStatus
                            objectName: "filesOperationStatus"
                            theme: root.theme
                            width: Math.max(0, receipt.width - receiptBar.implicitWidth)
                            font.pixelSize: root.compactHeader ? root.theme.caption : root.theme.body
                            font.underline: receipt.activeFocus && receipt.overflow
                            text: root.operationMessage + (root.copyInProgress
                                ? (root.host.copyPercent < 0 ? qsTr(" · 항목 조사 중") : qsTr(" · %1%").arg(root.host.copyPercent)) : "")
                            onTextChanged: { receipt.cancelFlick(); receipt.contentY = 0 }
                            Accessible.role: Accessible.AlertMessage
                            Accessible.description: receipt.overflow ? qsTr("위아래 방향키로 전체 결과 읽기") : ""
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: root.theme.spacing[0]
                        visible: root.recoveryOffered
                        MallowButton {
                            id: recoverButton
                            objectName: "filesRecoverCopy"
                            theme: root.theme
                            Layout.fillWidth: true
                            enabled: root.canRecoverCopy
                            text: root.recovery.kind === "batch"
                                ? qsTr("남은 %1개 복사").arg(root.recovery.count) : qsTr("대신 복사")
                            Accessible.description: qsTr("원본을 유지하고 복사할 항목 확인 · Ctrl+Alt+V")
                            onClicked: root.reviewCopyRecovery()
                        }
                        MallowButton {
                            objectName: "filesDismissRecovery"
                            theme: root.theme
                            enabled: root.canRecoverCopy
                            text: qsTr("닫기")
                            Accessible.name: qsTr("복사 제안 닫기")
                            onClicked: if (root.host.dismissCopyRecovery()) listing.forceActiveFocus()
                        }
                    }
                    ProgressBar {
                        objectName: "filesCopyProgress"
                        Layout.fillWidth: true
                        visible: root.copyInProgress
                        indeterminate: visible && root.host.copyPercent < 0 && !root.theme.reducedMotion
                        palette.dark: root.theme.accent
                        palette.midlight: root.theme.tint
                        from: 0
                        to: 100
                        value: Math.max(0, root.host.copyPercent)
                        Accessible.name: root.host.copyPercent < 0 ? qsTr("복사할 항목 조사 중") : qsTr("파일 복사 진행률")
                    }
                    GridView {
                        id: listing
                        objectName: "filesListing"
                        Layout.preferredHeight: fileStack.constrained && count ? root.preferredCellHeight : 0
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        enabled: !root.host.busy
                        activeFocusOnTab: true
                        keyNavigationEnabled: true
                        model: root.host.rows
                        cellWidth: root.gridMode ? Math.max(1, Math.floor(width / Math.max(1, Math.floor(width / 136)))) : width
                        cellHeight: Math.max(root.rowHeight, Math.min(root.preferredCellHeight, Math.floor(height)))
                        onMovingChanged: {
                            if (moving) root.host.pauseThumbnailRequests()
                            root.scheduleThumbnails()
                        }
                        // A resize can move a focused row without changing its index.
                        // Coalesce nested layouts, but never undo intentional browsing.
                        property bool followSelection: false
                        property bool reflowPending: false
                        onCurrentIndexChanged: followSelection = currentIndex >= 0
                        function scheduleReflow() {
                            root.scheduleThumbnails()
                            if (!followSelection || !currentItem) return
                            reflowPending = true
                            Qt.callLater(revealSelection, root.selectedPath)
                        }
                        function revealSelection(path) {
                            reflowPending = false
                            if (!followSelection || !visible || !enabled || moving || fileScroll.pressed
                                    || !path || path !== root.selectedPath || height <= 0) return
                            forceLayout()
                            if (path === root.selectedPath) positionViewAtIndex(currentIndex, GridView.Contain)
                        }
                        function checkAnchor(path) {
                            // Arrow-key tracking can pass through several off-screen
                            // positions while Qt animates the new row into view.
                            if (!reflowPending && !moving && !fileScroll.pressed
                                    && path === root.selectedPath && currentItem)
                                followSelection = currentItem.y < contentY + height
                                    && currentItem.y + currentItem.height > contentY
                        }
                        onContentYChanged: {
                            root.scheduleThumbnails()
                            if (moving || (fileScroll && fileScroll.pressed)) followSelection = false
                            else if (currentItem && !reflowPending) Qt.callLater(checkAnchor, root.selectedPath)
                        }
                        onOriginYChanged: root.scheduleThumbnails()
                        onAtYBeginningChanged: root.scheduleThumbnails()
                        onAtYEndChanged: root.scheduleThumbnails()
                        onContentHeightChanged: root.scheduleThumbnails()
                        onWidthChanged: scheduleReflow()
                        onHeightChanged: scheduleReflow()
                        onCellWidthChanged: scheduleReflow()
                        onCellHeightChanged: scheduleReflow()
                        onCountChanged: root.scheduleThumbnails()
                        Accessible.name: qsTr("파일 및 폴더")
                        Accessible.description: root.host.copySelectionMode
                            ? qsTr("방향키, Home, End, Page Up, Page Down으로 이동하고 Enter 또는 Space로 선택합니다. 일반 파일 최대 100개 또는 폴더 하나를 선택하세요.")
                            : qsTr("방향키, Home, End, Page Up, Page Down으로 이동하고 Enter 또는 Space로 폴더를 열거나 지원 파일을 미리 봅니다. 필터가 활성화된 상태에서 Esc로 검색창에 돌아갑니다.")
                        ScrollBar.vertical: ScrollBar { id: fileScroll }
                        function handlePageNavigation(event) {
                            if (count === 0) return false
                            let target = currentIndex
                            if (event.key === Qt.Key_Home) target = 0
                            else if (event.key === Qt.Key_End) target = count - 1
                            else if (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown) {
                                const columns = Math.max(1, Math.floor(width / cellWidth))
                                const page = Math.max(1, Math.floor(height / cellHeight)) * columns
                                target = currentIndex < 0 ? 0 : Math.max(0, Math.min(count - 1,
                                    currentIndex + (event.key === Qt.Key_PageDown ? page : -page)))
                            } else return false
                            cancelFlick()
                            currentIndex = target
                            positionViewAtIndex(target, GridView.Contain)
                            followSelection = true
                            event.accepted = true
                            return true
                        }
                        function handleListingKey(event) {
                            event.accepted = false
                            if (!root.listingActionsReady
                                    || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) return
                            if (handlePageNavigation(event)) return
                            if (event.key === Qt.Key_Escape && !root.host.copySelectionMode && root.filtersActive) {
                                root.showSearch(Qt.TabFocusReason)
                                searchField.selectAll()
                                event.accepted = true
                            } else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                                event.accepted = true
                                if (!event.isAutoRepeat) root.activateCurrent(true)
                            }
                        }
                        Keys.onPressed: event => handleListingKey(event)
                        delegate: MallowButton {
                            id: entry
                            required property var modelData
                            required property int index
                            objectName: "fileEntry" + index
                            theme: root.theme
                            plain: !root.gridMode
                            // The viewport owns each cell, not its wrapping content.
                            implicitWidth: listing.cellWidth - root.theme.spacing[0]
                            implicitHeight: listing.cellHeight - root.theme.spacing[0]
                            // Shrink the image first. If even its fallback mark cannot
                            // stack above both lines, keep the grid but place it beside them.
                            readonly property bool stacked: root.gridMode && height >=
                                labels.implicitHeight + marker.height + 3 * root.theme.spacing[0]
                            verticalPadding: Math.min(padding, Math.max(root.theme.spacing[0],
                                Math.floor((height - labels.implicitHeight
                                    - (stacked ? marker.height + root.theme.spacing[0] : 0)) / 2)))
                            focusPolicy: Qt.NoFocus
                            Keys.onPressed: event => listing.handleListingKey(event)
                            text: modelData.name
                            readonly property bool copySelected: root.host.copySelectionMode
                                && root.host.copySelectionPaths.indexOf(modelData.path) >= 0
                            enabled: !root.host.copySelectionMode || root.host.copySelectionEligible(modelData.path)
                            primary: root.host.copySelectionMode ? copySelected : GridView.isCurrentItem
                            Accessible.name: modelData.name
                            Accessible.description: metadata
                            readonly property string typeMarker: FileTypes.typeMarker(modelData.name, modelData.kind)
                            Accessible.checkable: root.host.copySelectionMode
                            Accessible.checked: copySelected
                            readonly property string metadata: modelData.kind === "directory" ? qsTr("폴더")
                                : modelData.kind === "link" ? qsTr("심볼릭 링크")
                                : modelData.kind === "file" ? ((root.host.order === "modified" || root.host.order === "modified-asc")
                                    ? qsTr("수정 · %1").arg(Qt.formatDateTime(new Date(modelData.modifiedMs), "yyyy-MM-dd hh:mm"))
                                    : qsTr("파일 · %1").arg(Format.storageBytes(modelData.size) || qsTr("크기 표시 범위 초과")))
                                : qsTr("특수 항목")
                            readonly property color ink: down && enabled ? pressedInk : restingInk
                            readonly property color markerInk: enabled && !down && !primary
                                && modelData.kind === "directory" ? theme.accent : ink
                            onClicked: {
                                listing.currentIndex = index
                                listing.forceActiveFocus()
                                root.activateCurrent(false)
                            }
                            contentItem: GridLayout {
                                columns: entry.stacked ? 1 : 2
                                rowSpacing: root.theme.spacing[0]
                                columnSpacing: 10
                                transform: Translate { y: entry.paintedY }
                                Item {
                                    Layout.preferredWidth: entry.stacked
                                        ? Math.max(marker.width, Math.min(2 * root.theme.target, entry.availableWidth))
                                        : marker.width
                                    Layout.preferredHeight: entry.stacked
                                        ? Math.max(marker.height, Math.min(root.thumbnailHeight, entry.availableHeight
                                            - labels.implicitHeight - root.theme.spacing[0])) : marker.height
                                    Layout.alignment: entry.stacked ? Qt.AlignHCenter : Qt.AlignVCenter
                                    Accessible.ignored: true
                                    Image {
                                        id: thumbnail
                                        objectName: "fileThumbnail" + entry.index
                                        anchors.fill: parent
                                        visible: status === Image.Ready
                                        fillMode: Image.PreserveAspectFit
                                        asynchronous: true
                                        cache: false
                                        sourceSize.width: 128
                                        sourceSize.height: 128
                                        source: {
                                            // Explicit dependency: worker results change without replacing the grid model.
                                            const revision = root.host.thumbnailEpoch
                                            return root.thumbnailsEnabled ? root.host.thumbnailSource(entry.modelData.path) : ""
                                        }
                                    }
                                    Item {
                                        id: marker
                                        anchors.centerIn: parent
                                        width: 36
                                        height: 32
                                        visible: thumbnail.status !== Image.Ready
                                        Rectangle {
                                            visible: entry.modelData.kind === "directory"
                                            x: 3; y: 2; width: 15; height: 9
                                            radius: 3; color: entry.markerInk
                                        }
                                        Rectangle {
                                            x: entry.modelData.kind === "directory" ? 1 : entry.typeMarker ? 2 : 7
                                            y: entry.modelData.kind === "directory" ? 7 : 1
                                            width: entry.modelData.kind === "directory" ? 34 : entry.typeMarker ? 32 : 22
                                            height: entry.modelData.kind === "directory" ? 22 : 29
                                            radius: 4
                                            color: "transparent"
                                            border.width: 2
                                            border.color: entry.markerInk
                                            Text {
                                                anchors.centerIn: parent
                                                width: parent.width - 6
                                                visible: entry.typeMarker.length > 0
                                                text: entry.typeMarker
                                                textFormat: Text.PlainText
                                                font.family: entry.font.family
                                                font.bold: true
                                                font.pixelSize: root.theme.caption
                                                minimumPixelSize: 8
                                                fontSizeMode: Text.Fit
                                                horizontalAlignment: Text.AlignHCenter
                                                color: entry.ink
                                                Accessible.ignored: true
                                            }
                                        }
                                    }
                                }
                                ColumnLayout {
                                    id: labels
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        Layout.fillWidth: true
                                        text: root.host.copySelectionMode
                                            ? (entry.copySelected ? "✓ " : "□ ") + entry.modelData.name : entry.modelData.name
                                        textFormat: Text.PlainText
                                        color: entry.ink
                                        font: entry.font
                                        elide: Text.ElideRight
                                        horizontalAlignment: entry.stacked ? Text.AlignHCenter : Text.AlignLeft
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: entry.metadata
                                        textFormat: Text.PlainText
                                        color: entry.secondaryContentInk
                                        font.family: entry.font.family
                                        font.pixelSize: root.theme.caption
                                        elide: Text.ElideRight
                                        horizontalAlignment: entry.stacked ? Text.AlignHCenter : Text.AlignLeft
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
                            : root.filtersActive ? qsTr("검색·유형 조건에 맞는 항목이 없습니다.")
                            : qsTr("표시할 항목이 없습니다.")
                    }
                    MallowButton {
                        objectName: "filesEmptyResetFilters"
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: !root.host.busy && listing.count === 0 && root.filtersActive && root.toolPanel !== "filter"
                        enabled: !searchField.inputMethodComposing
                        text: qsTr("검색·유형 초기화")
                        onClicked: root.resetFilters()
                    }
                }
            }
            Loader {
                id: splitLoader
                objectName: "filesSplitLoader"
                active: root.splitEverOpened
                asynchronous: false
                visible: root.splitVisible
                enabled: visible
                Accessible.ignored: !visible
                Layout.fillWidth: true
                Layout.preferredWidth: Math.floor(root.width / 2)
                Layout.fillHeight: true
                sourceComponent: Component {
                    FilesSplitPane {
                        theme: root.theme
                        host: root.host
                        selectedLeftPath: root.selectedFile ? root.selectedPath : ""
                        onTransferRequested: (path, fromRight, moving) => root.showBetween(path, fromRight, moving)
                        Accessible.ignored: !root.splitVisible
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
        MallowLabel {
            objectName: "filesOpenStatus"
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.showingCompactPlaces && root.host.openMessage.length > 0
            text: root.host.openMessage
            Accessible.role: Accessible.AlertMessage
        }
        // Keep one touch-sized strip. A file selection must not push the last
        // row below the viewport after keyboard navigation has revealed it.
        // Reserve each label's natural width; scrolling must follow keyboard focus too.
        Flickable {
            id: footer
            visible: !root.showingCompactPlaces
            Layout.fillWidth: true
            Layout.preferredHeight: footerRows.implicitHeight
            Layout.minimumHeight: Layout.preferredHeight
            contentWidth: footerRows.width
            contentHeight: footerRows.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.HorizontalFlick
            ScrollBar.horizontal: ScrollBar { id: footerScroll }
            function syncFocus(scrolling) {
                if (!visible) return
                const item = root.activeFocusItem
                if (item === footer) return
                for (let ancestor = item; ancestor; ancestor = ancestor.parent) {
                    if (ancestor !== footerRows) continue
                    const left = item.mapToItem(footerRows, 0, 0).x
                    if (scrolling) {
                        // A canceled press must not arm an obscured action for
                        // Return. Tab can re-enter the strip without opening a file.
                        if (left < contentX || left + item.width > contentX + width)
                            footer.forceActiveFocus(Qt.OtherFocusReason)
                        return
                    }
                    cancelFlick()
                    contentX = Math.max(0, Math.min(left, Math.max(contentX, left + item.width - width)))
                    return
                }
            }
            onContentXChanged: if (moving || (footerScroll && footerScroll.pressed)) syncFocus(true)
            Keys.onTabPressed: event => {
                // Native traversal may skip the strip while its first action is clipped.
                event.accepted = root.activeFocusItem === footer && event.modifiers === Qt.NoModifier
                if (event.accepted) footer.nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason)
            }
            onWidthChanged: Qt.callLater(syncFocus, false)
            onContentWidthChanged: Qt.callLater(syncFocus, false)
            Connections {
                target: root
                function onActiveFocusItemChanged() {
                    // Do not move the pressed button underneath the pointer.
                    const item = root.activeFocusItem as MallowButton
                    if (item && item.focusReason !== Qt.MouseFocusReason) footer.syncFocus(false)
                }
            }
            GridLayout {
                id: footerRows
                width: Math.max(footer.width, implicitWidth)
                columns: 2
                columnSpacing: root.theme.spacing[0]
                RowLayout {
                    id: openActions
                    Layout.fillWidth: true
                    visible: !root.showingCompactPlaces && root.selectedFile && !root.host.copySelectionMode
                        && root.toolPanel !== "actions"
                    FontMetrics { id: actionMetrics; font: defaultOpen.font }
                    spacing: root.theme.spacing[0]
                    // Natural widths of the full labels, never the assigned ones.
                    readonly property bool compact: footer.width < fileDetails.implicitWidth + footerRows.columnSpacing + spacing
                        + actionMetrics.advanceWidth(defaultOpen.label) + defaultOpen.leftPadding + defaultOpen.rightPadding
                        + actionMetrics.advanceWidth(otherOpen.label) + otherOpen.leftPadding + otherOpen.rightPadding
                    MallowButton {
                        id: defaultOpen
                        readonly property string label: qsTr("기본 앱으로 열기")
                        objectName: "filesOpen"
                        horizontalPadding: root.theme.spacing[0]
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: !root.showingCompactPlaces && root.selectedFile
                        enabled: root.canOpen
                        text: openActions.compact ? qsTr("기본 앱") : label
                        Accessible.name: label
                        Accessible.description: enabled ? qsTr("Ctrl+O") : qsTr("지원하는 일반 파일만 열 수 있습니다.")
                        onClicked: root.host.openEntry(root.selectedPath)
                    }
                    MallowButton {
                        id: otherOpen
                        readonly property string label: qsTr("다른 앱으로 열기")
                        objectName: "filesOpenWith"
                        horizontalPadding: root.theme.spacing[0]
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: root.openDocument
                        enabled: root.canOpen
                        text: openActions.compact ? qsTr("다른 앱…") : label
                        Accessible.name: label
                        Accessible.description: qsTr("Ctrl+Alt+O · 이번만 열기")
                        onClicked: root.showOpenWith()
                    }
                    MallowButton {
                        objectName: "filesCompat"
                        horizontalPadding: root.theme.spacing[0]
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: !root.openDocument || root.canCompat
                        enabled: root.canCompat
                        text: qsTr("호환 엔진 확인")
                        Accessible.name: text
                        Accessible.description: qsTr("Ctrl+Shift+O · 실행하지 않고 호환 경로 확인")
                        onClicked: root.showCompat()
                    }
                }
                RowLayout {
                    id: fileDetails
                    Layout.fillWidth: true
                    spacing: root.theme.spacing[0]
                    MallowButton {
                        objectName: "filesProperties"
                        horizontalPadding: root.theme.spacing[0]
                        plain: true
                        Layout.fillWidth: true
                        theme: root.theme
                        text: qsTr("속성")
                        enabled: root.canProperties
                        Accessible.name: root.selectedPath ? qsTr("선택 항목 속성") : qsTr("현재 폴더 속성")
                        Accessible.description: qsTr("Alt+Enter")
                        onClicked: root.showProperties()
                    }
                    MallowButton {
                        objectName: "filesPreview"
                        horizontalPadding: root.theme.spacing[0]
                        plain: true
                        Layout.fillWidth: true
                        theme: root.theme
                        text: qsTr("미리보기")
                        enabled: root.canPreview
                        onClicked: root.showPreview()
                    }
                    MallowButton {
                        objectName: "filesCopyPath"
                        horizontalPadding: root.theme.spacing[0]
                        plain: true
                        Layout.fillWidth: true
                        theme: root.theme
                        text: qsTr("경로 복사")
                        Accessible.name: root.host.copySelectionMode ? qsTr("선택 경로 %1개 복사").arg(root.host.copySelectionPaths.length)
                            : root.selectedPath ? qsTr("선택 항목 경로 복사") : qsTr("현재 폴더 경로 복사")
                        Accessible.description: qsTr("목록에서 Ctrl+Shift+C")
                        enabled: root.canCopyPath
                        onClicked: root.copyCurrentPaths()
                    }
                }
            }
        }
    }
}
