import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs as NativeDialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 압축")
    width: 900
    height: 720
    minimumHeight: 540
    readonly property bool creating: host.archiveMode === "create"
    readonly property var catalog: host.archiveCatalog
    property var runIntent: null
    property double runEpoch: 0
    property bool runConsumed: false
    readonly property bool runLocked: runIntent !== null || confirm.visible
    property string query: ""
    property string sortMode: "name"
    property bool filesOnly: false
    readonly property var sortedRows: sortRows(catalog.rows || [], sortMode)
    readonly property var currentSearchIndex: searchIndex(sortedRows)
    readonly property var visibleRows: filterRows(sortedRows, query, filesOnly, currentSearchIndex)
    onCatalogChanged: {
        if (!catalog.rows) {
            query = ""
            filesOnly = false
            if (search) search.clear()
        }
    }
    function sortRows(rows, mode) {
        // Sort once per catalog/sort change; search must not sort again.
        return rows.slice().sort((a,b) => mode === "size" ? b.size-a.size
            : mode === "packed" ? b.packed-a.packed : a.name.localeCompare(b.name))
    }
    function searchKey(value) {
        return value.normalize("NFC").toLocaleLowerCase()
    }
    function searchPlan(query) {
        const needle = searchKey(query).trim()
        const quoted = needle.length > 2 && needle.startsWith('"') && needle.endsWith('"')
        const terms = quoted ? [needle.slice(1,-1)]
            : Array.from(new Set(needle.split(/\s+/).filter(Boolean))).sort((a,b) => b.length-a.length)
        return {terms:terms, initialTerms:terms.map(term => !quoted
            && /^[ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎᄀ-ᄒ]+$/.test(term) ? initialKey(term) : null)}
    }
    function initialKey(key) {
        const initials = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
        return key.replace(/[가-힣ᄀ-ᄒ]/g, ch => {
            const code = ch.charCodeAt(0)
            return initials[code >= 0xAC00 ? Math.floor((code - 0xAC00) / 588) : code - 0x1100]
        })
    }
    // One immutable sorted snapshot owns its normalized path keys. Do not
    // normalize or retain private paths while the user is only browsing.
    function searchIndex(rows) {
        return {rows:rows, keys:null, initialKeys:null, terms:[], initialTerms:[], matches:null, result:null, files:null}
    }
    function filterRows(rows, query, filesOnly, index = null) {
        const plan = searchPlan(query), terms = plan.terms, initialTerms = plan.initialTerms
        const hasInitials = initialTerms.some(Boolean)
        if (!terms.length) {
            // Do not keep a cleared query or its temporary candidate list.
            if (index && index.rows === rows) {
                index.terms = []
                index.initialTerms = []
                index.matches = index.result = index.files = null
            }
            return filesOnly ? rows.filter(r => !r.directory) : rows
        }
        if (!index || index.rows !== rows) index = searchIndex(rows)
        if (index.keys === null) index.keys = rows.map(row => searchKey(row.name))
        const previous = index.terms
        const same = index.matches !== null && previous.length === terms.length
            && previous.every((term, i) => {
                const at = terms.indexOf(term)
                return at >= 0 && index.initialTerms[i] === initialTerms[at]
            })
        if (!same) {
            // Every prior term must be implied by a current term. This also
            // covers reordered words and quoted phrases without treating
            // arbitrary prefixes or relaxed queries as refinements.
            // An initial query can broaden a previously quoted literal.
            // Only reuse candidates if every old literal/initial alternative
            // is implied by a new term in the same or stricter matching mode.
            const candidates = index.matches !== null && previous.every((old, i) =>
                terms.some((term, j) => term.includes(old) && (!initialTerms[j] || index.initialTerms[i])))
                ? index.matches : null
            const keys = index.keys
            const count = candidates === null ? rows.length : candidates.length
            const matches = [], result = []
            if (!hasInitials && terms.length === 1) {
                const needle = terms[0]
                for (let n = 0; n < count; n++) {
                    const i = candidates === null ? n : candidates[n]
                    if (keys[i].includes(needle)) {
                        matches.push(i)
                        if (!filesOnly || !rows[i].directory) result.push(rows[i])
                    }
                }
            } else if (!hasInitials) {
                for (let n = 0; n < count; n++) {
                    const i = candidates === null ? n : candidates[n]
                    const key = keys[i]
                    if (terms.every(term => key.includes(term))) {
                        matches.push(i)
                        if (!filesOnly || !rows[i].directory) result.push(rows[i])
                    }
                }
            } else {
                // Only project a path when a literal comparison missed.
                // Keep the projection scoped to this sorted snapshot.
                if (index.initialKeys === null) index.initialKeys = []
                const projected = index.initialKeys
                for (let n = 0; n < count; n++) {
                    const i = candidates === null ? n : candidates[n]
                    const key = keys[i]
                    let matched = true
                    for (let t = 0; t < terms.length; t++) {
                        if (key.includes(terms[t])) continue
                        if (initialTerms[t] && (projected[i] !== undefined
                            ? projected[i] : (projected[i] = initialKey(key))).includes(initialTerms[t])) continue
                        matched = false
                        break
                    }
                    if (matched) {
                        matches.push(i)
                        if (!filesOnly || !rows[i].directory) result.push(rows[i])
                    }
                }
            }
            index.terms = terms
            index.initialTerms = initialTerms
            index.matches = matches
            index.result = filesOnly ? null : result
            index.files = filesOnly ? result : null
        }
        // Keep the match set independent of the file-only toggle. Never
        // narrow from a set that excluded directories.
        if (filesOnly) {
            if (index.files === null) {
                const files = []
                for (const i of index.matches) if (!rows[i].directory) files.push(rows[i])
                index.files = files
            }
            return index.files
        }
        if (index.result === null) index.result = index.matches.map(i => rows[i])
        return index.result
    }
    function bytes(value) {
        let number = Math.max(0, Number(value) || 0)
        const units = ["B", "KiB", "MiB", "GiB"]
        let index = 0
        while (number >= 1024 && index < units.length-1) { number /= 1024; index += 1 }
        return number.toFixed(index ? 1 : 0) + " " + units[index]
    }
    function suggestName() {
        const path = host.archiveSource
        if (path) {
            const name = path.split("/").pop()
            output.text = creating ? name + ".zip" : name.replace(/\.zip$/i, "") + "-extracted"
        } else output.clear()
    }
    // An archiveChanged notification can mean a new identity at the same
    // path. Retire the approval even when all displayed strings are equal.
    function invalidateRun() {
        if (runIntent !== null && !runConsumed) runEpoch += 1
    }
    function runIntentCurrent(intent) {
        return intent !== null && !runConsumed && visible && host.archiveReady
            && intent.epoch === runEpoch && intent.mode === host.archiveMode
            && intent.source === host.archiveSource && intent.destination === host.archiveDestination
            && intent.name === output.text && intent.stored === stored.checked
            && !output.inputMethodComposing
    }
    function beginRun() {
        if (runIntent !== null || confirm.visible || !visible || !host.archiveReady
                || !output.text.length || output.inputMethodComposing
                || sourceDialog.visible || sourceFolder.visible || destinationDialog.visible) return false
        runConsumed = false
        runIntent = {epoch:runEpoch, mode:host.archiveMode, source:host.archiveSource,
            destination:host.archiveDestination, name:output.text, stored:stored.checked}
        confirm.open()
        return true
    }
    function acceptRun() {
        const intent = runIntent
        if (!confirm.presentationRequested || !runIntentCurrent(intent)) return false
        // Consume before calling the host: its synchronous notifications
        // must not permit another accept or substitute a different request.
        runConsumed = true
        return host.runArchive(intent.name, intent.stored)
    }
    function rejectRun() {
        runConsumed = true
    }
    function finishRun() {
        runIntent = null
        runConsumed = false
    }
    // Linux path components can contain control/bidi characters and '%2'.
    // Show a reversible literal representation without altering the request.
    function displayRunPath(value) {
        return value.replace(/[\\\u0000-\u001f\u007f-\u009f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]/g,
            ch => ch === "\\" ? "\\\\" : "\\u" + ("0000" + ch.charCodeAt(0).toString(16)).slice(-4))
    }
    function runMessage(intent) {
        if (!intent) return ""
        const method = intent.mode === "extract" ? qsTr("전체 압축 해제")
            : intent.stored ? qsTr("무압축 저장") : qsTr("Deflate 압축")
        const target = intent.destination + (intent.destination.endsWith("/") ? "" : "/") + intent.name
        // One substitution per localized line: a literal '%2' in a filename
        // cannot become a placeholder in the next arg() call.
        let message = qsTr("원본: %1").arg(displayRunPath(intent.source)) + "\n"
            + qsTr("저장 대상: %1").arg(displayRunPath(target)) + "\n"
            + qsTr("방식: %1").arg(method) + "\n"
            + qsTr("기존 항목과 원본은 변경하지 않습니다.")
        if (!runConsumed && !runIntentCurrent(intent))
            message += "\n" + qsTr("선택 또는 입력이 변경되었습니다. 취소하고 다시 확인하세요.")
        return message
    }
    Connections {
        target: root.host
        function onArchiveChanged() { root.invalidateRun() }
        function onArchiveCatalogChanged() { root.invalidateRun() }
    }
    onVisibleChanged: if (!visible) root.invalidateRun()
    NativeDialogs.FileDialog {
        id: sourceDialog
        title: root.creating ? qsTr("원본 파일 선택") : qsTr("ZIP 선택")
        nameFilters: root.creating ? [qsTr("모든 파일 (*)")] : [qsTr("ZIP (*.zip *.ZIP)")]
        onAccepted: { root.host.chooseArchiveSource(selectedFile); root.suggestName() }
    }
    NativeDialogs.FolderDialog {
        id: sourceFolder
        title: qsTr("압축할 폴더 선택")
        onAccepted: { root.host.chooseArchiveSource(selectedFolder); root.suggestName() }
    }
    NativeDialogs.FolderDialog {
        id: destinationDialog
        title: qsTr("결과를 저장할 폴더 선택")
        onAccepted: root.host.chooseArchiveDestination(selectedFolder)
    }
    Shortcut {
        sequences: [StandardKey.Open]
        enabled: !root.host.archiveBusy && !sourceDialog.visible && !sourceFolder.visible && !destinationDialog.visible && !confirm.visible
        onActivated: sourceDialog.open()
    }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: search.commandsReady
        onActivated: search.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    MallowConfirmDialog {
        id: confirm
        objectName: "archiveRunConfirm"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        title: root.runIntent && root.runIntent.mode === "extract" ? qsTr("새 폴더로 압축 해제") : qsTr("새 ZIP 생성")
        message: root.runMessage(root.runIntent)
        confirmationText: qsTr("실행")
        confirmationEnabled: root.runIntentCurrent(root.runIntent)
        onAccepted: root.acceptRun()
        onRejected: root.rejectRun()
        onClosed: root.finishRun()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.theme.spacing[1]
        spacing: root.theme.spacing[0]
        RowLayout {
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowButton {
                theme: root.theme
                objectName: "archiveCreate"
                Layout.fillWidth: true
                primary: root.creating
                text: qsTr("압축 생성")
                enabled: !root.host.archiveBusy
                onClicked: { root.host.setArchiveMode("create"); root.suggestName() }
            }
            MallowButton {
                theme: root.theme
                objectName: "archiveExtract"
                Layout.fillWidth: true
                primary: !root.creating
                text: qsTr("내용 · 해제")
                enabled: !root.host.archiveBusy
                onClicked: { root.host.setArchiveMode("extract"); root.suggestName() }
            }
        }
        // Only the setup form scrolls. Keep the catalog, search controls,
        // extraction scope and result outside it, including during progress.
        Flickable {
            id: setup
            objectName: "archiveSetupScroll"
            Layout.fillHeight: true
            Layout.fillWidth: true
            Layout.minimumHeight: Math.max(sourceRow.implicitHeight, destinationRow.implicitHeight,
                output.implicitHeight, root.creating ? stored.implicitHeight : 0)
            Layout.preferredHeight: form.implicitHeight
            Layout.maximumHeight: form.implicitHeight
            contentWidth: width
            contentHeight: form.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollBar.vertical: ScrollBar {
                id: setupBar
                policy: setup.contentHeight > setup.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                onPressedChanged: if (pressed) setup.followFocus = false
            }
            readonly property Item focusedControl: {
                const item = root.activeFocusItem
                for (let node = item; node; node = node.parent)
                    if (node === form) return item
                return null
            }
            property bool followFocus: false
            onMovementStarted: followFocus = false
            onFocusedControlChanged: {
                followFocus = !!focusedControl
                if (followFocus) Qt.callLater(revealControl)
            }
            onHeightChanged: Qt.callLater(revealControl)
            onContentHeightChanged: Qt.callLater(revealControl)
            function revealControl() {
                const item = focusedControl
                const button = item as AbstractButton
                if (!followFocus || !item || !item.visible || !item.enabled || !item.activeFocus
                        || button?.focusReason === Qt.MouseFocusReason
                        || dragging || setupBar.pressed || height <= 0) return
                const top = item.mapToItem(contentItem, 0, 0).y
                // Bring the summary along with the final field when it fits.
                const bottom = item === (root.creating ? stored : output) && contentHeight - top <= height
                    ? contentHeight : top + item.height
                cancelFlick()
                const next = Math.min(top, Math.max(contentY, bottom - height))
                contentY = Math.max(originY, Math.min(next, originY + contentHeight - height))
            }
            ColumnLayout {
                id: form
                width: Math.max(0, setup.width - setupBar.implicitWidth)
                spacing: root.theme.spacing[0]
                RowLayout {
                    id: sourceRow
                    spacing: root.theme.spacing[0]
                    Layout.fillWidth: true
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.host.archiveSource || qsTr("원본 선택")
                        wrapMode: Text.NoWrap
                        elide: Text.ElideMiddle
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "archiveSourceFile"
                        horizontalPadding: root.theme.spacing[1]
                        text: root.creating ? qsTr("파일") : qsTr("ZIP")
                        enabled: !root.host.archiveBusy
                        onClicked: sourceDialog.open()
                    }
                    MallowButton {
                        theme: root.theme
                        visible: root.creating
                        objectName: "archiveSourceFolder"
                        horizontalPadding: root.theme.spacing[1]
                        text: qsTr("폴더")
                        enabled: !root.host.archiveBusy
                        onClicked: sourceFolder.open()
                    }
                }
                RowLayout {
                    id: destinationRow
                    spacing: root.theme.spacing[0]
                    Layout.fillWidth: true
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        text: root.host.archiveDestination || qsTr("저장 대상 선택")
                        wrapMode: Text.NoWrap
                        elide: Text.ElideMiddle
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "archiveDestination"
                        horizontalPadding: root.theme.spacing[1]
                        text: qsTr("저장 위치")
                        enabled: !root.host.archiveBusy
                        onClicked: destinationDialog.open()
                    }
                }
                MallowField {
                    id: output
                    theme: root.theme
                    objectName: "archiveOutput"
                    onTextChanged: root.invalidateRun()
                    onInputMethodComposingChanged: root.invalidateRun()
                    Layout.fillWidth: true
                    maximumLength: 255
                    placeholderText: root.creating ? qsTr("출력 이름.zip") : qsTr("새 폴더 이름")
                    Accessible.name: placeholderText
                    enabled: !root.host.archiveBusy
                }
                MallowSwitch {
                    id: stored
                    objectName: "archiveStored"
                    onCheckedChanged: root.invalidateRun()
                    theme: root.theme
                    visible: root.creating
                    enabled: !root.host.archiveBusy
                    text: qsTr("무압축 저장 (끄면 Deflate)")
                    Layout.fillWidth: true
                }
                MallowLabel {
                    objectName: "archiveSummary"
                    theme: root.theme
                    font.pixelSize: root.theme.caption
                    Layout.fillWidth: true
                    visible: root.creating || !!root.catalog.rows
                    text: root.creating ? qsTr("일반 ZIP · 단일 파일 또는 폴더 · 최대 2GiB")
                        : qsTr("원본 %1 · 압축 %2")
                            .arg(root.bytes(root.catalog.total)).arg(root.bytes(root.catalog.packed))
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !root.creating
            MallowField {
                id: search
                objectName: "archiveSearch"
                theme: root.theme
                Layout.fillWidth: true
                enabled: !!root.catalog.rows
                readonly property bool commandsReady: visible && enabled && !root.creating
                    && !root.host.archiveBusy && !root.runLocked && !sourceDialog.visible
                    && !sourceFolder.visible && !destinationDialog.visible && !archiveSort.popup.visible
                    && !inputMethodComposing && !output.inputMethodComposing
                maximumLength: 128
                placeholderText: qsTr("ZIP 경로 검색 · 초성 지원")
                Accessible.name: placeholderText
                Accessible.description: qsTr("모든 검색 단어가 포함된 경로를 찾습니다. 한글 초성으로도 검색할 수 있으며 큰따옴표는 정확한 구절을 찾습니다. Ctrl+F로 검색하고 Esc로 검색어만 지웁니다.")
                onTextEdited: if (!inputMethodComposing) root.query = text
                onInputMethodComposingChanged: if (!inputMethodComposing) root.query = text
                Keys.onEscapePressed: event => {
                    // Let the IME handle its own Escape; never reset other filters.
                    if (!commandsReady || !activeFocus || event.isAutoRepeat
                            || (!text.length && !root.query.length)
                            || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                        event.accepted = false
                        return
                    }
                    clear()
                    root.query = ""
                    event.accepted = true
                }
            }
            MallowButton {
                theme: root.theme
                text: root.filesOnly ? qsTr("파일만") : qsTr("전체")
                objectName: "archiveFilesOnly"
                enabled: !!root.catalog.rows
                primary: root.filesOnly
                onClicked: root.filesOnly = !root.filesOnly
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: !root.creating
            spacing: root.theme.spacing[0]
            ComboBox {
                id: archiveSort
                objectName: "archiveSort"
                Layout.minimumWidth: root.theme.target
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                textRole: "label"
                valueRole: "value"
                model: [{label:qsTr("경로순"),value:"name"}, {label:qsTr("원본 크기순"),value:"size"}, {label:qsTr("압축 크기순"),value:"packed"}]
                onActivated: root.sortMode = currentValue
                Accessible.name: qsTr("ZIP 내용 정렬")
            }
            MallowButton {
                theme: root.theme
                objectName: "archiveVerify"
                horizontalPadding: root.theme.spacing[1]
                text: root.host.archiveVerified ? qsTr("다시 검사") : qsTr("무결성 검사")
                enabled: !root.host.archiveBusy && !!root.catalog.rows
                onClicked: root.host.verifyArchive()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            objectName: "archiveScope"
            visible: !root.creating && !!root.catalog.rows
            font.pixelSize: root.theme.caption
            Accessible.description: qsTr("검색과 필터는 목록에만 적용됩니다. 보이지 않는 항목도 모두 압축 해제됩니다.")
            text: qsTr("%1 / %2개 표시 · ZIP 전체 해제")
                .arg(root.visibleRows.length).arg(root.catalog.count || 0)
        }
        // Replace the empty list instead of charging a second row for
        // clearing filters. Keep the button at its natural touch height.
        Item {
            visible: !list.visible
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: clearFilters.visible ? clearFilters.implicitHeight : 0
            MallowButton {
                id: clearFilters
                theme: root.theme
                objectName: "archiveClearFilters"
                width: parent.width
                visible: !root.creating && !!root.catalog.rows && root.visibleRows.length === 0
                    && (root.query.length > 0 || root.filesOnly)
                enabled: !search.inputMethodComposing
                text: qsTr("검색·필터 초기화")
                onClicked: {
                    search.clear()
                    root.query = ""
                    root.filesOnly = false
                    search.forceActiveFocus()
                }
            }
        }
        ListView {
            id: list
            objectName: "archiveRows"
            visible: !root.creating && root.visibleRows.length > 0
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: Math.max(root.theme.target, currentItem ? currentItem.implicitHeight : 0)
            model: root.visibleRows
            clip: true
            spacing: root.theme.spacing[0]
            reuseItems: true
            ScrollBar.vertical: ScrollBar {}
            delegate: ColumnLayout {
                required property var modelData
                width: Math.max(0, list.width - list.ScrollBar.vertical.implicitWidth)
                height: Math.max(root.theme.target, implicitHeight)
                spacing: root.theme.spacing[0]
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: (modelData.directory ? "▸ " : "") + modelData.name
                    wrapMode: Text.NoWrap
                    elide: Text.ElideMiddle
                    Accessible.name: modelData.name
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    font.pixelSize: root.theme.caption
                    text: modelData.method + " · " + root.bytes(modelData.size) + " → " + root.bytes(modelData.packed) + (modelData.size ? " · " + (100 * modelData.packed / modelData.size).toFixed(1) + "%" : "")
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.archiveStatus
            visible: text.length > 0
            textFormat: Text.PlainText
            objectName: "archiveStatus"
            font.pixelSize: root.theme.caption
        }
        ProgressBar {
            Layout.fillWidth: true
            visible: root.host.archiveBusy
            indeterminate: !root.host.archiveDeterminate && !root.theme.reducedMotion
            from: 0
            to: 1
            value: root.host.archiveProgress
            Accessible.name: qsTr("작업 진행률")
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowButton {
                theme: root.theme
                objectName: "archiveRun"
                primary: true
                Layout.fillWidth: true
                text: root.creating ? qsTr("압축") : qsTr("해제")
                enabled: !root.runLocked && root.host.archiveReady && output.text.length > 0 && !output.inputMethodComposing
                onClicked: root.beginRun()
            }
            MallowButton {
                theme: root.theme
                objectName: "archiveStop"
                text: qsTr("중단")
                Layout.fillWidth: true
                enabled: root.host.archiveBusy
                onClicked: root.host.cancelArchive()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            font.pixelSize: root.theme.caption
            text: qsTr("덮어쓰기 없음 · 암호화·ZIP64 미지원")
        }
    }
}
