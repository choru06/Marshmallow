import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 클립보드")
    width: 940
    height: 720
    minimumHeight: 540
    readonly property bool wide: width >= 760
    property string kind: "all"
    property bool onlyPinned: false
    property bool literal: false
    property string selectedId: ""
    property var rows: []
    property var preview: ({})
    function reload() {
        debounce.stop()
        rows = host.clipboardRows(search.text, kind, onlyPinned, literal)
        if (!rows.some(row => row.id === selectedId)) select("")
        else preview = host.clipboardPreview(selectedId)
    }
    function select(id) {
        selectedId = id
        preview = id ? host.clipboardPreview(id) : ({})
    }
    Component.onCompleted: { host.setClipboardActive(active); reload() }
    onActiveChanged: {
        host.setClipboardActive(active)
        if (!active) select("")
    }
    Connections {
        target: root.host
        function onClipboardChanged() { root.reload() }
        function onClipboardReset() {
            root.select("")
            search.clear()
            root.kind = "all"
            root.onlyPinned = false
            root.literal = false
            debounce.stop()
        }
    }
    Timer {
        id: debounce
        interval: 120
        onTriggered: root.reload()
    }
    Shortcut {
        sequence: StandardKey.Find
        enabled: !clearDialog.visible
        onActivated: search.forceActiveFocus()
    }
    Shortcut {
        sequence: "Ctrl+Shift+V"
        enabled: root.active && !clearDialog.visible
        onActivated: root.host.captureClipboard()
    }
    MallowConfirmDialog {
        id: clearDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(440, parent.width-24)
        title: qsTr("모든 기록 지우기")
        message: qsTr("고정 항목도 지우고 자동 기록을 끕니다. 시스템 클립보드 자체는 유지됩니다.")
        confirmationText: qsTr("지우기")
        onAccepted: root.host.clearClipboardHistory()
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
                text: qsTr("복사 기록")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "clipboardCapture"
                primary: true
                text: qsTr("가져오기")
                Accessible.name: qsTr("현재 시스템 클립보드 기록")
                enabled: root.active
                onClicked: root.host.captureClipboard()
            }
            MallowButton {
                theme: root.theme
                objectName: "clipboardClear"
                text: qsTr("지우기")
                onClicked: clearDialog.open()
            }
        }
        MallowSwitch {
            theme: root.theme
            objectName: "clipboardRecording"
            Layout.fillWidth: true
            text: root.host.clipboardRecording ? qsTr("자동 기록 · 활성 창만") : qsTr("자동 기록 꺼짐")
            checked: root.host.clipboardRecording
            enabled: root.active
            onToggled: root.host.setClipboardRecording(checked)
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: qsTr("메모리 전용 · 최대 15분 · 민감 정보는 기록하지 마세요.")
                + (root.host.clipboardSeconds ? qsTr(" · %1초 남음").arg(root.host.clipboardSeconds) : "")
            maximumLineCount: 2
        }
        RowLayout {
            Layout.fillWidth: true
            MallowField {
                id: search
                theme: root.theme
                objectName: "clipboardSearch"
                Layout.fillWidth: true
                maximumLength: 128
                placeholderText: qsTr("기록 검색")
                Accessible.name: placeholderText
                onTextChanged: if (!inputMethodComposing) debounce.restart()
                onInputMethodComposingChanged: if (!inputMethodComposing) debounce.restart()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("원문")
                primary: root.literal
                Accessible.name: qsTr("원문 일치 검색")
                onClicked: { root.literal = !root.literal; root.reload() }
            }
            MallowButton {
                theme: root.theme
                objectName: "clipboardPinnedFilter"
                text: root.onlyPinned ? "★" : "☆"
                primary: root.onlyPinned
                Accessible.name: qsTr("고정 항목만 보기")
                onClicked: { root.onlyPinned = !root.onlyPinned; root.reload() }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Repeater {
                model: [{key:"all",name:qsTr("전체")},{key:"text",name:qsTr("텍스트")},{key:"image",name:qsTr("이미지")}]
                MallowButton {
                    required property var modelData
                    theme: root.theme
                    Layout.fillWidth: true
                    objectName: "clipboardKind_" + modelData.key
                    text: modelData.name
                    primary: root.kind === modelData.key
                    onClicked: { root.kind = modelData.key; root.reload() }
                }
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            objectName: "clipboardStatus"
            text: root.host.clipboardStatus || qsTr("%1개 기록").arg(root.rows.length)
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            rowSpacing: 6
            columnSpacing: 8
            ListView {
                id: list
                objectName: "clipboardList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 80
                Layout.preferredWidth: root.wide ? 420 : -1
                model: root.rows
                clip: true
                spacing: 4
                reuseItems: true
                ScrollBar.vertical: ScrollBar {}
                delegate: RowLayout {
                    id: row
                    required property var modelData
                    required property int index
                    width: list.width
                    height: implicitHeight
                    MallowButton {
                        theme: root.theme
                        objectName: "clipboardEntry" + row.index
                        Layout.fillWidth: true
                        Layout.preferredWidth: 48
                        text: row.modelData.summary
                        primary: root.selectedId === row.modelData.id
                        Accessible.name: (row.modelData.kind === "image" ? qsTr("이미지") : qsTr("텍스트")) + " · " + text
                        onClicked: root.select(row.modelData.id)
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "clipboardPin" + row.index
                        text: row.modelData.pinned ? "★" : "☆"
                        Accessible.name: row.modelData.pinned ? qsTr("고정 해제") : qsTr("고정")
                        onClicked: root.host.pinClipboard(row.modelData.id, !row.modelData.pinned)
                    }
                }
            }
            MallowCard {
                theme: root.theme
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 96
                Layout.preferredWidth: root.wide ? 480 : -1
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 4
                    MallowLabel {
                        theme: root.theme
                        text: qsTr("미리보기")
                        heading: true
                        Layout.fillWidth: true
                    }
                    ScrollView {
                        id: textView
                        visible: root.preview.kind === "text"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: availableWidth
                        contentHeight: body.implicitHeight
                        clip: true
                        Text {
                            id: body
                            objectName: "clipboardPreviewText"
                            width: textView.availableWidth
                            text: root.preview.text || ""
                            textFormat: Text.PlainText
                            wrapMode: Text.WrapAnywhere
                            color: root.theme.ink
                            font.pixelSize: root.theme.body
                        }
                    }
                    Image {
                        objectName: "clipboardPreviewImage"
                        visible: root.preview.kind === "image"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        source: root.preview.source || ""
                        fillMode: Image.PreserveAspectFit
                        cache: false
                    }
                    MallowLabel {
                        theme: root.theme
                        visible: !root.preview.kind
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        text: qsTr("기록을 선택하세요.")
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        MallowButton {
                            theme: root.theme
                            objectName: "clipboardCopy"
                            Layout.fillWidth: true
                            primary: true
                            text: qsTr("복사")
                            enabled: !!root.preview.kind && root.active
                            onClicked: root.host.copyClipboardEntry(root.selectedId)
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "clipboardRemove"
                            Layout.fillWidth: true
                            text: qsTr("삭제")
                            enabled: !!root.preview.kind
                            onClicked: root.host.removeClipboard(root.selectedId)
                        }
                    }
                }
            }
        }
    }
}
