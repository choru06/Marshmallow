import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 리더")
    width: 1060
    height: 760
    minimumHeight: 540
    readonly property bool wide: width >= 800
    readonly property var feeds: host.readerFeeds
    property string feed: ""
    property string mode: "all"
    property bool bodySearch: false
    property bool oldest: false
    property bool focusReading: false
    readonly property bool readerDialogVisible: addDialog.visible || removeDialog.visible
        || originalDialog.visible || refreshAllDialog.visible || opmlDialog.visible
        || importDialog.visible || exportDialog.visible || markDialog.visible
    readonly property bool queryPending: search.inputMethodComposing || debounce.running
    property int readingSize: 18
    readonly property int unreadTotal: feeds.reduce((sum, f) => sum + f.unread, 0)
    property string selectedId: ""
    property var rows: []
    property int pageOffset: 0
    property int pageTotal: 0
    property int pageSize: 100
    property bool pageError: false
    // The last successful observation and a failed request have separate ownership.
    property string pageScope: ""
    property var failedPage: null
    property var article: ({})
    property string pendingFeed: ""
    property string pendingArticle: ""
    property string pendingLink: ""

    function toggleFocusReading() {
        if (focusReading) {
            focusReading = false
            return
        }
        if (queryPending || pageError || !rows.length) return
        if (!selectedId) select(rows[0].id)
        focusReading = !!selectedId
    }
    readonly property var navigation: articleNavigation(rows, selectedId, pageOffset, pageTotal,
        queryPending || pageError || readerDialogVisible)
    function articleNavigation(rows, selected, offset, total, blocked) {
        const index = rows.findIndex(row => row.id === selected)
        const ready = !blocked && rows.length > 0
        return {position:index < 0 ? 0 : offset + index + 1,
            previous:ready && (index < 0 || index > 0 || offset > 0),
            next:ready && (index < 0 || index + 1 < rows.length || offset + rows.length < total)}
    }

    function feedApprovalKey(values) {
        return JSON.stringify(values.map(value => value.id).sort())
    }
    function requestRefresh() {
        if (!host.readerAvailable || host.readerBusy || readerDialogVisible) return false
        if (feed) return host.refreshReader(feed)
        if (!feeds.length) return false
        refreshAllDialog.approvedIds = feeds.map(value => value.id).sort()
        refreshAllDialog.approvedNames = feeds.map(value => value.title)
        refreshAllDialog.open()
        return true
    }
    function refreshApprovalCurrent() {
        const ids = refreshAllDialog.approvedIds
        return host.readerAvailable && !host.readerBusy && !feed && ids.length > 0
            && JSON.stringify(ids) === feedApprovalKey(feeds)
    }
    function confirmRefreshAll() {
        const valid = refreshApprovalCurrent()
        const ids = refreshAllDialog.approvedIds
        refreshAllDialog.approvedIds = []
        if (!valid) return false
        return host.refreshAllReader(ids)
    }
    function clearOriginalApproval() {
        pendingArticle = ""
        pendingLink = ""
    }
    function requestOriginal() {
        if (queryPending || pageError || readerDialogVisible || !selectedId
                || article.id !== selectedId || !article.link) return false
        pendingArticle = selectedId
        pendingLink = article.link
        originalDialog.open()
        return true
    }
    function originalApprovalCurrent() {
        return !queryPending && !pageError && !!pendingArticle && !!pendingLink
            && selectedId === pendingArticle && article.id === pendingArticle
            && article.link === pendingLink
    }
    function confirmOriginal() {
        const valid = originalApprovalCurrent()
        const id = pendingArticle
        const link = pendingLink
        clearOriginalApproval()
        return valid && host.openReaderOriginal(id, link)
    }
    function refresh(edgeDirection, requestedOffset) {
        if (feed && !feeds.some(f => f.id === feed)) {
            feed = ""
            requestedOffset = 0
        }
        const scope = JSON.stringify([feed, mode, search.text, bodySearch, oldest])
        const retry = requestedOffset === undefined && failedPage && failedPage.scope === scope
            ? failedPage : null
        const target = requestedOffset !== undefined ? requestedOffset
            : retry ? retry.offset : pageOffset
        const direction = retry ? retry.direction : edgeDirection
        const page = host.readerPage(feed, mode, search.text, bodySearch, oldest, target)
        if (!page.ok) {
            failedPage = {scope:scope, offset:target, direction:direction}
            pageError = true
            // Never label rows from a different query as its results.
            // In the same scope, keep the previously observed article readable.
            if (pageScope !== scope) {
                rows = []
                pageOffset = target
                pageTotal = 0
                pageSize = page.pageSize
                pageScope = ""
                select("")
                if (focusReading) focusReading = false
            }
            return false
        }
        failedPage = null
        pageScope = scope
        rows = page.rows
        pageOffset = page.offset
        pageTotal = page.total
        pageSize = page.pageSize
        const edge = direction === -1 ? rows.length - 1 : direction === 1 ? 0 : -1
        const retained = rows.some(row => row.id === selectedId) ? selectedId : ""
        // Select the new edge before deciding whether focused reading survives.
        select(edge >= 0 && edge < rows.length ? rows[edge].id : retained)
        if (focusReading && !selectedId) focusReading = false
        pageError = false
        if (requestedOffset !== undefined || retry) {
            list.positionViewAtBeginning()
            if (edge >= 0 && selectedId) {
                const index = rows.findIndex(row => row.id === selectedId)
                if (index >= 0) list.positionViewAtIndex(index, ListView.Contain)
            }
        }
        return true
    }
    function resetPage() {
        if (search.inputMethodComposing) return
        debounce.stop()
        refresh(0, 0)
    }
    function select(id) {
        article = id ? host.readerDetail(id) : ({})
        selectedId = article.id || ""
    }
    function movePage(delta, selectEdge) {
        if (queryPending || pageError) return
        const target = pageOffset + delta * pageSize
        if (target < 0 || target >= pageTotal) return
        refresh(selectEdge ? delta : 0, target)
    }
    function stepArticle(delta) {
        if (delta !== -1 && delta !== 1) return
        if (delta < 0 ? !navigation.previous : !navigation.next) return
        const current = rows.findIndex(r => r.id === selectedId)
        const index = current < 0 ? (delta < 0 ? rows.length - 1 : 0) : current + delta
        if (index < 0 || index >= rows.length) {
            movePage(delta, true)
            return
        }
        select(rows[index].id)
        list.positionViewAtIndex(index, ListView.Contain)
    }
    function readBatchScope(acrossPages) {
        return JSON.stringify([feed, mode, search.text, bodySearch, oldest, acrossPages ? null : pageOffset])
    }
    function requestMarkUnread(acrossPages) {
        if (queryPending || pageError || readerDialogVisible) return
        const selection = acrossPages ? host.readerMatchingUnread(feed, mode, search.text, bodySearch, oldest)
            : {ok: true, ids: rows.filter(row => row.unread).map(row => row.id), limited: false}
        if (!selection.ok || !selection.ids.length) return
        markDialog.acrossPages = acrossPages
        markDialog.scope = readBatchScope(acrossPages)
        markDialog.ids = selection.ids
        markDialog.limited = selection.limited
        markDialog.open()
    }
    Component.onCompleted: refresh()
    onActiveChanged: if (active) host.reloadReader()
    Connections {
        target: root.host
        // The search timer will load the first page for the pending query.
        function onReaderChanged() { if (!root.queryPending) root.refresh() }
        function onReaderFetched(id) {
            root.feed = id
            root.mode = "all"
            search.clear()
            root.resetPage()
        }
    }
    Timer { id: debounce; interval: 120; onTriggered: root.resetPage() }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !root.readerDialogVisible
        onActivated: { root.focusReading = false; search.forceActiveFocus() }
    }
    Shortcut {
        sequence: "F5"
        enabled: root.feeds.length > 0 && !root.host.readerBusy && !root.readerDialogVisible
        onActivated: root.requestRefresh()
    }
    Shortcut {
        sequence: "Alt+Left"
        autoRepeat: false
        enabled: root.navigation.previous
        onActivated: root.stepArticle(-1)
    }
    Shortcut {
        sequence: "Alt+Right"
        autoRepeat: false
        enabled: root.navigation.next
        onActivated: root.stepArticle(1)
    }
    component ReaderMessageDialog: MallowConfirmDialog {
        // Size the dialog directly from its items when the confirmation message changes.
        implicitHeight: contentItem.implicitHeight + header.implicitHeight + footer.implicitHeight
            + 2 * (padding + spacing)
    }

    ReaderMessageDialog {
        id: markDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        property bool acrossPages: false
        property string scope: ""
        property var ids: []
        property bool limited: false
        readonly property string currentScope: root.queryPending || root.pageError ? "" : root.readBatchScope(acrossPages)
        onCurrentScopeChanged: if (presentationRequested && scope && currentScope !== scope) reject()
        title: acrossPages ? qsTr("검색 결과 읽음 처리") : qsTr("표시된 기사 읽음 처리")
        message: acrossPages
            ? qsTr("현재 조건에 맞는 읽지 않은 기사 %1개를 읽음으로 변경합니다. 즐겨찾기는 유지됩니다.").arg(ids.length)
                + (limited ? "\n" + qsTr("현재 정렬 순서에서 처음 %1개만 선택했습니다.").arg(ids.length) : "")
            : qsTr("현재 페이지의 읽지 않은 기사 %1개를 읽음으로 변경합니다. 다른 페이지의 기사와 즐겨찾기는 유지됩니다.").arg(ids.length)
        confirmationText: qsTr("읽음 처리")
        onAccepted: {
            if (!scope || currentScope !== scope) return
            // The write reloads the page synchronously and may change its offset.
            const approvedIds = ids
            scope = ""
            root.host.markReaderBatch(approvedIds)
        }
        onClosed: {
            ids = []
            scope = ""
        }
    }
    NativeDialogs.FileDialog {
        id: importDialog
        title: qsTr("구독 목록 가져오기 · 네트워크 요청 없음")
        nameFilters: [qsTr("OPML (*.opml *.xml)")]
        onAccepted: root.host.importReaderOpml(selectedFile)
    }
    NativeDialogs.FileDialog {
        id: exportDialog
        title: qsTr("새 OPML 파일 저장")
        fileMode: NativeDialogs.FileDialog.SaveFile
        defaultSuffix: "opml"
        nameFilters: [qsTr("OPML (*.opml)")]
        onAccepted: root.host.exportReaderOpml(selectedFile)
    }
    ReaderMessageDialog {
        id: refreshAllDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        objectName: "readerRefreshAllDialog"
        property var approvedIds: []
        property var approvedNames: []
        title: qsTr("모든 구독 갱신")
        message: root.refreshApprovalCurrent()
            ? qsTr("%1개 피드의 서버에 순차적으로 요청합니다. 각 서버에 IP 주소가 노출될 수 있습니다. 진행 중 나머지 요청을 중단할 수 있습니다.").arg(approvedIds.length)
                + "\n\n" + approvedNames.join("\n")
            : qsTr("구독 목록 또는 작업 상태가 변경되었습니다. 취소하고 다시 확인하세요.")
        confirmationText: qsTr("갱신")
        confirmationEnabled: root.refreshApprovalCurrent()
        onAccepted: root.confirmRefreshAll()
        onRejected: approvedIds = []
    }
    MallowConfirmDialog {
        id: opmlDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        title: qsTr("구독 목록 관리")
        confirmationVisible: false
        cancelText: qsTr("닫기")
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("OPML 가져오기는 구독 주소만 추가하며 네트워크 요청을 하지 않습니다. 내보내기는 구독 URL과 이름만 저장하며 읽음 상태 및 즐겨찾기를 포함하지 않습니다. URL에 포함된 비공개 값도 저장될 수 있습니다.")
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("OPML 가져오기")
                objectName: "readerImportOpml"
                onClicked: { opmlDialog.close(); importDialog.open() }
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("OPML 내보내기")
                objectName: "readerExportOpml"
                enabled: root.feeds.length > 0
                onClicked: { opmlDialog.close(); exportDialog.open() }
            }
        }
    }
    MallowConfirmDialog {
        id: addDialog
        readonly property bool canSubscribe: !feedUrl.inputMethodComposing
            && !!feedUrl.text.trim() && !root.host.readerBusy

        function confirmSubscription() {
            if (presentationRequested && canSubscribe)
                accept()
        }
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(480, parent.width-24)
        title: qsTr("RSS · Atom 구독")
        confirmationText: qsTr("가져오기")
        contentItem: ColumnLayout {
            spacing: 6
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("공개 HTTPS 피드 주소를 입력하세요. 해당 서버에 요청을 보내며 자동 갱신하지 않습니다.")
            }
            MallowField {
                id: feedUrl
                onAccepted: addDialog.confirmSubscription()
                theme: root.theme
                objectName: "readerFeedUrl"
                Layout.fillWidth: true
                maximumLength: 2048
                placeholderText: "https://example.org/feed.xml"
                Accessible.name: qsTr("피드 주소")
            }
        }
        footer: Item {
            enabled: addDialog.presentationRequested
            implicitHeight: subscribeActions.implicitHeight + 24
            GridLayout {
                id: subscribeActions
                anchors.fill: parent
                anchors.margins: 12
                columnSpacing: 8
                rowSpacing: 8
                columns: width >= cancelSubscribe.implicitWidth + confirmSubscribe.implicitWidth + columnSpacing ? 2 : 1
                MallowButton {
                    id: cancelSubscribe
                    objectName: "readerCancelSubscription"
                    theme: root.theme
                    text: addDialog.cancelText
                    Layout.fillWidth: true
                    onClicked: addDialog.reject()
                }
                MallowButton {
                    id: confirmSubscribe
                    objectName: "readerConfirmSubscription"
                    theme: root.theme
                    text: addDialog.confirmationText
                    primary: true
                    enabled: addDialog.canSubscribe
                    Layout.fillWidth: true
                    onClicked: addDialog.confirmSubscription()
                }
            }
        }
        onOpened: feedUrl.forceActiveFocus()
        onAccepted: if (canSubscribe) root.host.subscribeReader(feedUrl.text)
        onClosed: feedUrl.clear()
    }
    ReaderMessageDialog {
        id: removeDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        title: qsTr("구독 제거")
        message: qsTr("선택한 피드의 저장된 기사와 즐겨찾기를 모두 제거합니다.")
        confirmationText: qsTr("제거")
        onAccepted: if (root.pendingFeed === root.feed && root.host.removeReaderFeed(root.pendingFeed)) {
            root.feed = ""
            root.select("")
            root.resetPage()
        }
    }
    ReaderMessageDialog {
        id: originalDialog
        objectName: "readerOriginalDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(500, parent.width-24)
        title: qsTr("외부 브라우저에서 열기")
        message: root.originalApprovalCurrent()
            ? qsTr("이 주소를 외부 브라우저에 전달합니다.\n%1").arg(root.pendingLink)
            : qsTr("기사가 변경되었습니다. 취소하고 다시 확인하세요.")
        confirmationText: qsTr("열기")
        confirmationEnabled: root.originalApprovalCurrent()
        onAccepted: root.confirmOriginal()
        onRejected: root.clearOriginalApproval()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("리더")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
            }
            MallowButton {
                theme: root.theme
                objectName: "readerSubscribe"
                text: qsTr("구독")
                primary: true
                enabled: root.host.readerAvailable && !root.host.readerBusy
                onClicked: addDialog.open()
            }
            MallowButton {
                theme: root.theme
                objectName: "readerRefresh"
                text: root.host.readerBatch ? qsTr("중단") : root.feed ? qsTr("갱신") : qsTr("전체 갱신")
                enabled: root.host.readerBatch ? root.host.readerBatchCanStop : root.feeds.length > 0 && !root.host.readerBusy
                onClicked: root.host.readerBatch ? root.host.stopReaderBatch() : root.requestRefresh()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            ComboBox {
                id: feedSelector
                objectName: "readerFeedSelector"
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.minimumHeight: root.theme.target
                model: [{id:"",title:qsTr("모든 구독") + " · " + root.unreadTotal}].concat(root.feeds.map(f => ({id:f.id,title:f.title + " · " + f.unread})))
                textRole: "title"
                valueRole: "id"
                // OPML titles are literal, untrusted text. Keep both the
                // closed selector and its popup out of rich-text parsing.
                contentItem: Text {
                    objectName: "readerFeedLabel"
                    text: feedSelector.displayText
                    textFormat: Text.PlainText
                    font: feedSelector.font
                    color: feedSelector.palette.buttonText
                    verticalAlignment: Text.AlignVCenter
                    maximumLineCount: 1
                    elide: Text.ElideRight
                }
                delegate: ItemDelegate {
                    id: feedOption
                    required property int index
                    required property var modelData
                    width: feedSelector.width
                    height: Math.max(root.theme.target, implicitHeight)
                    text: modelData.title
                    font: feedSelector.font
                    highlighted: feedSelector.highlightedIndex === index
                    Accessible.name: text
                    contentItem: Text {
                        objectName: "readerFeedOptionLabel" + feedOption.index
                        text: feedOption.text
                        textFormat: Text.PlainText
                        font: feedOption.font
                        color: feedOption.highlighted ? feedOption.palette.highlightedText : feedOption.palette.text
                        verticalAlignment: Text.AlignVCenter
                        maximumLineCount: 1
                        elide: Text.ElideRight
                    }
                }
                currentIndex: Math.max(0, root.feeds.findIndex(f => f.id === root.feed) + 1)
                Accessible.name: qsTr("구독 선택")
                enabled: !root.host.readerBusy
                onActivated: index => {
                    root.feed = index > 0 ? root.feeds[index-1].id : ""
                    root.resetPage()
                }
            }
            MallowButton {
                theme: root.theme
                text: qsTr("목록")
                objectName: "readerOpml"
                Accessible.name: qsTr("구독 목록 관리")
                enabled: root.host.readerAvailable && !root.host.readerBusy
                onClicked: opmlDialog.open()
            }
            MallowButton {
                theme: root.theme
                objectName: "readerRemoveFeed"
                text: "×"
                Accessible.name: qsTr("선택한 구독 제거")
                enabled: !!root.feed && !root.host.readerBusy
                onClicked: { root.pendingFeed = root.feed; removeDialog.open() }
            }
        }
        MallowField {
            id: search
            visible: !root.focusReading
            theme: root.theme
            objectName: "readerSearch"
            Layout.fillWidth: true
            maximumLength: 120
            placeholderText: root.bodySearch ? qsTr("제목 및 본문 검색") : qsTr("기사 제목 검색")
            Accessible.name: placeholderText
            onTextChanged: if (!inputMethodComposing) debounce.restart()
            onInputMethodComposingChanged: if (!inputMethodComposing) debounce.restart()
        }
        RowLayout {
            Layout.fillWidth: true
            Repeater {
                model: [{id:"all",label:qsTr("전체")},{id:"unread",label:qsTr("읽지 않음")},{id:"starred",label:qsTr("즐겨찾기")}]
                MallowButton {
                    required property var modelData
                    theme: root.theme
                    objectName: "readerFilter_" + modelData.id
                    Layout.fillWidth: true
                    Layout.preferredWidth: 48
                    primary: root.mode === modelData.id
                    text: modelData.label
                    onClicked: { root.mode = modelData.id; root.resetPage() }
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: root.wide ? 5 : 2
            MallowButton { theme: root.theme; text: qsTr("본문 검색"); primary: root.bodySearch; Layout.fillWidth: true; visible: !root.focusReading; onClicked: { root.bodySearch = !root.bodySearch; root.resetPage() } }
            MallowButton { theme: root.theme; text: root.oldest ? qsTr("오래 수집된 순") : qsTr("최근 수집 순"); Layout.fillWidth: true; visible: !root.focusReading; onClicked: { root.oldest = !root.oldest; root.resetPage() } }
            MallowButton {
                objectName: "readerMarkPage"
                theme: root.theme; text: qsTr("페이지 읽음"); Layout.fillWidth: true; visible: !root.focusReading
                enabled: !root.queryPending && !root.pageError && root.rows.some(r => r.unread)
                onClicked: root.requestMarkUnread(false)
            }
            MallowButton {
                objectName: "readerMarkMatching"
                theme: root.theme; text: qsTr("검색 결과 읽음"); Layout.fillWidth: true; visible: !root.focusReading
                enabled: !root.queryPending && !root.pageError && root.pageTotal > 0 && root.unreadTotal > 0
                onClicked: root.requestMarkUnread(true)
            }
            MallowButton {
                theme: root.theme
                id: focusToggle
                objectName: "readerFocusReading"
                text: root.focusReading ? qsTr("목록 표시") : qsTr("집중 읽기")
                Layout.fillWidth: true
                enabled: root.focusReading || (!root.queryPending && !root.pageError && root.rows.length > 0)
                onClicked: root.toggleFocusReading()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: root.pageError ? (root.rows.length ? qsTr("기사 목록 읽기 실패 · 이전 화면 유지") : qsTr("기사 목록을 읽지 못했습니다."))
                    : root.host.readerStatus || qsTr("%1개 기사").arg(root.pageTotal)
                maximumLineCount: 2
                elide: Text.ElideRight
                objectName: "readerStatus"
                Accessible.role: root.pageError ? Accessible.AlertMessage : Accessible.StaticText
            }
            MallowButton {
                theme: root.theme
                objectName: "readerRetryPage"
                text: qsTr("다시 읽기")
                Accessible.name: qsTr("저장된 기사 목록 다시 읽기")
                visible: root.pageError || root.host.readerRefreshRequired
                enabled: root.host.readerAvailable && !root.queryPending
                onClicked: {
                    // reloadReader emits readerChanged, which refreshes the page.
                    const ready = root.host.readerRefreshRequired
                        ? root.host.reloadReader() && !root.pageError : root.refresh()
                    if (ready) {
                        if (focusToggle.enabled) focusToggle.forceActiveFocus()
                        else search.forceActiveFocus()
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !root.focusReading && root.pageTotal > root.pageSize
            MallowButton {
                theme: root.theme
                objectName: "readerPreviousPage"
                text: "‹"
                Accessible.name: qsTr("이전 기사 페이지")
                enabled: root.pageOffset > 0 && !root.pageError && !root.queryPending
                onClicked: root.movePage(-1, false)
            }
            MallowLabel {
                theme: root.theme
                objectName: "readerPageRange"
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: qsTr("%1–%2 / %3").arg(root.pageOffset + 1).arg(root.pageOffset + root.rows.length).arg(root.pageTotal)
            }
            MallowButton {
                theme: root.theme
                objectName: "readerNextPage"
                text: "›"
                Accessible.name: qsTr("다음 기사 페이지")
                enabled: root.pageOffset + root.pageSize < root.pageTotal && !root.pageError && !root.queryPending
                onClicked: root.movePage(1, false)
            }
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide && !root.focusReading ? 2 : 1
            columnSpacing: 8
            rowSpacing: 6
            ListView {
                id: list
                visible: !root.focusReading
                objectName: "readerRows"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 390 : -1
                Layout.preferredHeight: root.wide ? -1 : 150
                Layout.minimumHeight: 96
                clip: true
                spacing: 4
                model: root.rows
                reuseItems: true
                ScrollBar.vertical: ScrollBar {}
                delegate: MallowButton {
                    required property var modelData
                    required property int index
                    theme: root.theme
                    objectName: "readerRow" + index
                    width: list.width
                    height: Math.max(56, implicitHeight)
                    primary: root.selectedId === modelData.id
                    text: (modelData.starred ? "★ " : "") + (modelData.unread ? "● " : "") + modelData.title
                    Accessible.name: (modelData.unread ? qsTr("읽지 않은 기사") : qsTr("읽은 기사")) + " · " + modelData.title
                    enabled: !root.pageError && !root.queryPending
                    onClicked: if (!root.pageError && !root.queryPending) root.select(modelData.id)
                }
            }
            ReaderArticle {
                theme: root.theme
                article: root.article
                actionsEnabled: !root.pageError
                readingSize: root.readingSize
                canPrevious: root.navigation.previous
                canNext: root.navigation.next
                position: root.navigation.position
                total: root.pageTotal
                onSizeRequested: value => root.readingSize = value
                onPrevious: root.stepArticle(-1)
                onNext: root.stepArticle(1)
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 630 : -1
                Layout.minimumHeight: 150
                onMarkRead: unread => { if (!root.pageError) root.host.flagReader(root.selectedId, "unread", unread) }
                onStar: starred => { if (!root.pageError) root.host.flagReader(root.selectedId, "starred", starred) }
                onOriginal: root.requestOriginal()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            font.pixelSize: root.theme.caption
            text: qsTr("피드 본문만 일반 텍스트로 표시 · 원문 자동 요청 없음")
        }
    }
}
