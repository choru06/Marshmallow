import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "../../../companion-shell/Format.js" as Format

MallowConfirmDialog {
    id: dialog
    objectName: "filesTrashDialog"
    required property var host
    property string selectedId: ""
    readonly property var selected: host.trashRows.find(row => row.id === selectedId)
    width: parent ? Math.max(0, Math.min(theme.target * 13, parent.width - 2 * theme.spacing[1])) : 0
    height: parent ? Math.max(0, Math.min(theme.target * 12, parent.height - 2 * theme.spacing[1])) : 0
    padding: theme.spacing[1]
    spacing: 0
    title: qsTr("휴지통")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onAboutToShow: selectedId = ""
    onAboutToHide: {
        selectedId = ""
        host.cancelTrashApproval()
    }
    onVisibleChanged: if (visible && presentationRequested) dismissButton.forceActiveFocus()

    Connections {
        target: dialog.host
        function onTrashChanged() {
            // A confirmed name collision keeps its record; an uncertain
            // restore must not select a replacement with the same ID.
            if (dialog.selectedId && !dialog.host.trashRows.some(row => row.id === dialog.selectedId))
                dialog.selectedId = ""
        }
    }
    Shortcut {
        sequence: "F5"
        autoRepeat: false
        enabled: dialog.presentationRequested && dialog.activeFocus && !dialog.host.busy
        onActivated: dialog.refreshTrash()
    }

    function restoreSelected() {
        if (!presentationRequested || host.busy || !selected) return
        const key = selectedId
        const token = host.prepareTrashRestore(key)
        if (!token) return
        dismissButton.forceActiveFocus(Qt.ShortcutFocusReason)
        host.confirmTrashRestore(token, key)
    }

    function chooseStore(store) {
        if (!presentationRequested || host.busy || host.trashStore === store) return
        if (host.selectTrashStore(store)) refreshTrash()
    }

    function refreshTrash() {
        if (!presentationRequested || host.busy) return
        // Move off delegates before listTrash invalidates rows and approvals.
        dismissButton.forceActiveFocus(Qt.ShortcutFocusReason)
        selectedId = ""
        host.listTrash()
    }

    header: Item {
        enabled: dialog.presentationRequested
        implicitHeight: titleRow.implicitHeight + dialog.padding
        RowLayout {
            id: titleRow
            anchors.fill: parent
            anchors.margins: dialog.padding
            anchors.bottomMargin: 0
            spacing: dialog.theme.spacing[1]
            MallowLabel {
                theme: dialog.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: dialog.title
                heading: true
            }
            MallowButton {
                id: refreshButton
                objectName: "filesTrashRefresh"
                verticalPadding: dialog.theme.spacing[1]
                theme: dialog.theme
                text: qsTr("새로고침")
                Accessible.description: qsTr("휴지통 새로고침 (F5)")
                enabled: dialog.presentationRequested && !dialog.host.busy
                onClicked: dialog.refreshTrash()
            }
        }
    }

    contentItem: ColumnLayout {
        id: body
        spacing: dialog.theme.spacing[0]
        RowLayout {
            id: stores
            Layout.fillWidth: true
            spacing: dialog.theme.spacing[0]
            // Divide the room left by the two natural labels over four edges.
            // Do not shrink the user's type or collapse either touch target.
            readonly property real inset: Math.max(0, Math.min(dialog.theme.spacing[1],
                Math.floor((width - spacing - privateStore.contentItem.implicitWidth
                    - standardStore.contentItem.implicitWidth) / 4)))
            MallowButton {
                id: privateStore
                objectName: "filesPrivateTrashStore"
                verticalPadding: dialog.theme.spacing[1]
                horizontalPadding: stores.inset
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("마시멜로 전용")
                primary: dialog.host.trashStore === "private"
                Accessible.description: primary ? qsTr("현재 보관 위치") : ""
                enabled: !dialog.host.busy
                onClicked: dialog.chooseStore("private")
            }
            MallowButton {
                id: standardStore
                objectName: "filesStandardTrashStore"
                verticalPadding: dialog.theme.spacing[1]
                horizontalPadding: stores.inset
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("표준 홈 휴지통")
                primary: dialog.host.trashStore === "standard"
                Accessible.description: !dialog.host.standardTrashAvailable
                    ? qsTr("홈 폴더 안의 데이터 경로가 필요합니다.")
                    : (primary ? qsTr("현재 보관 위치") : "")
                enabled: !dialog.host.busy && dialog.host.standardTrashAvailable
                onClicked: dialog.chooseStore("standard")
            }
        }
        // Keep warnings readable without pushing the selected row or actions
        // behind the footer when the message wraps on a short display.
        ScrollView {
            id: statusView
            objectName: "filesTrashStatusView"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredHeight: status.implicitHeight
            Layout.maximumHeight: Math.max(0, body.height - stores.implicitHeight
                - rows.Layout.minimumHeight - 2 * body.spacing)
            contentWidth: availableWidth
            contentHeight: status.implicitHeight
            clip: true
            rightPadding: statusBar.implicitWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
            ScrollBar.vertical: ScrollBar { id: statusBar }
            focusPolicy: contentHeight > availableHeight ? Qt.StrongFocus : Qt.NoFocus
            MallowLabel {
                id: status
                objectName: "filesTrashStatus"
                width: statusView.availableWidth
                theme: dialog.theme
                text: dialog.host.trashMessage || (dialog.selected
                    ? qsTr("같은 이름의 파일이 있으면 휴지통에 유지합니다.")
                    : qsTr("복원할 파일을 선택하세요."))
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                Accessible.role: Accessible.AlertMessage
                onTextChanged: if (statusView.contentItem) {
                    statusView.contentItem.cancelFlick()
                    statusView.contentItem.contentY = statusView.contentItem.originY
                }
            }
        }
        ListView {
            id: rows
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: currentItem ? currentItem.implicitHeight : dialog.theme.target
            model: dialog.host.trashRows
            spacing: dialog.theme.spacing[0]
            clip: true
            Accessible.name: qsTr("휴지통 파일 목록")
            ScrollBar.vertical: ScrollBar { id: rowsBar }
            // Tab can focus a cached offscreen delegate without moving the
            // viewport. Keep the whole target in view as the status reflows.
            function revealRow() {
                if (!dialog.presentationRequested || !count) return
                const index = activeFocus ? currentIndex
                    : dialog.selectedId ? model.findIndex(row => row.id === dialog.selectedId) : -1
                if (index >= 0) positionViewAtIndex(index, ListView.Contain)
            }
            onHeightChanged: Qt.callLater(revealRow)
            onModelChanged: if (dialog.selectedId) Qt.callLater(revealRow)
            onCurrentIndexChanged: if (activeFocus) Qt.callLater(revealRow)
            delegate: MallowButton {
                id: entry
                required property int index
                required property var modelData
                objectName: "filesTrashRow" + index
                theme: dialog.theme
                width: rows.width
                padding: dialog.theme.spacing[1]
                verticalPadding: dialog.theme.spacing[0]
                rightPadding: Math.max(padding, rowsBar.implicitWidth)
                enabled: !dialog.host.busy
                primary: dialog.selectedId === modelData.id
                text: modelData.name
                Accessible.name: modelData.name
                Accessible.description: modelData.path
                contentItem: ColumnLayout {
                    spacing: dialog.theme.spacing[0]
                    transform: Translate { y: entry.paintedY }
                    MallowLabel {
                        theme: entry.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.NoWrap
                        elide: Text.ElideMiddle
                        color: entry.contentInk
                        text: entry.modelData.path
                    }
                    MallowLabel {
                        theme: entry.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.NoWrap
                        elide: Text.ElideRight
                        font.pixelSize: dialog.theme.caption
                        color: entry.secondaryContentInk
                        text: qsTr("%1 · %2").arg(Format.storageBytes(entry.modelData.size))
                            .arg(Qt.formatDateTime(new Date(entry.modelData.time), "yyyy-MM-dd HH:mm"))
                    }
                }
                onActiveFocusChanged: if (activeFocus && visualFocus) {
                    rows.currentIndex = index
                    Qt.callLater(rows.revealRow)
                }
                onClicked: {
                    dialog.selectedId = modelData.id
                    rows.currentIndex = index
                    Qt.callLater(rows.revealRow)
                }
            }
        }
    }

    footer: Item {
        enabled: dialog.presentationRequested
        implicitHeight: actions.implicitHeight + dialog.padding
        GridLayout {
            id: actions
            anchors.fill: parent
            anchors.margins: dialog.padding
            anchors.topMargin: 0
            columnSpacing: dialog.theme.spacing[1]
            rowSpacing: columnSpacing
            columns: width >= dismissButton.implicitWidth + restoreButton.implicitWidth + columnSpacing ? 2 : 1
            MallowButton {
                id: dismissButton
                objectName: "cancelButton"
                verticalPadding: dialog.theme.spacing[1]
                theme: dialog.theme
                Layout.fillWidth: true
                text: dialog.cancelText
                onClicked: dialog.reject()
            }
            MallowButton {
                id: restoreButton
                objectName: "filesRestoreTrash"
                verticalPadding: dialog.theme.spacing[1]
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("원래 위치에 복원")
                Accessible.description: dialog.selected ? dialog.selected.path : ""
                enabled: !!dialog.selected && !dialog.host.busy
                onClicked: dialog.restoreSelected()
            }
        }
    }
}
