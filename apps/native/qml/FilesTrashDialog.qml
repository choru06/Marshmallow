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
    width: Math.min(620, parent.width - 24)
    height: Math.min(560, parent.height - 24)
    title: qsTr("휴지통")
    cancelText: qsTr("닫기")
    confirmationVisible: false
    onAboutToShow: selectedId = ""

    function chooseStore(store) {
        if (host.trashStore === store || !host.selectTrashStore(store)) return
        selectedId = ""
        host.listTrash()
    }

    contentItem: ColumnLayout {
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                objectName: "filesPrivateTrashStore"
                theme: dialog.theme
                Layout.fillWidth: true
                text: qsTr("마시멜로 전용")
                primary: dialog.host.trashStore === "private"
                Accessible.description: primary ? qsTr("현재 보관 위치") : ""
                enabled: !dialog.host.busy
                onClicked: dialog.chooseStore("private")
            }
            MallowButton {
                objectName: "filesStandardTrashStore"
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
        MallowLabel {
            theme: dialog.theme
            Layout.fillWidth: true
            text: dialog.host.trashMessage || (dialog.selected
                ? qsTr("같은 이름의 파일이 있으면 휴지통에 유지합니다.")
                : qsTr("복원할 파일을 선택하세요."))
            wrapMode: Text.Wrap
            Accessible.role: Accessible.AlertMessage
        }
        ListView {
            id: rows
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: dialog.theme.target
            model: dialog.host.trashRows
            spacing: 4
            clip: true
            Accessible.name: qsTr("휴지통 파일 목록")
            ScrollBar.vertical: ScrollBar {}
            delegate: MallowButton {
                id: entry
                required property int index
                required property var modelData
                objectName: "filesTrashRow" + index
                theme: dialog.theme
                width: rows.width
                enabled: !dialog.host.busy
                primary: dialog.selectedId === modelData.id
                text: modelData.name
                Accessible.name: modelData.name
                Accessible.description: modelData.path
                contentItem: ColumnLayout {
                    spacing: 2
                    MallowLabel {
                        theme: entry.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.NoWrap
                        elide: Text.ElideMiddle
                        text: entry.modelData.path
                    }
                    MallowLabel {
                        theme: entry.theme
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        wrapMode: Text.NoWrap
                        elide: Text.ElideRight
                        text: qsTr("%1 · %2").arg(Format.storageBytes(entry.modelData.size))
                            .arg(Qt.formatDateTime(new Date(entry.modelData.time), "yyyy-MM-dd HH:mm"))
                    }
                }
                onClicked: dialog.selectedId = modelData.id
            }
        }
        MallowButton {
            objectName: "filesRestoreTrash"
            theme: dialog.theme
            Layout.fillWidth: true
            text: qsTr("원래 위치에 복원")
            Accessible.description: dialog.selected ? dialog.selected.path : ""
            enabled: !!dialog.selected && !dialog.host.busy
            onClicked: {
                const key = dialog.selectedId
                const token = dialog.host.prepareTrashRestore(key)
                if (token) dialog.host.confirmTrashRestore(token, key)
            }
        }
    }
}
