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
    property real zoom: 1
    property bool appendDocument: false
    property bool extractPage: false
    property string extractRange: ""
    property string approvedPage: ""
    readonly property bool modalActive: openDialog.visible || saveDialog.visible || discard.visible
        || exportWarning.visible || removeDialog.visible || rangeDialog.visible || moveDialog.visible
    readonly property bool shortcutReady: !host.busy && !modalActive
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
        sequence: "PageDown"
        enabled: root.shortcutReady && root.host.index + 1 < root.host.count
            && !searchField.activeFocus && !pageJump.activeFocus
        onActivated: root.host.select(root.host.index + 1)
    }
    Shortcut {
        sequence: "PageUp"
        enabled: root.shortcutReady && root.host.index > 0
            && !searchField.activeFocus && !pageJump.activeFocus
        onActivated: root.host.select(root.host.index - 1)
    }

    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: root.shortcutReady && root.host.canUndo && !searchField.activeFocus && !pageJump.activeFocus
        onActivated: root.host.undo()
    }
    Shortcut {
        sequences: [StandardKey.Redo]
        enabled: root.shortcutReady && root.host.canRedo && !searchField.activeFocus && !pageJump.activeFocus
        onActivated: root.host.redo()
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "pdfOpen"
                text: qsTr("PDF 열기")
                enabled: !root.host.busy
                onClicked: root.openDocument(false)
            }
            MallowLabel {
                theme: root.theme
                heading: true
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                maximumLineCount: 1
                elide: Text.ElideMiddle
                text: root.host.title + (root.host.dirty ? " *" : "")
            }
            MallowButton {
                theme: root.theme
                objectName: "pdfOrganize"
                text: qsTr("페이지 편집")
                checkable: true
                checked: root.organize
                enabled: root.host.count > 0
                onClicked: root.organize = checked
            }
        }

        RowLayout {
            Layout.fillWidth: true
            MallowField {
                id: searchField
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                placeholderText: qsTr("문서 검색")
                Accessible.name: qsTr("문서 검색")
                maximumLength: 128
                enabled: root.host.count > 0 && !root.host.busy
                onAccepted: root.host.search(text)
            }
            MallowButton {
                theme: root.theme
                text: qsTr("찾기")
                enabled: root.host.count > 0 && !root.host.busy
                onClicked: root.host.search(searchField.text)
            }
            MallowButton {
                theme: root.theme
                text: "‹"
                Accessible.name: qsTr("이전 검색 결과")
                enabled: root.host.matchCount > 0 && !root.host.busy
                onClicked: root.host.nextMatch(-1)
            }
            MallowButton {
                theme: root.theme
                text: "›"
                Accessible.name: qsTr("다음 검색 결과")
                enabled: root.host.matchCount > 0 && !root.host.busy
                onClicked: root.host.nextMatch(1)
            }
        }

        GridLayout {
            columns: root.wide ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            rowSpacing: 8
            columnSpacing: 8

            ListView {
                id: thumbnailList
                objectName: "pdfPages"
                Layout.preferredWidth: root.wide ? 156 : -1
                Layout.preferredHeight: root.wide ? -1 : 104
                Layout.fillHeight: root.wide
                Layout.fillWidth: !root.wide
                orientation: root.wide ? ListView.Vertical : ListView.Horizontal
                visible: root.host.count > 0
                model: root.host.pages
                currentIndex: root.host.index
                clip: true
                spacing: 6
                onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
                onCountChanged: if (root.host.index >= 0) positionViewAtIndex(root.host.index, ListView.Contain)
                delegate: MallowButton {
                    id: thumb
                    required property int index
                    required property var modelData
                    theme: root.theme
                    width: root.wide ? thumbnailList.width : 100
                    height: root.wide ? 142 : 100
                    padding: 6
                    text: (index + 1).toString()
                    checked: index === root.host.index
                    Accessible.name: qsTr("페이지 ") + (index + 1) + " · " + modelData.name + " · " + modelData.sourcePage
                    enabled: !root.host.busy
                    contentItem: ColumnLayout {
                        spacing: 3
                        Image {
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
                Layout.minimumHeight: 120
                color: root.theme.view
                radius: root.theme.radius
                clip: true
                Flickable {
                    id: canvas
                    anchors.fill: parent
                    anchors.margins: 12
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
                        cancelFlick()
                        const x = samePage ? root.pageAxis(paintedPageWidth, appliedWidth, contentX, size[0], width)
                                           : Math.max(0, (size[0] - width) / 2)
                        const y = samePage ? root.pageAxis(paintedPageHeight, appliedHeight, contentY, size[1], height) : 0
                        appliedUrl = url
                        appliedWidth = width
                        appliedHeight = height
                        paintedPageWidth = size[0]
                        paintedPageHeight = size[1]
                        contentWidth = Math.max(width, size[0])
                        contentHeight = Math.max(height, size[1])
                        contentX = x
                        contentY = y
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
                MallowLabel {
                    theme: root.theme
                    anchors.centerIn: parent
                    width: parent.width - 24
                    horizontalAlignment: Text.AlignHCenter
                    text: root.host.status
                    visible: root.host.count === 0
                }
            }
        }

        GridLayout {
            columns: root.width >= 600 ? 6 : 3
            rowSpacing: 6
            columnSpacing: 6
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "‹"
                Accessible.name: qsTr("이전 페이지")
                enabled: root.host.index > 0 && !root.host.busy
                onClicked: root.host.select(root.host.index - 1)
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                MallowField {
                    id: pageJump
                    objectName: "pdfPageJump"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: 48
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
                Accessible.name: qsTr("다음 페이지")
                enabled: root.host.index + 1 < root.host.count && !root.host.busy
                onClicked: root.host.select(root.host.index + 1)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "−"
                Accessible.name: qsTr("축소")
                enabled: root.zoom > 1
                onClicked: root.zoom = Math.max(1, root.zoom - 0.5)
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: Math.round(root.zoom * 100) + "%"
                Accessible.name: qsTr("화면 맞춤")
                onClicked: root.zoom = 1
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: "+"
                Accessible.name: qsTr("확대")
                enabled: root.zoom < 3
                onClicked: root.zoom = Math.min(3, root.zoom + 0.5)
            }
        }

        ScrollView {
            id: organizeScroll
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(organizeTools.implicitHeight, root.wide ? 120 : 110)
            contentWidth: availableWidth
            clip: true
            visible: root.organize && root.host.count > 0
            PdfTools {
                id: organizeTools
                width: organizeScroll.availableWidth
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
            Layout.fillWidth: true
            MallowLabel {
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
                primary: true
                text: qsTr("복사본 저장")
                enabled: root.host.count > 0 && !root.host.busy
                onClicked: root.saveDocument(false)
            }
        }
    }
}
