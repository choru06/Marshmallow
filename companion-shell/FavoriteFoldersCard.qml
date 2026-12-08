// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Quickshell
import "FavoriteFolderLogic.js" as Folders
import "RecentFileView.js" as FileView

Group {
    id: card
    property bool requested: false
    property var settings: theme
    property var openUri: uri => Qt.openUrlExternally(uri)
    property var copyText: text => { Quickshell.clipboardText = text; }
    property string searchFolder: ""
    property bool searchAll: false
    readonly property bool searchActive: searchAll || searchFolder !== ""
    property int searchGeneration: 0
    property var searchRows: []
    property string searchMessage: ""
    property string previewPath: ""
    property var previewValue: null
    property string previewError: ""
    function clearPreview() {
        previewPath = "";
        previewValue = null;
        previewError = "";
    }
    function previewKind(row) {
        return row && row.kind === "file"
            ? FileView.previewKind({name: row.path.split("/").pop(), canOpen: true}) : "";
    }
    function togglePreview(path) {
        if (!requested) return false;
        if (previewPath === path) {
            clearPreview();
            return true;
        }
        const row = currentResult(path, "file");
        if (busy || !previewKind(row)) return false;
        clearPreview();
        previewPath = path;
        if (start("preview-result", searchAll ? row.root : searchFolder, path, [path])) return true;
        clearPreview();
        return false;
    }
    onSearchFolderChanged: invalidateSearch()
    onSearchAllChanged: invalidateSearch()
    onFoldersChanged: if (searchAll || (searchFolder && !folders.includes(searchFolder))) closeSearch()

    function invalidateSearch() {
        searchGeneration++;
        clearPreview();
        searchRows = [];
        searchMessage = "";
    }
    function closeSearch(restoreFocus = false) {
        const previous = searchFolder;
        const wasAll = searchAll;
        searchAll = false;
        searchFolder = "";
        if (searchField) searchField.clear();
        invalidateSearch();
        if (restoreFocus) Qt.callLater(() => {
            if (!requested || searchActive) return;
            if (wasAll) { allSearchButton.forceActiveFocus(Qt.TabFocusReason); return; }
            const index = folders.indexOf(previous);
            const entry = index >= 0 ? favoriteRepeater.itemAt(index) : null;
            if (entry) entry.searchControl.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function chooseAllSearch() {
        if (!requested || busy || !folders.length) return;
        closeSearch();
        searchAll = true;
        Qt.callLater(() => { if (requested && searchAll) searchField.forceActiveFocus(Qt.TabFocusReason); });
    }
    function chooseSearch(path) {
        if (!requested || busy || !folders.includes(path)) return;
        if (searchFolder !== path) {
            closeSearch();
            searchFolder = path;
        }
        Qt.callLater(() => {
            if (requested && searchFolder === path)
                searchField.forceActiveFocus(Qt.TabFocusReason);
        });
    }
    function submitSearch() {
        const query = searchField.text.trim();
        if (!requested || busy || !(searchAll ? folders.length > 0 : folders.includes(searchFolder)) || !query
                || searchField.inputMethodComposing) return false;
        invalidateSearch();
        return searchAll ? start("search-all", query, query, folders.slice())
            : start("search", searchFolder, query, [query]);
    }
    function currentResult(path, kind) {
        if (!requested || !searchActive) return null;
        const row = searchRows.find(item => item.path === path && item.kind === kind);
        const root = searchAll && row ? row.root : searchFolder;
        return folders.includes(root) && Folders.validSearchResult(row, root) ? row : null;
    }
    function openSearchResult(path, kind) {
        const row = currentResult(path, kind);
        if (busy || !row) return false;
        request.resultKind = kind;
        return start("resolve-result", searchAll ? row.root : searchFolder, path, [path, kind]);
    }
    function copySearchResult(path, kind) {
        if (busy || !currentResult(path, kind)) return;
        copyText(path);
        searchMessage = qsTr("검색 결과 경로를 복사했습니다.");
    }
    property string message: ""
    property int generation: 0
    property var pendingFolders: null
    property bool pendingAdd: false
    property string pendingMove: ""
    property bool pendingMoveFocus: false
    property string moveFocusPath: ""
    onBusyChanged: if (!busy && moveFocusPath) Qt.callLater(restoreMovedFocus)
    property var pendingInput: null
    readonly property var folders: settings && Array.isArray(settings.favoriteFolders) ? settings.favoriteFolders : []
    readonly property bool busy: request.running || pendingFolders !== null || (!!settings && settings.savingSettings === true)
    readonly property bool canAccept: !!settings && settings.settingsLoaded === true
        && settings.settingsWritable === true && !busy
    readonly property bool canEdit: requested && canAccept

    function start(kind, path, inputText = null, extra = []) {
        if (!requested || busy || !path) return false;
        request.generation = generation;
        request.kind = kind;
        request.path = path;
        request.inputText = inputText;
        request.searchGeneration = searchGeneration;
        request.roots = kind === "search-all" ? extra.slice() : [];
        message = "";
        if (request.start(["python3", "-B", Quickshell.shellPath("favorite_folders.py"), kind, path].concat(extra))) return true;
        message = qsTr("폴더 확인을 시작하지 못했습니다.");
        return false;
    }
    function add() {
        return addPath(pathField.text, pathField.text);
    }
    // External callers explicitly select a displayed folder; do not replace
    // or clear the manual entry's draft when their request completes.
    function addPath(value, inputText = null) {
        if (!canEdit) return false;
        const path = Folders.folderPath(value);
        if (!path) {
            message = qsTr("로컬 폴더의 절대 경로를 입력하세요.");
            return false;
        }
        if (folders.length >= Folders.limit || folders.includes(path)) {
            message = qsTr("이미 등록된 폴더이거나 즐겨찾기 한도에 도달했습니다.");
            return false;
        }
        return start("validate", path, inputText);
    }
    function select(path) {
        if (folders.includes(path)) start("resolve", path);
    }
    function remove(path) {
        if (!canEdit) return;
        const next = Folders.removeFolder(folders, path);
        if (next !== null) save(next, false);
    }
    function move(path, direction, expected, keyboardFocus = false) {
        if (!canEdit || searchActive) return false;
        const next = Folders.moveFolder(folders, expected, path, direction);
        if (next === null) return false;
        pendingMove = path;
        pendingMoveFocus = keyboardFocus;
        moveFocusPath = "";
        // The path field and buttons are disabled while saving. Keep focus on
        // the card itself, not an editor which is about to become disabled.
        if (keyboardFocus) card.forceActiveFocus(Qt.TabFocusReason);
        return save(next, false);
    }
    function queueMovedFocus(path, wanted) {
        if (!wanted) return;
        moveFocusPath = path;
        Qt.callLater(restoreMovedFocus);
    }
    function restoreMovedFocus() {
        if (busy || !moveFocusPath) return;
        const path = moveFocusPath;
        moveFocusPath = "";
        // Do not take focus back from a user who navigated away during I/O.
        if (!requested || !card.activeFocus) return;
        const index = folders.indexOf(path);
        const entry = index >= 0 ? favoriteRepeater.itemAt(index) : null;
        if (entry && entry.openControl.enabled) entry.openControl.forceActiveFocus(Qt.TabFocusReason);
    }
    function save(next, adding, inputText = null) {
        if (!canEdit) {
            message = qsTr("설정 저장을 마친 뒤 다시 시도하세요.");
            return false;
        }
        pendingFolders = next;
        pendingAdd = adding;
        pendingInput = inputText;
        message = qsTr("즐겨찾기 저장 중…");
        if (!settings.setOptions({favoriteFolders: next})) {
            pendingFolders = null;
            pendingAdd = false;
            pendingInput = null;
            queueMovedFocus(pendingMove, pendingMoveFocus);
            pendingMove = "";
            pendingMoveFocus = false;
            message = qsTr("즐겨찾기를 저장하지 못했습니다. 다시 시도하세요.");
            return false;
        }
        return true;
    }
    function acceptedUri(uri, path) {
        return Folders.acceptedUri(uri, path);
    }
    onRequestedChanged: {
        generation++;
        message = "";
        pendingFolders = null;
        pendingAdd = false;
        pendingInput = null;
        pendingMove = "";
        pendingMoveFocus = false;
        moveFocusPath = "";
        if (!requested) {
            if (pathField) pathField.clear();
            closeSearch();
        }
    }
    Connections {
        target: card.settings
        ignoreUnknownSignals: true
        function onOptionsSaved(snapshot) {
            if (!card.requested || card.pendingFolders === null) return;
            if (JSON.stringify(snapshot.favoriteFolders) !== JSON.stringify(card.pendingFolders)) return;
            if (card.pendingAdd && card.pendingInput !== null && pathField.text === card.pendingInput)
                pathField.clear();
            card.message = card.pendingMove ? qsTr("즐겨찾기 순서를 저장했습니다.")
                : card.pendingAdd ? qsTr("폴더를 즐겨찾기에 추가했습니다.") : qsTr("즐겨찾기를 해제했습니다.");
            card.queueMovedFocus(card.pendingMove, card.pendingMoveFocus);
            card.pendingMove = "";
            card.pendingMoveFocus = false;
            card.pendingFolders = null;
            card.pendingAdd = false;
            card.pendingInput = null;
        }
        function onOptionsSaveFailed() {
            if (!card.requested || card.pendingFolders === null) return;
            card.pendingFolders = null;
            card.pendingAdd = false;
            card.pendingInput = null;
            card.queueMovedFocus(card.pendingMove, card.pendingMoveFocus);
            card.pendingMove = "";
            card.pendingMoveFocus = false;
            card.message = qsTr("저장하지 못했습니다. 이전 즐겨찾기를 유지합니다.");
        }
    }
    BridgeProcess {
        id: request
        objectName: "favoriteFoldersRequest"
        timeoutMs: 5000
        property int generation: -1
        property string kind: ""
        property string path: ""
        property var inputText: null
        property int searchGeneration: -1
        property string resultKind: ""
        property var roots: []
        onFinished: result => {
            if (!card.requested || generation !== card.generation) return;
            if (["search", "search-all", "resolve-result", "preview-result"].includes(kind)) {
                if (searchGeneration !== card.searchGeneration || !card.searchActive
                        || searchField.inputMethodComposing) return;
                if (kind === "search-all") {
                    if (!card.searchAll || JSON.stringify(roots) !== JSON.stringify(card.folders)) return;
                } else if (!card.folders.includes(path) || (!card.searchAll && card.searchFolder !== path)
                        || (card.searchAll && kind === "search")) return;
                if (kind === "preview-result") {
                    if (card.previewPath !== inputText) return;
                    const row = card.currentResult(inputText, "file");
                    if (!row) { card.clearPreview(); return; }
                    if (result.ok && result.value && result.value.path === inputText
                            && FileView.validPreviewContent(result.value, card.previewKind(row))) {
                        card.previewValue = result.value;
                        card.previewError = "";
                    } else {
                        card.previewValue = null;
                        card.previewError = result.message || qsTr("미리보기를 확인하지 못했습니다.");
                    }
                    return;
                }
                if (!result.ok || !result.value) {
                    card.searchMessage = result.message || qsTr("검색 결과를 확인하지 못했습니다. 다시 시도하세요.");
                    return;
                }
                if (kind === "search" || kind === "search-all") {
                    if (searchField.text.trim() !== inputText || !(kind === "search-all"
                            ? Folders.validAllSearchReply(result.value, roots) : Folders.validSearchReply(result.value, path))) {
                        card.searchMessage = qsTr("검색 결과를 확인하지 못했습니다.");
                        return;
                    }
                    card.searchRows = result.value.rows;
                    card.searchMessage = card.searchRows.length ? qsTr("검색 결과 %1개").arg(card.searchRows.length)
                        : qsTr("일치하는 파일이나 폴더가 없습니다.");
                    if (result.value.limited) card.searchMessage += qsTr(" · 검색 범위 또는 표시 한도 도달");
                    if (kind === "search-all" && result.value.failedRoots) card.searchMessage += qsTr(" · 접근하지 못한 즐겨찾기 %1개").arg(result.value.failedRoots);
                    if (result.value.skipped) card.searchMessage += qsTr(" · 확인하지 못한 항목 %1개").arg(result.value.skipped);
                } else {
                    const row = card.currentResult(inputText, resultKind);
                    if (!row || (card.searchAll && row.root !== path) || !Folders.acceptedUri(result.value.uri, Folders.resultFolder(row))
                            || !card.openUri(result.value.uri)) {
                        card.searchMessage = qsTr("폴더를 열지 못했습니다. 다시 검색하세요.");
                        return;
                    }
                    card.searchMessage = qsTr("폴더 열기 요청을 전달했습니다.");
                }
                return;
            }
            if (!result.ok || !result.value) {
                card.message = result.message || qsTr("폴더를 확인하지 못했습니다.");
                return;
            }
            if (kind === "validate") {
                const next = Folders.addFolder(card.folders, result.value.path);
                if (next === null) {
                    card.message = qsTr("이미 등록된 폴더이거나 경로를 저장할 수 없습니다.");
                    return;
                }
                card.save(next, true, inputText);
            } else if (kind === "resolve") {
                if (!card.folders.includes(path) || !card.acceptedUri(result.value.uri, path) || !card.openUri(result.value.uri)) {
                    card.message = qsTr("폴더를 열지 못했습니다. 다시 확인하세요.");
                    return;
                }
                card.message = qsTr("폴더 열기 요청을 전달했습니다.");
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        Layout.margins: 12
        spacing: 8
        ToolLabel {
            theme: card.theme
            text: qsTr("자주 쓰는 폴더의 절대 경로를 등록하세요. 최대 %1개까지 보관합니다.").arg(Folders.limit)
        }
        ToolField {
            id: pathField
            objectName: "favoriteFolderPath"
            theme: card.theme
            label: qsTr("추가할 로컬 폴더 경로")
            placeholderText: "/home/user/Projects"
            maximumLength: 4096
            enabled: card.canEdit && card.folders.length < Folders.limit
            onAccepted: if (!inputMethodComposing) card.add()
        }
        TouchButton {
            objectName: "favoriteFolderAdd"
            theme: card.theme
            Layout.fillWidth: true
            text: qsTr("즐겨찾기에 추가")
            enabled: card.canEdit && pathField.text.length > 0 && !pathField.inputMethodComposing
                     && card.folders.length < Folders.limit
            onClicked: card.add()
        }
        ToolLabel {
            objectName: "favoriteFoldersMessage"
            theme: card.theme
            visible: text.length > 0
            text: card.message
            Accessible.role: Accessible.AlertMessage
        }
        ToolLabel {
            theme: card.theme
            visible: card.folders.length === 0
            text: qsTr("등록한 폴더가 없습니다.")
        }
        TouchButton {
            id: allSearchButton
            objectName: "favoriteSearchAll"
            theme: card.theme
            Layout.fillWidth: true
            visible: card.requested && card.folders.length > 0
            enabled: !card.busy
            accent: card.searchAll
            text: qsTr("모든 즐겨찾기 검색")
            onClicked: card.chooseAllSearch()
        }
        ColumnLayout {
            Layout.fillWidth: true
            visible: card.requested && card.searchActive
            spacing: 6
            ToolLabel {
                theme: card.theme
                heading: true
                text: qsTr("즐겨찾기 폴더 검색")
            }
            ToolLabel {
                theme: card.theme
                text: card.searchAll ? qsTr("등록한 폴더 %1개").arg(card.folders.length) : card.searchFolder
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            ToolField {
                id: searchField
                objectName: "favoriteSearchField"
                theme: card.theme
                label: qsTr("이름, 한글 초성, 상위 폴더 또는 확장자")
                placeholderText: qsTr("예: 캐릭터 ext:blend")
                maximumLength: 120
                onTextChanged: card.invalidateSearch()
                onInputMethodComposingChanged: if (inputMethodComposing) card.invalidateSearch()
                onAccepted: card.submitSearch()
            }
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    objectName: "favoriteSearchSubmit"
                    theme: card.theme
                    Layout.fillWidth: true
                    text: qsTr("검색")
                    enabled: card.requested && !card.busy && searchField.text.trim().length > 0
                        && !searchField.inputMethodComposing
                    onClicked: card.submitSearch()
                }
                TouchButton {
                    objectName: "favoriteSearchClose"
                    theme: card.theme
                    Layout.fillWidth: true
                    text: qsTr("닫기")
                    onClicked: card.closeSearch(true)
                }
            }
            ToolLabel {
                theme: card.theme
                text: qsTr("예: ㅋㄹㅌㅁㄷ, Assets 모델, ext:png. 확장자는 ext:blend처럼 하나만 지정하세요.")
            }
            ToolLabel {
                theme: card.theme
                text: card.searchAll ? qsTr("전체 4,096개 탐색량을 폴더별로 나누며 최대 40개를 표시합니다. 숨김 항목과 링크는 제외합니다.")
                    : qsTr("숨김 항목과 링크는 제외합니다. 최대 4,096개 항목을 확인하고 40개까지 표시합니다.")
            }
            ToolLabel {
                objectName: "favoriteSearchMessage"
                theme: card.theme
                visible: text.length > 0
                text: request.running && ["search", "search-all"].includes(request.kind) ? qsTr("검색 중…") : card.searchMessage
                Accessible.role: Accessible.AlertMessage
            }
            Repeater {
                model: card.searchRows
                ColumnLayout {
                    id: hit
                    required property var modelData
                    required property int index
                    Layout.fillWidth: true
                    spacing: 4
                    ToolLabel {
                        theme: card.theme
                        heading: true
                        text: (hit.modelData.kind === "folder" ? qsTr("폴더 · ") : qsTr("파일 · "))
                            + hit.modelData.path.split("/").pop()
                    }
                    ToolLabel {
                        theme: card.theme
                        text: hit.modelData.path
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                    GridLayout {
                        Layout.fillWidth: true
                        columns: card.width < 320 || card.theme.typeScale.control > 18 ? 1 : 2
                        TouchButton {
                            objectName: "favoriteSearchOpen_" + hit.index
                            theme: card.theme
                            Layout.fillWidth: true
                            enabled: !card.busy
                            text: hit.modelData.kind === "folder" ? qsTr("폴더 열기") : qsTr("포함 폴더 열기")
                            label: hit.modelData.path + " " + text
                            onClicked: card.openSearchResult(hit.modelData.path, hit.modelData.kind)
                        }
                        TouchButton {
                            objectName: "favoriteSearchCopy_" + hit.index
                            theme: card.theme
                            Layout.fillWidth: true
                            enabled: !card.busy
                            text: qsTr("경로 복사")
                            label: hit.modelData.path + " " + text
                            onClicked: card.copySearchResult(hit.modelData.path, hit.modelData.kind)
                        }
                        TouchButton {
                            objectName: "favoriteSearchPreview_" + hit.index
                            theme: card.theme
                            Layout.fillWidth: true
                            visible: !!card.previewKind(hit.modelData)
                            enabled: !card.busy || card.previewPath === hit.modelData.path
                            text: card.previewPath === hit.modelData.path ? qsTr("미리보기 닫기") : qsTr("미리보기")
                            label: hit.modelData.path + " " + text
                            property string pressedPath: ""
                            onPressed: pressedPath = hit.modelData.path
                            onCanceled: pressedPath = ""
                            onClicked: {
                                const path = pressedPath || hit.modelData.path;
                                pressedPath = "";
                                if (path === hit.modelData.path) card.togglePreview(path);
                            }
                            Keys.onEscapePressed: if (card.previewPath === hit.modelData.path) card.clearPreview()
                        }
                    }
                    ColumnLayout {
                        id: previewPanel
                        Layout.fillWidth: true
                        visible: card.previewPath === hit.modelData.path
                        readonly property var value: visible ? card.previewValue : null
                        spacing: 4
                        ToolLabel {
                            theme: card.theme
                            text: !previewPanel.visible ? "" : card.previewError || (!previewPanel.value ? qsTr("미리보는 중…")
                                : previewPanel.value.kind === "text" ? qsTr("텍스트 앞부분")
                                : previewPanel.value.kind === "pdf" ? qsTr("첫 페이지")
                                : previewPanel.value.width + " × " + previewPanel.value.height + " px")
                            Accessible.role: card.previewError ? Accessible.AlertMessage : Accessible.StaticText
                        }
                        ToolLabel {
                            objectName: "favoriteSearchPreviewText_" + hit.index
                            theme: card.theme
                            visible: !!previewPanel.value && previewPanel.value.kind === "text"
                            text: visible ? (previewPanel.value.text || qsTr("빈 파일")) : ""
                            wrapMode: Text.WrapAnywhere
                            maximumLineCount: 16
                            elide: Text.ElideRight
                        }
                        Image {
                            id: thumbnail
                            objectName: "favoriteSearchPreviewImage_" + hit.index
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
                            Accessible.name: hit.modelData.path.split("/").pop() + qsTr(" 미리보기")
                        }
                        ToolLabel {
                            theme: card.theme
                            visible: thumbnail.visible && thumbnail.status === Image.Error
                            text: qsTr("이미지를 표시하지 못했습니다. 포함 폴더에서 확인하세요.")
                            Accessible.role: Accessible.AlertMessage
                        }
                    }
                }
            }
        }
        Repeater {
            id: favoriteRepeater
            model: card.requested ? card.folders : []
            ColumnLayout {
                id: entry
                required property string modelData
                required property int index
                readonly property alias searchControl: folderSearch
                readonly property alias openControl: folderOpen
                Layout.fillWidth: true
                spacing: 4
                ToolLabel {
                    theme: card.theme
                    heading: true
                    text: entry.modelData === "/" ? "/" : entry.modelData.split("/").pop()
                }
                ToolLabel {
                    theme: card.theme
                    text: entry.modelData
                    maximumLineCount: 2
                    elide: Text.ElideRight
                    Accessible.name: entry.modelData
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: card.width < 320 || card.theme.typeScale.control > 18 ? 1 : 2
                    columnSpacing: 4
                    rowSpacing: 4
                    TouchButton {
                        id: folderOpen
                        objectName: "favoriteFolderOpen_" + entry.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        text: qsTr("폴더 열기")
                        label: qsTr("%1 열기").arg(entry.modelData)
                        onClicked: card.select(entry.modelData)
                    }
                    TouchButton {
                        id: folderSearch
                        objectName: "favoriteFolderSearch_" + entry.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: !card.busy
                        accent: card.searchFolder === entry.modelData
                        text: qsTr("폴더 검색")
                        label: qsTr("%1 내부 검색").arg(entry.modelData)
                        onClicked: card.chooseSearch(entry.modelData)
                    }
                    TouchButton {
                        objectName: "favoriteFolderRemove_" + entry.index
                        theme: card.theme
                        Layout.fillWidth: true
                        enabled: card.canEdit
                        text: qsTr("해제")
                        label: qsTr("%1 즐겨찾기 해제 (파일 삭제 안 함)").arg(entry.modelData)
                        onClicked: card.remove(entry.modelData)
                    }
                    Repeater {
                        model: card.folders.length > 1 ? [-1,1] : []
                        TouchButton {
                            id: moveButton
                            required property int modelData
                            readonly property int direction: modelData
                            property var pressedFolders: null
                            property string pressedPath: ""
                            objectName: entry ? (direction < 0 ? "favoriteFolderUp_" : "favoriteFolderDown_") + entry.index : ""
                            theme: card.theme
                            Layout.fillWidth: true
                            enabled: !!entry && card.canEdit && !card.searchActive && (direction < 0 ? entry.index > 0 : entry.index + 1 < card.folders.length)
                            text: direction < 0 ? qsTr("위로 이동") : qsTr("아래로 이동")
                            label: entry ? entry.modelData + " " + text : ""
                            disabledReason: card.searchActive ? qsTr("폴더 검색을 닫은 뒤 순서를 바꾸세요.") : ""
                            onPressed: {
                                if (!entry) return;
                                pressedFolders = card.folders.slice();
                                pressedPath = entry.modelData;
                            }
                            onCanceled: { pressedFolders = null; pressedPath = ""; }
                            onClicked: {
                                if (!entry) return;
                                const expected = pressedFolders === null ? card.folders.slice() : pressedFolders;
                                const path = pressedPath || entry.modelData;
                                pressedFolders = null;
                                pressedPath = "";
                                if (enabled && path === entry.modelData)
                                    card.move(path, direction, expected, activeFocus);
                            }
                        }
                    }
                }
            }
        }
    }
}
