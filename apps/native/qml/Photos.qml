import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 사진")
    width: 1080
    height: 760
    property bool showTools: false
    property bool compare: false
    readonly property bool wide: width >= 780

    FolderDialog {
        id: folderDialog
        title: qsTr("사진 폴더 열기")
        onAccepted: root.host.openFolder(selectedFolder)
    }
    FileDialog {
        id: saveDialog
        title: qsTr("복사본 저장")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("PNG 이미지 (*.png)")]
        defaultSuffix: "png"
        onAccepted: root.host.saveCopy(selectedFile)
    }
    Dialog {
        id: closeDialog
        title: qsTr("저장하지 않은 편집")
        modal: true
        anchors.centerIn: parent
        standardButtons: Dialog.NoButton
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                text: qsTr("편집을 취소하고 사진 앱을 닫을까요?")
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                text: qsTr("계속 편집")
                Layout.fillWidth: true
                onClicked: closeDialog.close()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("편집 취소 후 닫기")
                Layout.fillWidth: true
                onClicked: { root.host.reset(); closeDialog.close(); root.close() }
            }
        }
        onOpened: contentItem.children[1].forceActiveFocus()
    }
    onClosing: event => {
        if (host.busy || host.dirty) {
            event.accepted = false
            if (!host.busy) closeDialog.open()
        }
    }

    Shortcut {
        sequence: StandardKey.Open
        enabled: !root.host.busy && !root.host.dirty
        onActivated: folderDialog.open()
    }
    Shortcut {
        sequence: StandardKey.SaveAs
        enabled: root.host.ready && !root.host.busy
        onActivated: saveDialog.open()
    }
    Shortcut {
        sequence: "Left"
        enabled: root.host.index > 0 && !root.host.busy && !root.host.dirty && !root.showTools
        onActivated: root.host.select(root.host.index - 1)
    }
    Shortcut {
        sequence: "Right"
        enabled: root.host.index + 1 < root.host.photos.length && !root.host.busy && !root.host.dirty && !root.showTools
        onActivated: root.host.select(root.host.index + 1)
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("사진")
                Layout.fillWidth: true
            }
            MallowButton {
                theme: root.theme
                text: qsTr("폴더 열기")
                enabled: !root.host.busy && !root.host.dirty
                onClicked: folderDialog.open()
            }
            MallowButton {
                theme: root.theme
                text: qsTr("편집")
                checkable: true
                checked: root.showTools
                enabled: root.host.ready
                onClicked: root.showTools = checked
            }
        }

        GridLayout {
            columns: root.wide ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            rowSpacing: 8
            columnSpacing: 12

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 8
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: 100
                    color: root.theme.view
                    radius: root.theme.radius
                    clip: true

                    Image {
                        anchors.fill: parent
                        anchors.margins: 8
                        source: root.compare ? root.host.originalUrl : root.host.previewUrl
                        fillMode: Image.PreserveAspectFit
                        cache: false
                        visible: root.host.ready
                        Accessible.name: root.host.filename
                        Accessible.role: Accessible.Graphic
                    }
                    MallowLabel {
                        theme: root.theme
                        anchors.centerIn: parent
                        width: Math.max(0, parent.width - 24)
                        horizontalAlignment: Text.AlignHCenter
                        text: root.host.busy ? qsTr("사진을 여는 중입니다…") : qsTr("폴더를 열어 사진을 둘러보세요.")
                        visible: !root.host.ready
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    MallowButton {
                        theme: root.theme
                        text: qsTr("이전")
                        enabled: !root.host.busy && !root.host.dirty && root.host.index > 0
                        onClicked: root.host.select(root.host.index - 1)
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: root.host.index < 0 ? "—" : (root.host.index + 1) + " / " + root.host.photos.length
                        horizontalAlignment: Text.AlignHCenter
                    }
                    MallowButton {
                        theme: root.theme
                        text: qsTr("다음")
                        enabled: !root.host.busy && !root.host.dirty && root.host.index + 1 < root.host.photos.length
                        onClicked: root.host.select(root.host.index + 1)
                    }
                }

                ListView {
                    id: strip
                    Layout.fillWidth: true
                    Layout.preferredHeight: 92
                    orientation: ListView.Horizontal
                    spacing: 8
                    clip: true
                    model: root.host.photos
                    currentIndex: root.host.index
                    onCurrentIndexChanged: if (currentIndex >= 0) positionViewAtIndex(currentIndex, ListView.Contain)
                    delegate: MallowButton {
                        required property int index
                        required property var modelData
                        theme: root.theme
                        width: 112
                        height: 88
                        padding: 4
                        text: modelData.name
                        Accessible.name: modelData.name
                        enabled: !root.host.busy && !root.host.dirty
                        checked: index === root.host.index
                        contentItem: ColumnLayout {
                            spacing: 2
                            Image {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                source: modelData.thumb
                                asynchronous: true
                                fillMode: Image.PreserveAspectFit
                            }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.name
                                textFormat: Text.PlainText
                                font.pixelSize: root.theme.caption
                                color: parent.parent.contentInk
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                            }
                        }
                        onClicked: root.host.select(index)
                    }
                }
            }

            PhotosTools {
                theme: root.theme
                host: root.host
                compare: root.compare
                onCompareRequested: root.compare = !root.compare
                onSaveRequested: saveDialog.open()
                visible: root.showTools
                Layout.fillWidth: !root.wide
                Layout.preferredWidth: root.wide ? 268 : -1
                Layout.fillHeight: root.wide
                Layout.preferredHeight: root.wide ? -1 : 196
            }
        }

        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            maximumLineCount: 1
            elide: Text.ElideMiddle
            text: root.host.filename ? root.host.filename + " · " + root.host.dimensions : root.host.folder
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            maximumLineCount: 2
            elide: Text.ElideRight
            text: root.host.dirty && !root.host.busy ? qsTr("미저장 편집 · 저장하거나 초기화 후 이동하세요.") + " " + root.host.status : root.host.status
        }
    }
}
