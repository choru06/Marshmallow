// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "RecentFileView.js" as FileView
import "RecentOpenLogic.js" as RecentOpen
import "ListSync.js" as ListSync
import "FavoriteFolderLogic.js" as Folders

Group {
    id: card
    property bool requested: false
    property var recentRows: []
    property string selectedFolder: ""
    property string selectedExtension: ""
    property string sortMode: "recent"
    property bool compact: false
    property string expandedId: ""
    property string propertiesId: ""
    property var fileProperties: null
    property string previewId: ""
    property var previewValue: null
    property string previewError: ""
    property string revealId: ""
    property var openIntent: null
    readonly property bool openPresentation: requested && visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    onOpenPresentationChanged: if (!openPresentation) openIntent = null
    function targetIntent(id, kind) {
        if (!openPresentation || !["file","folder","name","path"].includes(kind)
                || !FileView.retainPropertiesId(shownRows,id,compact,expandedId)) return null;
        const row = shownRows.find(item => item.id === id);
        if (!row || (kind === "file" && !row.canOpen)) return null;
        return {id:id, kind:kind, name:row.name, folder:row.folder,
            canOpen:row.canOpen, generation:generation};
    }
    function validTarget(expected) {
        if (!expected) return false;
        const live = targetIntent(expected.id,expected.kind);
        return !!live && live.generation === expected.generation
            && live.name === expected.name && live.folder === expected.folder
            && (expected.kind !== "file" || live.canOpen === expected.canOpen);
    }
    function retainOpen() {
        if (openIntent && !validTarget(openIntent)) openIntent = null;
    }
    readonly property var sortChoices: [
        {id: "recent", label: "최근 사용순"},
        {id: "name", label: "파일명순"},
        {id: "folder", label: "폴더순"},
        {id: "size-desc", label: "큰 파일순"},
        {id: "size-asc", label: "작은 파일순"},
        {id: "modified-desc", label: "최근 수정순"},
        {id: "modified-asc", label: "오래된 수정순"}
    ]
    readonly property bool metadataMode: FileView.metadataSort(sortMode)
    readonly property var folderChoices: FileView.folderChoices(recentRows, selectedFolder)
    readonly property var extensionChoices: FileView.extensionChoices(recentRows, selectedExtension)
    readonly property bool searching: search.text.trim().length > 0 || selectedFolder.length > 0 || selectedExtension.length > 0
    readonly property var shownRows: FileView.visibleRows(recentRows, search.text, selectedFolder, sortMode, selectedExtension)
    ListModel { id: fileRows }
    function syncRows() {
        if (!fileRows || !Array.isArray(shownRows)) return;
        const values = Object.create(null);
        const keys = [];
        for (const row of shownRows) {
            keys.push(row.id);
            const hasMetadata = FileView.validProperties(row, row.id);
            values[row.id] = {recordName: row.name, recordFolder: row.folder,
                recordCanOpen: row.canOpen, recordSizeBytes: hasMetadata ? row.sizeBytes : "",
                recordModifiedMs: hasMetadata ? row.modifiedMs : 0};
        }
        ListSync.syncKeyed(fileRows, "recordId", keys, values);
    }
    Component.onCompleted: syncRows()
    onShownRowsChanged: {
        expandedId = FileView.retainedExpandedId(shownRows, expandedId);
        retainProperties();
        retainPreview();
        retainReveal();
        retainOpen();
        syncRows();
    }
    onExpandedIdChanged: {
        retainProperties();
        retainPreview();
        retainReveal();
        retainOpen();
    }
    onCompactChanged: {
        expandedId = "";
        clearProperties();
        clearPreview();
        revealId = "";
        openIntent = null;
    }
    property string message: ""
    property int generation: 0
    // Keep request ownership through terminal delivery, including the
    // synchronous running=false notification before BridgeProcess.finished.
    property var operation: null
    readonly property bool busy: operation !== null || request.running
    // The desktop opener accepts a URI; acceptance is not proof that a window opened.
    property var openUri: uri => Qt.openUrlExternally(uri)
    property var copyText: text => { Quickshell.clipboardText = text; }
    // The control center owns the existing validated favorite-folder writer.
    property var favoriteFolders: []
    property bool favoriteReady: false
    property var addFavoriteFolder: null
    function favoriteCandidate(id, expected) {
        return Folders.recentFolderCandidate(shownRows, id, expected, favoriteFolders);
    }
    function favoriteRecord(id, expected) {
        if (!requested || busy || !favoriteReady || typeof addFavoriteFolder !== "function") return false;
        const path = favoriteCandidate(id, expected);
        if (!path) return false;
        return addFavoriteFolder(path) === true;
    }

    function validRows(value) {
        return Array.isArray(value) && value.length <= 20
            && value.every(row => row && typeof row.id === "string" && /^[0-9a-f]{64}$/.test(row.id)
                && typeof row.name === "string" && row.name.length > 0 && row.name.length <= 4096
                && typeof row.folder === "string" && row.folder.startsWith("/") && row.folder.length <= 8192
                && typeof row.canOpen === "boolean")
            && new Set(value.map(row => row.id)).size === value.length;
    }
    function start(kind, args, recordId, intent) {
        if (!requested || busy) return false;
        const op = {kind, generation, recordId: recordId || "", intent: intent || null};
        operation = op;
        if (op.intent) openIntent = op.intent;
        message = "";
        if (requested && generation === op.generation
                && (!op.intent || (openIntent === op.intent && validTarget(op.intent)))
                && request.start(["python3", "-B", Quickshell.shellPath("recent_files.py")].concat(args))) return true;
        if (openIntent === op.intent) openIntent = null;
        operation = null;
        if (requested && generation !== op.generation) Qt.callLater(card.refresh);
        else if (requested) message = "요청을 시작하지 못했습니다. 다시 시도하세요.";
        return false;
    }
    function clearProperties() {
        propertiesId = "";
        fileProperties = null;
    }
    function retainProperties() {
        if (propertiesId && !FileView.retainPropertiesId(shownRows, propertiesId, compact, expandedId))
            clearProperties();
    }
    function inspect(id) {
        if (!requested || busy || !FileView.retainPropertiesId(shownRows, id, compact, expandedId)) return;
        clearProperties();
        propertiesId = id;
        if (!start("properties", ["properties", id], id)) clearProperties();
    }
    function previewRow(id) {
        if (!FileView.retainPropertiesId(shownRows, id, compact, expandedId)) return null;
        const row = shownRows.find(item => item.id === id);
        return FileView.previewKind(row) ? row : null;
    }
    function clearPreview() {
        previewId = "";
        previewValue = null;
        previewError = "";
    }
    function retainPreview() {
        if (previewId && !previewRow(previewId)) clearPreview();
    }
    function togglePreview(id) {
        if (!requested) return;
        if (previewId === id) {
            clearPreview();
            return;
        }
        if (busy || !previewRow(id)) return;
        clearPreview();
        previewId = id;
        if (!start("preview", ["preview", id], id)) clearPreview();
    }
    function changeSort(mode) {
        if (!requested || busy || sortMode === mode || !sortChoices.some(choice => choice.id === mode)) return;
        const reload = metadataMode !== FileView.metadataSort(mode);
        if (reload) {
            // Never present an ordinary snapshot as metadata-sorted or keep
            // metadata after returning to the ordinary list.
            clearProperties();
            clearPreview();
            recentRows = [];
        }
        sortMode = mode;
        if (reload) refresh();
    }
    function refresh() {
        if (!requested || busy) return;
        // Keep the old layout while reading, but never keep stale properties
        // or allow actions until the new snapshot has been validated.
        clearProperties();
        clearPreview();
        const command = metadataMode ? "list-properties" : "list";
        if (!start(command, [command])) recentRows = [];
    }
    function toggleDetails(id) {
        if (!requested || busy || !compact) return;
        expandedId = FileView.toggleExpandedId(shownRows, expandedId, id);
    }
    function select(id, kind, expected) {
        if (!openPresentation || busy || !["file", "folder"].includes(kind)) return false;
        const intent = expected === undefined ? targetIntent(id,kind) : expected;
        if (!validTarget(intent) || intent.id !== id || intent.kind !== kind) return false;
        return start("resolve", ["resolve", id, kind], id, intent);
    }
    function retainReveal() {
        if (revealId && !FileView.retainPropertiesId(shownRows, revealId, compact, expandedId))
            revealId = "";
    }
    function revealRecord(id) {
        if (!requested || busy || !FileView.retainPropertiesId(shownRows, id, compact, expandedId)) return;
        revealId = id;
        if (!start("reveal", ["reveal", id], id)) revealId = "";
    }
    function copyRecord(id, kind, expected) {
        if (!openPresentation || busy || !["name","path"].includes(kind)) return;
        const intent = expected === undefined ? targetIntent(id,kind) : expected;
        if (!validTarget(intent) || intent.id !== id || intent.kind !== kind) return;
        const row = shownRows.find(item => item.id === id);
        const value = FileView.copyValue(row, kind);
        if (value === null) return;
        copyText(value);
        message = kind === "name" ? "파일명을 복사했습니다." : "파일 경로를 복사했습니다.";
    }
    onRequestedChanged: {
        generation++;
        openIntent = null;
        revealId = "";
        clearProperties();
        clearPreview();
        recentRows = [];
        message = "";
        if (!requested) {
            selectedFolder = "";
            selectedExtension = "";
            sortMode = "recent";
            compact = false;
            expandedId = "";
            if (search) search.clear();
        }
        if (requested && !busy) refresh();
    }
    BridgeProcess {
        id: request
        objectName: "recentFilesRequest"
        timeoutMs: 5000
        onFinished: result => card.finishOperation(result)
    }
    function finishOperation(result) {
        const op = operation;
        if (!op) return;
        const {kind, generation, recordId, intent} = op;
        try {
            if (!card.requested) return;
            if (generation !== card.generation) {
                // Reopened while a previous read drained: issue a new read.
                Qt.callLater(card.refresh);
                return;
            }
            if (kind === "reveal") {
                if (!card.revealId || recordId !== card.revealId
                        || !FileView.retainPropertiesId(card.shownRows, recordId, card.compact, card.expandedId)) return;
                card.revealId = "";
                card.message = result.ok && result.value && result.value.id === recordId
                    && result.value.requested === true ? "파일 관리자에 선택 요청을 전달했습니다."
                    : result.message || "파일 선택 요청을 확인하지 못했습니다. 폴더 열기를 이용하세요.";
                return;
            }
            if (kind === "preview") {
                const row = card.previewRow(recordId);
                if (card.previewId !== recordId || !row) return;
                if (!result.ok || !FileView.validPreview(result.value, row)) {
                    card.previewValue = null;
                    card.previewError = result.message || "미리보기를 확인하지 못했습니다. 파일을 직접 여세요.";
                    return;
                }
                card.previewValue = result.value;
                return;
            }
            if (kind === "properties") {
                // A filter or disclosure change can invalidate the request even
                // if the same file becomes visible again before the reply.
                if (!card.propertiesId || recordId !== card.propertiesId
                        || !FileView.retainPropertiesId(card.shownRows, recordId, card.compact, card.expandedId)) return;
                if (!result.ok || !FileView.validProperties(result.value, recordId)) {
                    card.clearProperties();
                    card.message = result.message || "파일 속성을 확인하지 못했습니다. 다시 시도하세요.";
                    return;
                }
                card.fileProperties = result.value;
                return;
            }
            if (kind === "resolve" && (card.openIntent !== intent || !card.validTarget(intent))) return;
            if (!result.ok || !result.value) {
                if (kind === "list" || kind === "list-properties") card.recentRows = [];
                card.message = result.message || "최근 파일을 확인하지 못했습니다. 다시 시도하세요.";
                return;
            }
            if (kind === "list" || kind === "list-properties") {
                if ((kind === "list-properties") !== card.metadataMode) return;
                if (!card.validRows(result.value.rows)
                        || (card.metadataMode && !FileView.validMetadataRows(result.value.rows))) {
                    card.recentRows = [];
                    card.message = "최근 파일 기록을 확인하지 못했습니다.";
                    return;
                }
                card.recentRows = result.value.rows;
                card.message = card.recentRows.length ? "" : "표시할 최근 파일이 없습니다.";
            } else if (kind === "resolve") {
                const uri = result.value.uri;
                const path = intent.kind === "file" ? FileView.copyValue(intent, "path") : intent.folder;
                if (!RecentOpen.matches(path, uri) || !card.validTarget(intent)
                        || card.openIntent !== intent || !card.openUri(uri)) {
                    card.message = "파일을 열지 못했습니다. 다시 확인하세요.";
                    return;
                }
                card.message = "열기 요청을 전달했습니다.";
            }
        } finally {
            if (intent && card.openIntent === intent) card.openIntent = null;
            if (card.operation === op) card.operation = null;
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            text: "기존 앱의 최근 파일 기록만 표시합니다."
        }
        TouchButton {
            objectName: "recentFilesRefresh"
            theme: card.theme
            Layout.fillWidth: true
            text: card.busy ? "확인 중…" : "새로 고침"
            enabled: card.requested && !card.busy
            onClicked: card.refresh()
        }
        ToolLabel {
            objectName: "recentFilesMessage"
            theme: card.theme
            visible: card.message !== ""
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
        RowLayout {
            Layout.fillWidth: true
            visible: card.requested
            spacing: 6
            ToolField {
                id: search
                objectName: "recentFilesSearch"
                theme: card.theme
                label: "최근 파일 검색"
                placeholderText: "파일명·폴더명·초성"
                maximumLength: 160
                Keys.onEscapePressed: event => {
                    if (inputMethodComposing || !text.length) { event.accepted = false; return; }
                    clear();
                    event.accepted = true;
                }
                Keys.onDownPressed: event => {
                    if (inputMethodComposing || card.busy) { event.accepted = false; return; }
                    const row = fileRepeater.itemAt(0);
                    if (!row) { event.accepted = false; return; }
                    const target = card.compact ? row.disclosureControl
                        : row.fileControl.visible && row.fileControl.enabled ? row.fileControl : row.folderControl;
                    if (!target.enabled) { event.accepted = false; return; }
                    target.forceActiveFocus(Qt.TabFocusReason);
                    event.accepted = true;
                }
            }
            TouchButton {
                objectName: "recentFilesSearchClear"
                theme: card.theme
                Layout.preferredWidth: 48
                baseHeight: 48
                plain: true
                text: "×"
                label: "최근 파일 검색 지우기"
                visible: search.text.length > 0
                onClicked: {
                    search.forceActiveFocus(Qt.TabFocusReason);
                    search.clear();
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: card.width < 540 || card.theme.typeScale.control > 18 ? 1 : 3
            columnSpacing: 6
            rowSpacing: 6
            visible: card.requested
            ToolChoice {
                id: folderChoice
                objectName: "recentFilesFolderFilter"
                theme: card.theme
                label: "최근 파일 폴더 필터"
                Layout.preferredWidth: 1
                model: card.folderChoices
                currentIndex: card.folderChoices.findIndex(item => item.id === card.selectedFolder)
                onModelChanged: currentIndex = Qt.binding(() => card.folderChoices.findIndex(item => item.id === card.selectedFolder))
                onActivated: index => {
                    if (index >= 0 && index < card.folderChoices.length)
                        card.selectedFolder = card.folderChoices[index].id;
                    currentIndex = Qt.binding(() => card.folderChoices.findIndex(item => item.id === card.selectedFolder));
                }
            }
            ToolChoice {
                objectName: "recentFilesExtensionFilter"
                theme: card.theme
                label: "최근 파일 확장자 필터"
                Layout.preferredWidth: 1
                model: card.extensionChoices
                currentIndex: card.extensionChoices.findIndex(item => item.id === card.selectedExtension)
                onModelChanged: currentIndex = Qt.binding(() => card.extensionChoices.findIndex(item => item.id === card.selectedExtension))
                onActivated: index => {
                    if (index >= 0 && index < card.extensionChoices.length)
                        card.selectedExtension = card.extensionChoices[index].id;
                    currentIndex = Qt.binding(() => card.extensionChoices.findIndex(item => item.id === card.selectedExtension));
                }
            }
            ToolChoice {
                objectName: "recentFilesSort"
                theme: card.theme
                label: "최근 파일 정렬"
                Layout.preferredWidth: 1
                model: card.sortChoices
                enabled: !card.busy
                currentIndex: card.sortChoices.findIndex(item => item.id === card.sortMode)
                onActivated: index => {
                    if (index >= 0 && index < card.sortChoices.length)
                        card.changeSort(card.sortChoices[index].id);
                    currentIndex = Qt.binding(() => card.sortChoices.findIndex(item => item.id === card.sortMode));
                }
            }
        }
        TouchButton {
            objectName: "recentFilesViewToggle"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.requested
            text: card.compact ? "상세 보기" : "간결하게 보기"
            label: card.compact ? "모든 최근 파일 상세 보기" : "최근 파일 간결하게 보기"
            onClicked: card.compact = !card.compact
        }
        ToolLabel {
            objectName: "recentFilesSearchResult"
            theme: card.theme
            visible: card.requested && card.searching && !card.busy && card.recentRows.length > 0
            text: card.shownRows.length
                ? "검색 결과 " + card.shownRows.length + "개"
                : "일치하는 파일이 없습니다."
        }
        Repeater {
            id: fileRepeater
            model: fileRows
            ColumnLayout {
                id: entry
                required property string recordId
                required property string recordName
                required property string recordFolder
                required property bool recordCanOpen
                required property string recordSizeBytes
                required property double recordModifiedMs
                readonly property var record: ({id: recordId, name: recordName, folder: recordFolder,
                    canOpen: recordCanOpen, sizeBytes: recordSizeBytes, modifiedMs: recordModifiedMs})
                readonly property alias fileControl: openFile
                readonly property alias folderControl: openFolder
                readonly property alias disclosureControl: disclosure
                readonly property bool detailsVisible: !card.compact || card.expandedId === recordId
                Layout.fillWidth: true
                spacing: 4
                TouchButton {
                    id: disclosure
                    objectName: "recentDetails_" + entry.record.id
                    theme: card.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    visible: card.compact
                    enabled: !card.busy
                    accent: entry.detailsVisible
                    text: (entry.detailsVisible ? "▾ " : "▸ ") + entry.record.name
                    label: entry.record.name + (entry.detailsVisible ? " 상세 접기" : " 상세 펼치기")
                    Accessible.description: entry.record.folder
                    onClicked: card.toggleDetails(entry.record.id)
                }
                ToolLabel {
                    theme: card.theme
                    heading: true
                    visible: !card.compact
                    text: entry.record.name
                }
                ToolLabel {
                    theme: card.theme
                    visible: entry.detailsVisible
                    text: entry.record.folder
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    Accessible.name: entry.record.folder
                }
                ToolLabel {
                    objectName: "recentSortMetric_" + entry.record.id
                    theme: card.theme
                    visible: card.metadataMode && FileView.validProperties(entry.record, entry.record.id)
                    text: visible ? (card.sortMode.startsWith("size-")
                        ? "크기: " + FileView.formatSize(entry.record.sizeBytes)
                        : "수정 시각: " + Qt.formatDateTime(new Date(entry.record.modifiedMs), "yyyy-MM-dd hh:mm:ss")) : ""
                }
                GridLayout {
                    Layout.fillWidth: true
                    visible: entry.detailsVisible
                    columns: card.width < 320 || card.theme.typeScale.control > 18 ? 1 : 2
                    columnSpacing: 4
                    rowSpacing: 4
                    TouchButton {
                        id: openFile
                        objectName: "recentOpen_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        visible: entry.record.canOpen
                        enabled: !card.busy
                        text: "파일 열기"
                        label: entry.record.name + " 열기"
                        property var heldTarget: undefined
                        readonly property var liveTarget: card.targetIntent(entry.record.id, "file")
                        onLiveTargetChanged: if (heldTarget !== undefined && !card.validTarget(heldTarget)) heldTarget = null
                        onPressed: heldTarget = liveTarget
                        onCanceled: heldTarget = undefined
                        onClicked: {
                            const target = heldTarget === undefined ? liveTarget : heldTarget;
                            heldTarget = undefined;
                            card.select(entry.record.id, "file", target);
                        }
                    }
                    TouchButton {
                        id: openFolder
                        objectName: "recentFolder_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        text: "폴더 열기"
                        label: entry.record.name + "의 폴더 열기"
                        property var heldTarget: undefined
                        readonly property var liveTarget: card.targetIntent(entry.record.id, "folder")
                        onLiveTargetChanged: if (heldTarget !== undefined && !card.validTarget(heldTarget)) heldTarget = null
                        onPressed: heldTarget = liveTarget
                        onCanceled: heldTarget = undefined
                        onClicked: {
                            const target = heldTarget === undefined ? liveTarget : heldTarget;
                            heldTarget = undefined;
                            card.select(entry.record.id, "folder", target);
                        }
                    }
                    TouchButton {
                        objectName: "recentReveal_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        text: "파일 관리자에서 선택"
                        label: entry.record.name + " 파일 관리자에서 선택"
                        onClicked: card.revealRecord(entry.record.id)
                    }
                    TouchButton {
                        objectName: "recentFavoriteFolder_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        visible: typeof card.addFavoriteFolder === "function"
                        enabled: !card.busy && card.favoriteReady
                            && !!card.favoriteCandidate(entry.record.id, entry.record.folder)
                        text: card.favoriteFolders.includes(entry.record.folder) ? "등록됨" : "폴더 즐겨찾기"
                        label: entry.record.folder + (card.favoriteFolders.includes(entry.record.folder)
                            ? " 즐겨찾기 등록됨" : " 즐겨찾기에 추가")
                        disabledReason: card.favoriteFolders.includes(entry.record.folder) ? "이미 등록된 폴더"
                            : card.favoriteFolders.length >= Folders.limit ? "즐겨찾기 한도 도달"
                            : !card.favoriteReady ? "설정 저장 상태를 확인하세요." : ""
                        property var pressedTarget: null
                        onPressed: pressedTarget = {id:entry.record.id, folder:entry.record.folder}
                        onCanceled: pressedTarget = null
                        onClicked: {
                            const target = pressedTarget || {id:entry.record.id, folder:entry.record.folder};
                            pressedTarget = null;
                            card.favoriteRecord(target.id, target.folder);
                        }
                    }
                    TouchButton {
                        objectName: "recentCopyName_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy && FileView.copyValue(entry.record, "name") !== null
                        text: "파일명 복사"
                        label: entry.record.name + " 파일명 복사"
                        property var heldTarget: undefined
                        readonly property var liveTarget: card.targetIntent(entry.record.id, "name")
                        onLiveTargetChanged: if (heldTarget !== undefined && !card.validTarget(heldTarget)) heldTarget = null
                        onPressed: heldTarget = liveTarget
                        onCanceled: heldTarget = undefined
                        onClicked: {
                            const target = heldTarget === undefined ? liveTarget : heldTarget;
                            heldTarget = undefined;
                            card.copyRecord(entry.record.id, "name", target);
                        }
                    }
                    TouchButton {
                        objectName: "recentCopyPath_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy && FileView.copyValue(entry.record, "path") !== null
                        text: "경로 복사"
                        label: entry.record.name + " 전체 경로 복사"
                        property var heldTarget: undefined
                        readonly property var liveTarget: card.targetIntent(entry.record.id, "path")
                        onLiveTargetChanged: if (heldTarget !== undefined && !card.validTarget(heldTarget)) heldTarget = null
                        onPressed: heldTarget = liveTarget
                        onCanceled: heldTarget = undefined
                        onClicked: {
                            const target = heldTarget === undefined ? liveTarget : heldTarget;
                            heldTarget = undefined;
                            card.copyRecord(entry.record.id, "path", target);
                        }
                    }
                    TouchButton {
                        objectName: "recentPreview_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        visible: !!FileView.previewKind(entry.record)
                        enabled: !card.busy || card.previewId === entry.record.id
                        text: card.previewId === entry.record.id ? "미리보기 닫기" : "미리보기"
                        label: entry.record.name + " " + text
                        onClicked: card.togglePreview(entry.record.id)
                        Keys.onEscapePressed: event => {
                            if (card.previewId !== entry.record.id) { event.accepted = false; return; }
                            card.clearPreview();
                            event.accepted = true;
                        }
                    }
                    TouchButton {
                        objectName: "recentProperties_" + entry.record.id
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        text: card.propertiesId === entry.record.id && card.fileProperties ? "속성 다시 확인" : "속성 확인"
                        label: entry.record.name + " 파일 속성 확인"
                        onClicked: card.inspect(entry.record.id)
                    }
                }
                ColumnLayout {
                    id: previewPanel
                    Layout.fillWidth: true
                    visible: entry.detailsVisible && card.previewId === entry.record.id
                    readonly property var value: visible ? card.previewValue : null
                    spacing: 4
                    ToolLabel {
                        objectName: "recentPreviewStatus_" + entry.record.id
                        theme: card.theme
                        text: !previewPanel.visible ? "" : card.previewError || (!previewPanel.value ? "미리보는 중…"
                            : previewPanel.value.kind === "text" ? (previewPanel.value.truncated ? "파일 앞부분" : "텍스트 미리보기")
                            : previewPanel.value.kind === "pdf" ? "첫 페이지"
                            : previewPanel.value.width + " × " + previewPanel.value.height + " px")
                        Accessible.role: card.previewError ? Accessible.AlertMessage : Accessible.StaticText
                    }
                    ToolLabel {
                        objectName: "recentPreviewText_" + entry.record.id
                        theme: card.theme
                        visible: !!previewPanel.value && previewPanel.value.kind === "text"
                        text: visible ? (previewPanel.value.text || "빈 파일") : ""
                        wrapMode: Text.WrapAnywhere
                        maximumLineCount: 16
                        elide: Text.ElideRight
                    }
                    Image {
                        id: thumbnail
                        objectName: "recentPreviewImage_" + entry.record.id
                        visible: !!previewPanel.value && ["image", "pdf"].includes(previewPanel.value.kind)
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: 200
                        fillMode: Image.PreserveAspectFit
                        source: visible ? "data:image/png;base64," + previewPanel.value.png : ""
                        sourceSize.width: 320
                        sourceSize.height: 320
                        cache: false
                        asynchronous: true
                        Accessible.role: Accessible.Graphic
                        Accessible.name: entry.record.name + (previewPanel.value && previewPanel.value.kind === "pdf"
                            ? " 첫 페이지 미리보기" : " 미리보기")
                    }
                    ToolLabel {
                        theme: card.theme
                        visible: thumbnail.visible && thumbnail.status === Image.Error
                        text: "이미지를 표시하지 못했습니다. 파일을 직접 여세요."
                        Accessible.role: Accessible.AlertMessage
                    }
                }
                ToolLabel {
                    objectName: "recentPropertiesText_" + entry.record.id
                    theme: card.theme
                    visible: entry.detailsVisible && card.propertiesId === entry.record.id && card.fileProperties !== null
                    text: visible ? "크기: " + FileView.formatSize(card.fileProperties.sizeBytes)
                        + "\n수정 시각: " + Qt.formatDateTime(new Date(card.fileProperties.modifiedMs), "yyyy-MM-dd hh:mm:ss") : ""
                    Accessible.role: Accessible.StaticText
                }
            }
        }
    }
}
