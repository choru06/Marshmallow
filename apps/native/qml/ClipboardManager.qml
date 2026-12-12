import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 클립보드")
    width: 960
    height: 740
    minimumHeight: 540
    property string kind: "all"
    property bool pinned: false
    property bool literal: false
    property bool concealed: false
    property string selectedId: ""
    property var rows: []
    property var detail: ({})
    property int detailGeneration: -1
    property int detailRequest: 0
    property int listRequest: 0
    readonly property bool wide: width >= 760

    property string committedQuery: ""
    readonly property string detailKey: !concealed && detailGeneration === host.clipboardGeneration
        && detail.id === selectedId ? selectedId : ""
    function retainedSelection(rows, selected) {
        return selected && rows.some(row => row.id === selected) ? selected : ""
    }
    function approvedAction(pressed, current) {
        return !!pressed && pressed === current
    }

    function clearDetail() {
        detailRequest += 1
        detailGeneration = -1
        if (detail.id) detail = ({})
    }
    function updateDetail(row) {
        if (!row || concealed || selectedId !== row.id || host.clipboardSeconds <= 0) {
            clearDetail()
            return
        }
        const generation = host.clipboardGeneration
        // Entry IDs identify immutable captured bytes. Pinning changes only
        // the row metadata, not the already displayed text or PNG.
        if (detailGeneration === generation && detail.id === row.id) {
            if (detail.pinned !== row.pinned)
                detail = Object.assign({}, detail, {pinned: row.pinned})
            return
        }
        clearDetail()
        const request = detailRequest
        const next = host.clipboardDetail(row.id)
        if (request !== detailRequest || concealed || selectedId !== row.id
                || generation !== host.clipboardGeneration || host.clipboardSeconds <= 0
                || next.id !== row.id) return
        detailGeneration = generation
        detail = next
    }
    function chooseEntry(id) {
        const row = rows.find(entry => entry.id === id)
        selectedId = row ? row.id : ""
        updateDetail(row)
    }
    function refresh() {
        debounce.stop()
        // History removal is authoritative even while the IME is composing.
        if (!search.inputMethodComposing) committedQuery = search.text
        const request = ++listRequest
        const generation = host.clipboardGeneration
        const hidden = concealed
        const next = hidden ? host.clipboardHiddenRows(kind, pinned)
                            : host.clipboardRows(committedQuery, kind, pinned, literal)
        // The host can publish expiry synchronously during either read.
        if (request !== listRequest || hidden !== concealed) return
        if (generation !== host.clipboardGeneration) {
            rows = []
            chooseEntry("")
            return
        }
        rows = next
        chooseEntry(selectedId)
    }
    function validateTransform() {
        if (!transformDialog.entryId) return
        const live = host.clipboardHiddenRows("all", false)
        if (concealed || !retainedSelection(live, transformDialog.entryId))
            transformDialog.revoke()
    }
    component ClipAction: MallowButton {
        property string actionKey: ""
        property string pressedKey: ""
        signal approved()
        onPressed: pressedKey = actionKey
        // A temporarily replaced target must not revive an earlier press.
        onActionKeyChanged: if (pressedKey !== actionKey) pressedKey = ""
        onCanceled: pressedKey = ""
        onClicked: {
            const valid = root.approvedAction(pressedKey, actionKey)
            pressedKey = ""
            if (valid) approved()
        }
    }
    function capture() {
        const id = host.captureClipboard()
        if (!id) return
        search.clear()
        kind = "all"
        pinned = false
        selectedId = id
        refresh()
    }
    Component.onCompleted: refresh()
    Connections {
        target: root.host
        function onHistoryChanged() {
            root.validateTransform()
            root.refresh()
        }
        function onHistoryCleared() {
            if (clearUnpinnedDialog.visible) clearUnpinnedDialog.reject()
            root.listRequest += 1
            root.selectedId = ""
            root.clearDetail()
            root.rows = []
            transformDialog.revoke()
            search.clear()
            root.committedQuery = ""
            root.kind = "all"
            root.pinned = false
            root.literal = false
            debounce.stop()
        }
    }
    Timer { id: debounce; interval: 120; onTriggered: root.refresh() }
    Shortcut {
        sequences: [StandardKey.Find]
        enabled: !root.concealed && !captureDialog.visible && !clearDialog.visible && !clearUnpinnedDialog.visible && !transformDialog.visible
        onActivated: search.forceActiveFocus()
    }
    MallowConfirmDialog {
        id: captureDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(460, parent.width-24)
        title: qsTr("현재 클립보드 가져오기")
        message: qsTr("비밀번호, 인증 코드 등 민감한 내용을 복사하지 않았는지 확인하세요. 자동 기록하지 않으며, 첫 항목부터 15분 동안 메모리에만 보관합니다. 고정 항목도 만료됩니다.")
        confirmationText: qsTr("가져오기")
        onAccepted: root.capture()
    }
    // Both destructive confirmations own the session selected at open.
    // The backend checks it again after synchronously publishing expiry.
    component HistoryClearDialog: MallowConfirmDialog {
        id: approval
        property bool keepPinned: false
        property int generation: -1
        readonly property bool sessionCurrent: root.visible && generation >= 0
            && generation === root.host.clipboardGeneration && root.host.clipboardSeconds > 0
        confirmationEnabled: sessionCurrent && (!keepPinned || root.host.clipboardCanKeepPinned)
        function requestClear() {
            if (visible || presentationRequested || !root.visible || root.host.clipboardSeconds <= 0
                    || (keepPinned && !root.host.clipboardCanKeepPinned)) return
            generation = root.host.clipboardGeneration
            open()
        }
        function confirmClear() {
            const approved = generation
            const valid = presentationRequested && confirmationEnabled
            // Consume before a synchronous history change can reenter this dialog.
            generation = -1
            if (!valid) return
            if (keepPinned) root.host.clearUnpinnedClipboard(approved)
            else root.host.clearClipboardHistoryIfCurrent(approved)
        }
        onAccepted: confirmClear()
        onRejected: generation = -1
        onClosed: generation = -1
        Connections {
            target: root
            function onVisibleChanged() {
                if (!root.visible) approval.generation = -1
            }
        }
    }
    HistoryClearDialog {
        id: clearDialog
        objectName: "clipClearDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(440, parent.width-24)
        title: qsTr("보관함 비우기")
        message: presentationRequested && !confirmationEnabled
            ? qsTr("보관 기록이 변경되었거나 만료되었습니다. 취소한 뒤 다시 확인하세요.")
            : qsTr("고정 항목을 포함한 보관 기록을 모두 제거합니다. 시스템 클립보드와 다른 앱의 기록은 변경하지 않습니다.")
        confirmationText: qsTr("모두 지우기")
    }
    HistoryClearDialog {
        id: clearUnpinnedDialog
        objectName: "clipKeepPinnedDialog"
        keepPinned: true
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(440, parent.width-24)
        title: qsTr("고정 항목만 남기기")
        message: presentationRequested && !confirmationEnabled
            ? qsTr("보관 기록이 변경되었거나 만료되었습니다. 취소한 뒤 다시 확인하세요.")
            : qsTr("검색 및 필터에 관계없이 고정하지 않은 모든 항목을 지웁니다. 고정 항목은 원래의 만료 시간까지만 보관하며 시스템 클립보드는 변경하지 않습니다.")
        confirmationText: qsTr("고정만 남기기")
    }
    Dialog {
        id: transformDialog
        parent: Overlay.overlay
        modal: true
        anchors.centerIn: parent
        width: Math.min(520, parent.width - 20)
        height: Math.min(450, parent.height - 20)
        title: qsTr("텍스트 변환")
        property string entryId: ""
        property var previewData: ({ok:false})
        property string previewMode: ""
        function revoke() {
            entryId = ""
            previewMode = ""
            previewData = ({ok:false})
            close()
        }
        function refreshPreview() {
            const target = entryId
            const mode = transformMode.currentValue
            previewMode = ""
            const value = target ? root.host.previewClipboardTransform(target, mode) : ({ok:false})
            if (target !== entryId || root.concealed) return
            previewData = value
            previewMode = value.ok ? mode : ""
        }
        onOpened: { transformMode.currentIndex = 0; refreshPreview() }
        onClosed: { entryId = ""; previewMode = ""; previewData = ({ok:false}) }
        background: Rectangle { color: root.theme.card; radius: root.theme.radius; border.color: root.theme.tint }
        contentItem: ColumnLayout {
            ComboBox {
                id: transformMode
                objectName: "clipTransformMode"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                textRole: "label"
                valueRole: "value"
                model: [{label:qsTr("앞뒤 공백 제거"),value:"trim"}, {label:qsTr("한 줄로"),value:"single-line"},
                    {label:qsTr("중복 줄 제거"),value:"unique-lines"}, {label:qsTr("대문자"),value:"upper"}, {label:qsTr("소문자"),value:"lower"}]
                onActivated: transformDialog.refreshPreview()
            }
            ScrollView {
                id: transformScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                Text {
                    objectName: "clipTransformPreview"
                    width: transformScroll.availableWidth
                    text: transformDialog.previewData.ok ? transformDialog.previewData.text : qsTr("변환 결과를 표시할 수 없습니다.")
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                    color: root.theme.ink
                }
            }
            RowLayout {
                Layout.fillWidth: true
                MallowButton { theme: root.theme; text: qsTr("취소"); Layout.fillWidth: true; onClicked: transformDialog.close() }
                ClipAction {
                    theme: root.theme
                    objectName: "clipCopyTransform"
                    actionKey: transformDialog.previewData.ok && transformDialog.entryId && !root.concealed
                        && transformDialog.previewMode === transformMode.currentValue
                        ? JSON.stringify([transformDialog.entryId, transformDialog.previewMode]) : ""
                    text: qsTr("변환 결과 복사")
                    Layout.fillWidth: true
                    primary: true
                    enabled: !!actionKey
                    onApproved: {
                        if (root.host.copyClipboardTransform(transformDialog.entryId, transformDialog.previewMode))
                            transformDialog.close()
                    }
                }
            }
        }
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
                text: qsTr("클립보드")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "clipCapture"
                enabled: !root.concealed
                text: qsTr("가져오기")
                primary: true
                onClicked: captureDialog.open()
            }
            MallowButton {
                theme: root.theme
                objectName: "clipClear"
                text: qsTr("비우기")
                enabled: root.host.clipboardSeconds > 0
                onClicked: clearDialog.requestClear()
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.clipboardSeconds > 0
                ? qsTr("임시 보관 · %1분 %2초 후 전체 만료").arg(Math.floor(root.host.clipboardSeconds/60)).arg(root.host.clipboardSeconds%60)
                : qsTr("자동 수집 꺼짐 · 가져오기만 지원")
            objectName: "clipExpiry"
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "clipConceal"
                text: root.concealed ? qsTr("내용 표시") : qsTr("내용 숨기기")
                Layout.fillWidth: true
                onClicked: {
                    root.concealed = !root.concealed
                    if (root.concealed) {
                        // Replace the content-bearing list before clearing the
                        // search (which may still be composing an IME string).
                        root.listRequest += 1
                        root.rows = []
                        root.clearDetail()
                        transformDialog.revoke()
                        search.clear()
                        root.committedQuery = ""
                    }
                    root.refresh()
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "clipKeepPinned"
                text: qsTr("고정만 남기기")
                Accessible.name: qsTr("고정 항목만 남기고 나머지 지우기")
                Layout.fillWidth: true
                enabled: root.host.clipboardCanKeepPinned && root.host.clipboardSeconds > 0
                onClicked: clearUnpinnedDialog.requestClear()
            }
        }
        MallowField {
            id: search
            theme: root.theme
            objectName: "clipSearch"
            Layout.fillWidth: true
            maximumLength: 128
            enabled: !root.concealed
            placeholderText: qsTr("보관함 검색")
            Accessible.name: placeholderText
            onTextChanged: if (!inputMethodComposing) debounce.restart()
            onInputMethodComposingChanged: if (!inputMethodComposing) debounce.restart()
        }
        GridLayout {
            Layout.fillWidth: true
            columns: root.wide ? 5 : 3
            columnSpacing: 4
            rowSpacing: 4
            Repeater {
                model: [{id:"all",name:qsTr("전체")},{id:"text",name:qsTr("텍스트")},{id:"image",name:qsTr("이미지")}]
                MallowButton {
                    required property var modelData
                    theme: root.theme
                    objectName: "clipKind_" + modelData.id
                    Layout.fillWidth: true
                    Layout.preferredWidth: 48
                    text: modelData.name
                    primary: root.kind === modelData.id
                    onClicked: { root.kind = modelData.id; root.refresh() }
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "clipPinnedFilter"
                Layout.fillWidth: true
                text: qsTr("고정")
                primary: root.pinned
                Accessible.name: qsTr("고정 항목만 표시")
                onClicked: { root.pinned = !root.pinned; root.refresh() }
            }
            MallowButton {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("원문 일치")
                primary: root.literal
                Accessible.name: qsTr("대소문자 포함 원문 검색")
                onClicked: { root.literal = !root.literal; root.refresh() }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.host.clipboardStatus || qsTr("%1개 항목").arg(root.rows.length)
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 8
            rowSpacing: 6
            ListView {
                id: list
                objectName: "clipRows"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 390 : -1
                Layout.minimumHeight: 96
                Layout.preferredHeight: root.wide ? -1 : 150
                model: root.rows
                clip: true
                spacing: 4
                reuseItems: true
                ScrollBar.vertical: ScrollBar {}
                delegate: MallowButton {
                    required property var modelData
                    required property int index
                    objectName: "clipRow" + index
                    theme: root.theme
                    width: list.width
                    height: Math.max(54, implicitHeight)
                    primary: root.selectedId === modelData.id
                    text: (modelData.pinned ? "★ " : "") + (root.concealed ? (modelData.kind === "text" ? qsTr("숨긴 텍스트") : qsTr("숨긴 이미지")) : modelData.summary)
                    Accessible.name: (modelData.kind === "image" ? qsTr("이미지") : qsTr("텍스트")) + " · " + text
                    onClicked: root.chooseEntry(modelData.id)
                }
            }
            MallowCard {
                theme: root.theme
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 490 : -1
                Layout.minimumHeight: 132
                clip: true
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 4
                    MallowLabel {
                        theme: root.theme
                        heading: true
                        text: root.detail.id ? (root.detail.kind === "image" ? qsTr("이미지 미리보기") : qsTr("텍스트 미리보기")) : qsTr("보관한 항목을 선택하세요.")
                        Layout.fillWidth: true
                    }
                    ScrollView {
                        id: textScroll
                        visible: root.detail.kind === "text"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        contentHeight: preview.implicitHeight
                        clip: true
                        Text {
                            id: preview
                            objectName: "clipTextPreview"
                            width: textScroll.availableWidth
                            text: root.detail.text || ""
                            textFormat: Text.PlainText
                            wrapMode: Text.WrapAnywhere
                            color: root.theme.ink
                            font.pixelSize: root.theme.body
                        }
                    }
                    Image {
                        objectName: "clipImagePreview"
                        // Expose semantic readiness, not Qt's private enum
                        // type (which is not convertible by some PySide builds).
                        readonly property bool imageReady: status === Image.Ready
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumWidth: 0
                        Layout.minimumHeight: 0
                        visible: root.detail.kind === "image"
                        source: root.detail.image || ""
                        asynchronous: false
                        sourceSize: Qt.size(480,480)
                        fillMode: Image.PreserveAspectFit
                        cache: false
                        Accessible.name: qsTr("보관한 이미지")
                    }
                    Item { visible: !root.detail.id; Layout.fillHeight: true }
                    ClipAction {
                        theme: root.theme
                        objectName: "clipTransform"
                        actionKey: root.detailKey
                        text: qsTr("텍스트 변환…")
                        Layout.fillWidth: true
                        visible: root.detail.kind === "text" && !root.concealed
                        enabled: !!actionKey
                        onApproved: { transformDialog.entryId = root.selectedId; transformDialog.open() }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        ClipAction {
                            theme: root.theme
                            objectName: "clipCopy"
                            actionKey: root.detailKey
                            Layout.fillWidth: true
                            primary: true
                            text: qsTr("복사")
                            enabled: !!actionKey
                            onApproved: root.host.copyClipboard(root.selectedId)
                        }
                        ClipAction {
                            theme: root.theme
                            objectName: "clipPin"
                            actionKey: root.detailKey ? JSON.stringify([root.detailKey, root.detail.pinned]) : ""
                            text: root.detail.pinned ? "★" : "☆"
                            Accessible.name: root.detail.pinned ? qsTr("고정 해제") : qsTr("고정")
                            enabled: !!actionKey
                            onApproved: root.host.pinClipboard(root.selectedId, !root.detail.pinned)
                        }
                        ClipAction {
                            theme: root.theme
                            objectName: "clipRemove"
                            actionKey: root.detailKey
                            text: "×"
                            Accessible.name: qsTr("보관함에서 제거")
                            enabled: !!actionKey
                            onApproved: root.host.removeClipboard(root.selectedId)
                        }
                    }
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            font.pixelSize: root.theme.caption
            text: qsTr("메모리 전용 · 자동 붙여넣기 및 다른 앱 기록 관리 없음")
            maximumLineCount: 2
            elide: Text.ElideRight
        }
    }
}
