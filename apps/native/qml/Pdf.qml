import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 PDF")
    width: 1100
    height: 760
    minimumHeight: 540
    readonly property bool wide: width >= 720
    property bool organize: false
    property var discardIntent: null
    property var discardAccepted: null
    property var openIntent: null
    property var closeIntent: null
    property string actionNotice: ""
    readonly property bool hasDocument: host.count > 0
    readonly property bool hasMultiplePages: host.count > 1
    readonly property real fitZoom: 1
    readonly property real maxZoom: 3
    readonly property real zoomStep: 0.5
    property real zoom: fitZoom
    property bool appendDocument: false
    property bool extractPage: false
    property string extractRange: ""
    property string approvedPage: ""
    readonly property bool modalActive: openDialog.visible || saveDialog.visible || discard.visible
        || exportWarning.visible || removeDialog.visible || rangeDialog.visible || moveDialog.visible
    readonly property bool shortcutReady: !host.busy && !modalActive
    readonly property bool readingShortcutReady: shortcutReady && hasDocument
        && !searchField.activeFocus && !pageJump.activeFocus
        && !searchField.inputMethodComposing && !pageJump.inputMethodComposing
    // Qt may retain focus on a hidden page field after opening a shorter
    // document. Recheck after layout: never take focus back from another
    // control, an editor or a dialog that opened in the meantime.
    readonly property bool needsReadingFocus: active && shortcutReady && hasDocument
        && !!activeFocusItem && !activeFocusItem.visible
        && (activeFocusItem === pageJump || thumbnailList.activeFocus
            || activeFocusItem.parent === navigation || activeFocusItem.parent === searchBar)
    onNeedsReadingFocusChanged: if (needsReadingFocus) Qt.callLater(() => {
        if (root.needsReadingFocus && fitButton.visible)
            fitButton.forceActiveFocus(Qt.TabFocusReason)
    })
    function stepZoom(direction) {
        zoom = Math.max(fitZoom, Math.min(maxZoom, zoom + direction * zoomStep))
    }
    function approvedScope(approved, current, busy) {
        return !busy && !!approved && approved === current
    }



    // Keep the same point in the actual painted page, not in its letterbox.
    function pageAxis(oldPainted, oldViewport, oldPosition, painted, viewport) {
        const oldExtent = Math.max(oldPainted, oldViewport)
        const extent = Math.max(painted, viewport)
        const anchor = oldPainted > 0 && oldViewport > 0
            ? Math.max(0, Math.min(1, (oldPosition + oldViewport / 2 - (oldExtent - oldPainted) / 2) / oldPainted))
            : 0.5
        return Math.max(0, Math.min(extent - viewport,
            (extent - painted) / 2 + anchor * painted - viewport / 2))
    }

    function pageSize(width, height, sourceWidth, sourceHeight, zoom) {
        if (![width, height, sourceWidth, sourceHeight, zoom].every(v => Number.isFinite(v) && v > 0))
            return [0, 0]
        const scale = Math.min(width / sourceWidth, height / sourceHeight) * zoom
        return [sourceWidth * scale, sourceHeight * scale]
    }

    Connections {
        target: root.host
        function onSelectedChanged() {
            if (root.approvedPage && root.approvedPage !== root.host.pageUrl)
                root.approvedPage = ""
            root.revokeDocumentIntents()
        }
        function onChanged() {
            if (root.host.busy) root.approvedPage = ""
            root.revokeDocumentIntents()
        }
    }
    function openDocument(append) {
        if (!shortcutReady) return
        approvedPage = ""
        actionNotice = ""
        discardIntent = null
        discardAccepted = null
        const intent = captureDocumentIntent(append ? "append" : "open")
        if (!append && host.dirty) beginDiscard(intent)
        else showOpenPicker(intent)
    }
    function captureDocumentIntent(action) {
        // pageUrl includes the layout revision as well as the selected page.
        // An empty document still has a valid, explicit opening intent.
        return {action: action, page: host.pageUrl, dirty: host.dirty, count: host.count}
    }
    function intentCurrent(intent) {
        return !!intent && !host.busy && intent.page === host.pageUrl
            && intent.dirty === host.dirty && intent.count === host.count
    }
    function revokeDocumentIntents() {
        if (discardIntent && !intentCurrent(discardIntent)) {
            discardIntent = null
            discardAccepted = null
            actionNotice = qsTr("문서가 변경되었습니다. 작업을 다시 요청하세요.")
        }
        if (openIntent && !intentCurrent(openIntent)) {
            openIntent = null
            actionNotice = qsTr("문서가 변경되었습니다. 작업을 다시 요청하세요.")
        }
        if (closeIntent && !intentCurrent(closeIntent)) closeIntent = null
    }
    function beginDiscard(intent) {
        discardAccepted = null
        discardIntent = intent
        discard.open()
    }
    function showOpenPicker(intent) {
        if (!visible || modalActive || !intentCurrent(intent)) return
        openIntent = intent
        appendDocument = intent.action === "append"
        openDialog.open()
    }
    function acceptOpenFile(url) {
        const intent = openIntent
        openIntent = null
        if (!visible || !intentCurrent(intent)) {
            if (visible) actionNotice = qsTr("문서가 변경되었습니다. 파일을 다시 선택하세요.")
            return false
        }
        actionNotice = ""
        host.openPdf(url, intent.action === "append")
        return true
    }
    function finishDiscard() {
        const intent = discardIntent
        // Wait for the modal exit; the old action must not overtake a new
        // confirmation or a document change during the transition.
        Qt.callLater(() => {
            if (root.discardIntent !== intent || discard.visible) return
            const approved = !!intent && root.discardAccepted === intent && root.intentCurrent(intent)
            root.discardIntent = null
            root.discardAccepted = null
            if (!approved || !root.visible || root.modalActive) return
            if (intent.action === "close") {
                root.closeIntent = intent
                root.close()
                root.closeIntent = null
            } else root.showOpenPicker(intent)
        })
    }
    function saveDocument(extract) {
        if (!shortcutReady || !host.count) return
        approvedPage = host.pageUrl
        extractPage = extract
        extractRange = ""
        exportWarning.open()
    }
    FileDialog {
        id: openDialog
        objectName: "pdfOpenDialog"
        title: root.appendDocument ? qsTr("PDF 추가") : qsTr("PDF 열기")
        nameFilters: [qsTr("PDF 문서 (*.pdf)")]
        onAccepted: root.acceptOpenFile(selectedFile)
        onRejected: root.openIntent = null
    }
    FileDialog {
        id: saveDialog
        title: root.extractPage ? qsTr("페이지 추출") : qsTr("복사본 저장")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "pdf"
        nameFilters: [qsTr("PDF 문서 (*.pdf)")]
        onAccepted: {
            if (!root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)) return
            if (root.extractRange.length) root.host.saveRange(selectedFile, root.extractRange)
            else root.host.saveCopy(selectedFile, root.extractPage)
        }
    }
    MallowConfirmDialog {
        id: discard
        objectName: "pdfDiscardDialog"
        theme: root.theme
        width: Math.min(root.width - 24, 440)
        title: qsTr("저장하지 않은 변경")
        message: confirmationEnabled ? qsTr("페이지 구성을 저장하지 않고 계속할까요?")
            : qsTr("문서가 변경되었습니다. 취소한 뒤 다시 요청하세요.")
        confirmationText: qsTr("계속")
        confirmationEnabled: root.intentCurrent(root.discardIntent)
        onAccepted: root.discardAccepted = root.intentCurrent(root.discardIntent) ? root.discardIntent : null
        onRejected: root.discardAccepted = null
        onClosed: root.finishDiscard()
    }
    MallowConfirmDialog {
        id: exportWarning
        theme: root.theme
        width: Math.min(root.width - 24, 460)
        title: qsTr("새 PDF 저장")
        message: qsTr("원본은 유지합니다. 복사본에는 북마크, 전자서명, 양식 등이 유지되지 않을 수 있습니다.")
        confirmationText: qsTr("저장 위치 선택")
        confirmationEnabled: root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)
        onAccepted: if (root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)) saveDialog.open()
    }
    MallowConfirmDialog {
        id: removeDialog
        theme: root.theme
        width: Math.min(root.width - 24, 440)
        title: qsTr("페이지 제외")
        message: qsTr("선택한 페이지를 새 문서에서 제외할까요? 원본은 유지합니다.")
        confirmationText: qsTr("제외")
        confirmationEnabled: root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)
        onAccepted: if (root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)) root.host.removePage()
    }
    MallowConfirmDialog {
        id: rangeDialog
        theme: root.theme
        width: Math.min(root.width - 24, 460)
        title: qsTr("페이지 범위 추출")
        message: qsTr("현재 편집 문서의 페이지 번호 또는 홀수·짝수를 쉼표로 구분해 입력하세요.")
        confirmationText: qsTr("계속")
        readonly property int pageCount: root.host.busy || root.host.count === 0 || rangeField.inputMethodComposing
            ? 0 : root.host.rangePageCount(rangeField.text)
        confirmationEnabled: pageCount > 0 && root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: rangeDialog.message + "\n" + qsTr("예: 1-3, 마지막 / 홀수 / 마지막-1 (역순) · 입력 순서대로 저장")
            }
            MallowField {
                id: rangeField
                objectName: "pdfRange"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 1024
                placeholderText: qsTr("1-3, 마지막")
                Accessible.name: qsTr("추출할 페이지 범위")
            }
            MallowLabel {
                theme: root.theme
                objectName: "pdfRangeFeedback"
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: rangeField.inputMethodComposing ? qsTr("입력을 완료해 주세요.")
                    : rangeDialog.pageCount > 0 ? qsTr("%1개 페이지를 추출합니다.").arg(rangeDialog.pageCount)
                    : qsTr("1–%1 범위 또는 홀수·짝수·마지막을 중복 없이 입력하세요.").arg(root.host.count)
            }
        }
        onAccepted: {
            if (root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)
                    && !rangeField.inputMethodComposing && root.host.validateRange(rangeField.text)) {
                root.extractPage = true
                root.extractRange = rangeField.text
                exportWarning.open()
            }
        }
    }
    MallowConfirmDialog {
        id: moveDialog
        theme: root.theme
        width: Math.min(root.width - 24, 420)
        title: qsTr("페이지 이동")
        message: qsTr("선택한 페이지의 새 위치를 입력하세요.")
        confirmationText: qsTr("이동")
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: moveDialog.message
            }
            SpinBox {
                id: movePosition
                objectName: "pdfMovePosition"
                Layout.fillWidth: true
                Layout.minimumHeight: 48
                from: 1
                to: Math.max(1, root.host.count)
                editable: true
                Accessible.name: qsTr("새 페이지 위치")
            }
        }
        confirmationEnabled: root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)
        onAccepted: if (root.approvedScope(root.approvedPage, root.host.pageUrl, root.host.busy)) root.host.moveTo(movePosition.value - 1)
    }
    onClosing: event => {
        const approved = intentCurrent(closeIntent) && closeIntent.action === "close"
        closeIntent = null
        if (modalActive || host.busy) {
            event.accepted = false
            return
        }
        if (host.dirty && !approved) {
            event.accepted = false
            actionNotice = ""
            beginDiscard(captureDocumentIntent("close"))
            return
        }
        discardIntent = null
        discardAccepted = null
        openIntent = null
    }
    Shortcut {
        sequences: [StandardKey.Open]
        enabled: root.shortcutReady
        onActivated: root.openDocument(false)
    }
    Shortcut {
        sequences: [StandardKey.SaveAs]
        enabled: root.shortcutReady && root.host.count > 0
        onActivated: root.saveDocument(false)
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: root.shortcutReady && root.host.count > 0
        onActivated: searchField.forceActiveFocus()
    }
    Shortcut {
        sequences: [StandardKey.ZoomIn]
        enabled: root.readingShortcutReady && root.zoom < root.maxZoom
        onActivated: root.stepZoom(1)
    }
    Shortcut {
        sequences: [StandardKey.ZoomOut]
        enabled: root.readingShortcutReady && root.zoom > root.fitZoom
        onActivated: root.stepZoom(-1)
    }
    Shortcut {
        sequence: "Ctrl+0"
        enabled: root.readingShortcutReady
        onActivated: root.zoom = root.fitZoom
    }
    Shortcut {
        sequence: "PageDown"
        enabled: root.readingShortcutReady && root.host.index + 1 < root.host.count
        onActivated: root.host.select(root.host.index + 1)
    }
    Shortcut {
        sequence: "PageUp"
        enabled: root.readingShortcutReady && root.host.index > 0
        onActivated: root.host.select(root.host.index - 1)
    }

    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: root.readingShortcutReady && root.host.canUndo
        onActivated: root.host.undo()
    }
    Shortcut {
        sequences: [StandardKey.Redo]
        enabled: root.readingShortcutReady && root.host.canRedo
        onActivated: root.host.redo()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.theme.spacing[2]
        spacing: root.theme.spacing[1]

        // Keep one Open action, centered with its guidance or error until a
        // document arrives. No disabled editor chrome in the empty state.
        Item { visible: !root.hasDocument; Layout.fillHeight: true }
        MallowLabel {
            objectName: "pdfEmptyStatus"
            theme: root.theme
            visible: !root.hasDocument
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            text: root.actionNotice || root.host.status
        }
        RowLayout {
            id: header
            Layout.fillWidth: root.hasDocument
            Layout.alignment: Qt.AlignHCenter
            spacing: root.theme.spacing[0]
            readonly property string openLabel: qsTr("PDF 열기")
            readonly property string editLabel: qsTr("페이지 편집")
            readonly property bool compact: root.hasDocument && width < fullLabels.advanceWidth
                + 4 * root.theme.spacing[1] + 2 * spacing + 2 * root.theme.target
            TextMetrics {
                id: fullLabels
                font: openButton.font
                text: header.openLabel + header.editLabel
            }
            MallowButton {
                id: openButton
                theme: root.theme
                objectName: "pdfOpen"
                primary: !root.hasDocument
                horizontalPadding: root.theme.spacing[1]
                text: header.compact ? qsTr("열기") : header.openLabel
                Accessible.name: header.openLabel
                enabled: !root.host.busy
                onClicked: root.openDocument(false)
            }
            MallowLabel {
                theme: root.theme
                objectName: "pdfDocumentTitle"
                visible: root.hasDocument
                heading: true
                font.pixelSize: header.compact ? root.theme.body : root.theme.section
                wrapMode: Text.NoWrap
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                maximumLineCount: 1
                elide: Text.ElideMiddle
                text: root.host.title + (root.host.dirty ? " *" : "")
            }
            MallowButton {
                theme: root.theme
                objectName: "pdfOrganize"
                visible: root.hasDocument
                horizontalPadding: root.theme.spacing[1]
                text: header.compact ? qsTr("편집") : header.editLabel
                Accessible.name: header.editLabel
                checkable: true
                checked: root.organize
                enabled: root.host.count > 0
                onClicked: root.organize = checked
            }
        }

        Item { visible: !root.hasDocument; Layout.fillHeight: true }

        RowLayout {
            id: searchBar
            visible: root.hasDocument
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowField {
                id: searchField
                objectName: "pdfSearch"
                theme: root.theme
                Layout.fillWidth: true
                placeholderText: qsTr("문서 검색")
                Accessible.name: qsTr("문서 검색")
                maximumLength: 128
                enabled: root.host.count > 0 && !root.host.busy
                onAccepted: root.host.search(text)
            }
            MallowButton {
                theme: root.theme
                objectName: "pdfSearchSubmit"
                horizontalPadding: root.theme.spacing[1]
                text: qsTr("찾기")
                enabled: root.host.count > 0 && !root.host.busy
                onClicked: root.host.search(searchField.text)
            }
            MallowButton {
                theme: root.theme
                text: "‹"
                Accessible.name: qsTr("이전 검색 결과")
                visible: root.hasMultiplePages && root.host.matchCount > 0
                enabled: root.host.matchCount > 0 && !root.host.busy
                onClicked: root.host.nextMatch(-1)
            }
            MallowButton {
                theme: root.theme
                text: "›"
                Accessible.name: qsTr("다음 검색 결과")
                visible: root.hasMultiplePages && root.host.matchCount > 0
                enabled: root.host.matchCount > 0 && !root.host.busy
                onClicked: root.host.nextMatch(1)
            }
        }

        GridLayout {
            columns: root.wide ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            rowSpacing: root.theme.spacing[1]
            columnSpacing: root.theme.spacing[1]
            visible: root.host.count > 0

            FontMetrics {
                id: captionMetrics
                font.family: root.theme.fontFamily
                font.pixelSize: root.theme.caption
            }
            ListView {
                id: thumbnailList
                objectName: "pdfPages"
                readonly property real captionSpace: Math.ceil(captionMetrics.height) + 3 * root.theme.spacing[0]
                readonly property real stripHeight: root.theme.target + captionSpace
                Layout.preferredWidth: root.wide ? 2 * (root.theme.target + root.theme.spacing[1]) : -1
                Layout.preferredHeight: root.wide ? -1 : stripHeight
                Layout.minimumHeight: root.theme.target
                Layout.maximumHeight: root.wide ? Infinity : stripHeight
                Layout.fillHeight: true
                Layout.fillWidth: !root.wide
                orientation: root.wide ? ListView.Vertical : ListView.Horizontal
                visible: root.host.count > 1
                model: visible ? root.host.pages : null
                currentIndex: root.host.index
                clip: true
                spacing: root.theme.spacing[1]

                // Reflow may change both the delegate dimensions and the scroll
                // axis. Reveal once after layout, never on manual scrolling.
                function revealSelection() {
                    if (!visible || width <= 0 || height <= 0 || currentIndex < 0 || currentIndex >= count) return
                    forceLayout()
                    positionViewAtIndex(currentIndex, ListView.Contain)
                }
                onCurrentIndexChanged: Qt.callLater(revealSelection)
                onCountChanged: Qt.callLater(revealSelection)
                onOrientationChanged: Qt.callLater(revealSelection)
                onWidthChanged: Qt.callLater(revealSelection)
                onHeightChanged: Qt.callLater(revealSelection)

                delegate: MallowButton {
                    id: thumb
                    required property int index
                    required property var modelData
                    theme: root.theme
                    width: root.wide ? thumbnailList.width : 2 * root.theme.target
                    height: root.wide ? Math.min(thumbnailList.height, 2 * root.theme.target + thumbnailList.captionSpace)
                                      : thumbnailList.height
                    padding: root.theme.spacing[0]
                    onVisualFocusChanged: if (visualFocus) thumbnailList.positionViewAtIndex(index, ListView.Contain)
                    text: (index + 1).toString()
                    checked: index === root.host.index
                    Accessible.name: qsTr("페이지 ") + (index + 1) + " · " + modelData.name + " · " + modelData.sourcePage
                    enabled: !root.host.busy
                    contentItem: ColumnLayout {
                        spacing: root.theme.spacing[0]
                        Image {
                            Layout.minimumHeight: 0
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            source: modelData.thumb
                            fillMode: Image.PreserveAspectFit
                            asynchronous: true
                        }
                        Text {
                            Layout.fillWidth: true
                            text: thumb.text
                            color: thumb.contentInk
                            horizontalAlignment: Text.AlignHCenter
                            font.pixelSize: root.theme.caption
                        }
                    }
                    onClicked: root.host.select(index)
                }
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: root.theme.target + 2 * root.theme.spacing[1]
                Layout.preferredHeight: 2 * (root.theme.target + root.theme.spacing[1])
                color: root.theme.view
                radius: root.theme.radius
                clip: true
                Flickable {
                    id: canvas
                    anchors.fill: parent
                    anchors.margins: root.theme.spacing[1]
                    clip: true
                    objectName: "pdfCanvas"
                    property real paintedPageWidth: 0
                    property real paintedPageHeight: 0
                    property real appliedWidth: 0
                    property real appliedHeight: 0
                    property string appliedUrl: ""
                    readonly property real requestedZoom: root.zoom
                    readonly property bool pageReady: pageImage.status === Image.Ready
                        && pageImage.sourceSize.width > 0 && pageImage.sourceSize.height > 0
                    contentWidth: 0
                    contentHeight: 0
                    interactive: pageReady && (contentWidth > width + 0.01 || contentHeight > height + 0.01)
                    boundsBehavior: Flickable.StopAtBounds
                    // Flickable may clamp before syncGeometry runs. Remember
                    // the last user position on each axis independently; a
                    // temporary letterbox must not replace it with the center.
                    readonly property var readingX: ({})
                    readonly property var readingY: ({})
                    property bool applyingGeometry: false
                    property real appliedZoom: 0
                    function remember(axis, painted, viewport, offset) {
                        axis.painted = painted
                        axis.viewport = viewport
                        axis.offset = offset
                    }
                    onContentXChanged: if (!applyingGeometry && width === appliedWidth)
                        remember(readingX, paintedPageWidth, width, contentX)
                    onContentYChanged: if (!applyingGeometry && height === appliedHeight)
                        remember(readingY, paintedPageHeight, height, contentY)
                    function syncGeometry() {
                        // A loading image may temporarily have no source size.
                        // Do not consume the previous reading anchor until ready.
                        if (!pageReady || width <= 0 || height <= 0) return
                        const size = root.pageSize(width, height, pageImage.sourceSize.width,
                                                   pageImage.sourceSize.height, requestedZoom)
                        const url = String(pageImage.source)
                        const samePage = appliedUrl === url
                        if (samePage && appliedWidth === width && appliedHeight === height
                                && paintedPageWidth === size[0] && paintedPageHeight === size[1]) return
                        applyingGeometry = true
                        cancelFlick()
                        const x = samePage ? root.pageAxis(readingX.painted, readingX.viewport, readingX.offset, size[0], width)
                                           : Math.max(0, (size[0] - width) / 2)
                        const y = samePage ? root.pageAxis(readingY.painted, readingY.viewport, readingY.offset, size[1], height) : 0
                        appliedUrl = url
                        appliedWidth = width
                        appliedHeight = height
                        paintedPageWidth = size[0]
                        paintedPageHeight = size[1]
                        contentWidth = Math.max(width, size[0])
                        contentHeight = Math.max(height, size[1])
                        contentX = x
                        contentY = y
                        if (!samePage || requestedZoom !== appliedZoom) {
                            remember(readingX, size[0], width, x)
                            remember(readingY, size[1], height, y)
                            appliedZoom = requestedZoom
                        }
                        applyingGeometry = false
                    }
                    onWidthChanged: Qt.callLater(syncGeometry)
                    onHeightChanged: Qt.callLater(syncGeometry)
                    onRequestedZoomChanged: Qt.callLater(syncGeometry)
                    Component.onCompleted: Qt.callLater(syncGeometry)
                    Image {
                        id: pageImage
                        objectName: "pdfPageImage"
                        width: canvas.paintedPageWidth
                        height: canvas.paintedPageHeight
                        x: (canvas.contentWidth - width) / 2
                        y: (canvas.contentHeight - height) / 2
                        onStatusChanged: Qt.callLater(canvas.syncGeometry)
                        onSourceSizeChanged: Qt.callLater(canvas.syncGeometry)
                        source: root.host.pageUrl
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        cache: false
                        Accessible.role: Accessible.Graphic
                        Accessible.name: qsTr("문서 페이지 ") + (root.host.index + 1)
                    }
                }
            }
        }

        GridLayout {
            id: navigation
            visible: root.hasDocument
            // Keep the page field and percentage legible without squeezing
            // the four side controls below the shared minimum target.
            readonly property real singleRowWidth: 4 * root.theme.target + 5 * columnSpacing
                + pageJump.Layout.minimumWidth + pageTotal.implicitWidth + pageNumber.spacing
                + fitButton.Layout.minimumWidth
            // The grid itself can be held wide by its six-column minimum.
            columns: root.hasMultiplePages && parent.width >= Math.ceil(singleRowWidth) ? 6 : 3
            rowSpacing: root.theme.spacing[0]
            columnSpacing: root.theme.spacing[0]
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "‹"
                objectName: "pdfPreviousPage"
                visible: root.hasMultiplePages
                Accessible.name: qsTr("이전 페이지")
                enabled: root.host.index > 0 && !root.host.busy
                onClicked: root.host.select(root.host.index - 1)
            }
            RowLayout {
                id: pageNumber
                visible: root.hasMultiplePages
                Layout.fillWidth: true
                spacing: root.theme.spacing[0]
                MallowField {
                    id: pageJump
                    objectName: "pdfPageJump"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: Math.max(root.theme.target, leftPadding + rightPadding
                        + String(root.host.count).length * root.theme.body)
                    text: root.host.count ? String(root.host.index + 1) : ""
                    placeholderText: "—"
                    maximumLength: 3
                    horizontalAlignment: TextInput.AlignHCenter
                    validator: IntValidator { bottom: 1; top: Math.max(1, root.host.count) }
                    Accessible.name: qsTr("이동할 페이지 번호, 전체 ") + root.host.count
                    enabled: root.host.count > 0 && !root.host.busy
                    onAccepted: if (acceptableInput) root.host.select(Number(text) - 1)
                    Connections {
                        target: root.host
                        function onSelectedChanged() { pageJump.text = root.host.count ? String(root.host.index + 1) : "" }
                    }
                }
                MallowLabel {
                    theme: root.theme
                    id: pageTotal
                    objectName: "pdfPageTotal"
                    visible: root.host.count > 0
                    text: qsTr("/ %1").arg(root.host.count)
                    wrapMode: Text.NoWrap
                    Accessible.ignored: true
                }
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "›"
                objectName: "pdfNextPage"
                visible: root.hasMultiplePages
                Accessible.name: qsTr("다음 페이지")
                enabled: root.host.index + 1 < root.host.count && !root.host.busy
                onClicked: root.host.select(root.host.index + 1)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "−"
                objectName: "pdfZoomOut"
                Accessible.name: qsTr("축소")
                enabled: root.zoom > root.fitZoom
                onClicked: root.stepZoom(-1)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                id: fitButton
                objectName: "pdfFit"
                Layout.minimumWidth: Math.max(root.theme.target, leftPadding + rightPadding
                    + text.length * root.theme.body)
                text: Math.round(root.zoom * 100) + "%"
                Accessible.name: qsTr("화면 맞춤 (Ctrl+0)")
                onClicked: root.zoom = root.fitZoom
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "+"
                objectName: "pdfZoomIn"
                Accessible.name: qsTr("확대")
                enabled: root.zoom < root.maxZoom
                onClicked: root.stepZoom(1)
            }
        }

        Flickable {
            id: organizeScroll
            objectName: "pdfEditScroll"
            visible: root.organize && root.host.count > 0
            Layout.fillWidth: true
            Layout.minimumHeight: organizeTools.cell.height
            Layout.preferredHeight: Math.min(organizeTools.implicitHeight,
                2 * organizeTools.cell.height + organizeTools.rowSpacing)
            Layout.maximumHeight: Layout.preferredHeight
            contentWidth: width
            contentHeight: organizeTools.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollBar.vertical: ScrollBar {
                id: editBar
                policy: organizeScroll.contentHeight > organizeScroll.height
                    ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                onPressedChanged: if (pressed) organizeScroll.followFocus = false
            }

            // Follow keyboard focus after grid reflow, without fighting a
            // pointer drag, a manual scroll or a modal that just took focus.
            readonly property MallowButton focusedAction: root.activeFocusItem?.parent === organizeTools
                ? root.activeFocusItem as MallowButton : null
            property bool followFocus: false
            onMovementStarted: followFocus = false
            onFocusedActionChanged: {
                followFocus = !!focusedAction
                if (followFocus) Qt.callLater(revealAction)
            }
            onHeightChanged: Qt.callLater(revealAction)
            onContentHeightChanged: Qt.callLater(revealAction)
            function revealAction() {
                const item = focusedAction
                if (!visible || !followFocus || !item || !item.visible || !item.enabled
                        || !item.activeFocus || item.focusReason === Qt.MouseFocusReason
                        || dragging || editBar.pressed || height <= 0) return
                const top = item.mapToItem(contentItem, 0, 0).y
                const next = Math.min(top, Math.max(contentY, top + item.height - height))
                cancelFlick()
                contentY = Math.max(originY, Math.min(next, originY + contentHeight - height))
            }
            PdfTools {
                id: organizeTools
                width: Math.max(0, organizeScroll.width - editBar.implicitWidth)
                theme: root.theme
                host: root.host
                onAddRequested: root.openDocument(true)
                onRemoveRequested: { root.approvedPage = root.host.pageUrl; removeDialog.open() }
                onExtractRequested: root.saveDocument(true)
                onRangeRequested: { root.approvedPage = root.host.pageUrl; rangeField.text = String(root.host.index + 1); rangeDialog.open() }
                onMoveRequested: { root.approvedPage = root.host.pageUrl; movePosition.value = root.host.index + 1; moveDialog.open() }
            }
        }
        RowLayout {
            visible: root.host.count > 0
            Layout.fillWidth: true
            spacing: root.theme.spacing[1]
            MallowLabel {
                objectName: "pdfStatus"
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                maximumLineCount: 2
                elide: Text.ElideRight
                text: root.actionNotice || (root.host.matchCount && root.host.matchPosition
                    ? root.host.matchPosition + " / " + root.host.matchCount + " · " + root.host.status
                    : root.host.matchCount ? qsTr("현재 페이지 일치 없음") + " · " + root.host.status : root.host.status)
            }
            MallowButton {
                theme: root.theme
                objectName: "pdfSaveCopy"
                primary: true
                horizontalPadding: root.theme.spacing[1]
                verticalPadding: root.theme.spacing[1]
                Layout.minimumWidth: implicitWidth
                text: qsTr("복사본 저장")
                enabled: root.host.count > 0 && !root.host.busy
                onClicked: root.saveDocument(false)
            }
        }
    }
}
