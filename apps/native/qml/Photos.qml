import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 사진")
    width: 1100
    height: 740
    minimumHeight: 480
    readonly property var photoState: host.photos
    readonly property bool wide: width >= 780
    property bool editing: true
    property bool comparing: false
    property bool cropping: false
    property bool folderChosen: false
    onEditingChanged: if (!editing) cropping = false

    function select(index) {
        comparing = false
        cropping = false
        host.selectPhoto(index)
    }
    function chooseFolder() {
        if (folderChosen) changeFolder.open()
        else folderDialog.open()
    }
    FolderDialog {
        id: folderDialog
        title: qsTr("사진 폴더 열기")
        onAccepted: {
            if (root.host.openFolder(selectedFolder)) {
                root.folderChosen = true
                root.comparing = false
                root.cropping = false
            }
        }
    }
    FolderDialog {
        id: saveDialog
        title: qsTr("PNG 복사본을 저장할 폴더")
        onAccepted: root.host.saveCopy(selectedFolder)
    }
    MallowConfirmDialog {
        id: changeFolder
        theme: root.theme
        parent: Overlay.overlay
        width: Math.min(420, parent.width - 32)
        title: qsTr("다른 사진 폴더 열기")
        message: qsTr("현재 폴더의 보정 상태는 초기화됩니다. 필요한 사진은 복사본으로 먼저 저장하세요.")
        confirmationText: qsTr("폴더 선택")
        onAccepted: folderDialog.open()
    }

    Shortcut { sequence: "Ctrl+O"; onActivated: root.chooseFolder() }
    Shortcut { sequence: "Ctrl+Shift+S"; enabled: root.photoState.valid; onActivated: saveDialog.open() }
    Shortcut { sequence: "Left"; enabled: root.photoState.index > 0 && !brightness.activeFocus; onActivated: root.select(root.photoState.index - 1) }
    Shortcut { sequence: "Right"; enabled: root.photoState.index + 1 < root.photoState.count && !brightness.activeFocus; onActivated: root.select(root.photoState.index + 1) }
    Shortcut { sequence: "Escape"; enabled: root.cropping || root.comparing; onActivated: { root.cropping = false; root.comparing = false } }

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
                objectName: "photosOpen"
                text: qsTr("폴더 열기")
                onClicked: root.chooseFolder()
            }
            MallowButton {
                theme: root.theme
                objectName: "photosSave"
                primary: true
                text: qsTr("복사본 저장")
                enabled: root.photoState.valid
                onClicked: {
                    if (root.photoState.folderUrl.toString().length)
                        saveDialog.currentFolder = root.photoState.folderUrl
                    saveDialog.open()
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                text: root.photoState.name || (root.folderChosen ? qsTr("사진 없음") : qsTr("사진 폴더를 열어 주세요"))
                Layout.fillWidth: true
                elide: Text.ElideMiddle
                wrapMode: Text.NoWrap
            }
            MallowLabel {
                theme: root.theme
                text: root.photoState.count ? (root.photoState.index + 1) + " / " + root.photoState.count : ""
                color: root.theme.muted
            }
            MallowButton {
                theme: root.theme
                text: qsTr("보정")
                checkable: true
                checked: root.editing
                enabled: root.photoState.valid
                onClicked: root.editing = checked
            }
        }
        GridLayout {
            columns: root.wide ? 2 : 1
            rowSpacing: 8
            columnSpacing: 10
            Layout.fillHeight: true
            Layout.fillWidth: true
            Rectangle {
                id: canvas
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 100
                color: root.theme.dark ? "#171719" : "#262529"
                radius: Math.min(root.theme.radius, 20)
                clip: true

                Image {
                    id: photo
                    objectName: "photosPreview"
                    anchors.fill: parent
                    anchors.margins: 12
                    fillMode: Image.PreserveAspectFit
                    source: root.comparing ? root.photoState.original : root.photoState.preview
                    cache: false
                    smooth: true
                }
                Column {
                    anchors.centerIn: parent
                    width: parent.width - 32
                    spacing: 12
                    visible: !root.photoState.valid
                    Text {
                        width: parent.width
                        text: root.folderChosen ? qsTr("표시할 사진이 없습니다") : qsTr("사진을 크게, 도구는 작게.")
                        font.family: root.theme.fontFamily
                        font.pixelSize: root.theme.section
                        font.bold: true
                        color: "#FFFFFF"
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                    }
                    Text {
                        width: parent.width
                        text: qsTr("JPG · PNG · WebP · BMP")
                        font.family: root.theme.fontFamily
                        font.pixelSize: root.theme.body
                        color: "#DDDADD"
                        horizontalAlignment: Text.AlignHCenter
                    }
                }
                Rectangle {
                    visible: root.comparing
                    anchors.left: parent.left
                    anchors.top: parent.top
                    anchors.margins: 12
                    width: beforeLabel.implicitWidth + 20
                    height: beforeLabel.implicitHeight + 12
                    radius: 12
                    color: "#151515"
                    Text { id: beforeLabel; anchors.centerIn: parent; text: qsTr("원본"); color: "white" }
                }
                MouseArea {
                    id: cropArea
                    anchors.centerIn: photo
                    width: photo.paintedWidth
                    height: photo.paintedHeight
                    enabled: root.cropping && !root.comparing && root.photoState.valid
                    visible: enabled
                    cursorShape: Qt.CrossCursor
                    property real startX: 0
                    property real startY: 0
                    property real endX: 0
                    property real endY: 0
                    onPressed: mouse => { startX = mouse.x; startY = mouse.y; endX = startX; endY = startY }
                    onPositionChanged: mouse => {
                        endX = Math.max(0, Math.min(width, mouse.x))
                        endY = Math.max(0, Math.min(height, mouse.y))
                    }
                    onReleased: {
                        if (selection.width >= 8 && selection.height >= 8) {
                            root.host.cropPhoto(selection.x / width, selection.y / height,
                                                selection.width / width, selection.height / height)
                            root.cropping = false
                        }
                    }
                    Rectangle {
                        id: selection
                        visible: cropArea.pressed
                        x: Math.min(cropArea.startX, cropArea.endX)
                        y: Math.min(cropArea.startY, cropArea.endY)
                        width: Math.abs(cropArea.endX - cropArea.startX)
                        height: Math.abs(cropArea.endY - cropArea.startY)
                        color: "#22FFFFFF"
                        border.color: "white"
                        border.width: 2
                    }
                }
            }
            ScrollView {
                id: inspector
                visible: root.editing && root.photoState.valid
                Layout.fillHeight: root.wide
                Layout.fillWidth: !root.wide
                Layout.preferredWidth: root.wide ? 270 : -1
                Layout.minimumWidth: root.wide ? 270 : 0
                Layout.preferredHeight: root.wide ? -1 : Math.min(185, root.height * .30)
                contentWidth: availableWidth
                clip: true
                Rectangle {
                    width: inspector.availableWidth
                    height: tools.implicitHeight + 24
                    color: root.theme.view
                    radius: Math.min(root.theme.radius, 20)
                    ColumnLayout {
                        id: tools
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 8
                        MallowLabel { theme: root.theme; heading: true; text: qsTr("보정 도구") }
                        RowLayout {
                            Layout.fillWidth: true
                            MallowLabel { theme: root.theme; text: qsTr("밝기"); Layout.fillWidth: true }
                            MallowLabel { theme: root.theme; text: String(root.photoState.brightness) }
                        }
                        Slider {
                            id: brightness
                            objectName: "photosBrightness"
                            Layout.fillWidth: true
                            from: -100
                            to: 100
                            stepSize: 1
                            value: root.photoState.brightness
                            enabled: !root.comparing
                            Accessible.name: qsTr("밝기")
                            onMoved: root.host.setBrightness(Math.round(value))
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            MallowButton {
                                theme: root.theme
                                text: qsTr("90° 회전")
                                objectName: "photosRotate"
                                Layout.fillWidth: true
                                enabled: !root.comparing
                                onClicked: { root.cropping = false; root.host.rotatePhoto() }
                            }
                            MallowButton {
                                theme: root.theme
                                text: qsTr("자르기")
                                Layout.fillWidth: true
                                checkable: true
                                checked: root.cropping
                                enabled: !root.comparing
                                onClicked: root.cropping = checked
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            visible: root.cropping
                            Layout.fillWidth: true
                            text: qsTr("사진 위에서 남길 영역을 드래그하세요.")
                        }
                        MallowButton {
                            theme: root.theme
                            text: root.comparing ? qsTr("보정본 보기") : qsTr("원본과 비교")
                            objectName: "photosCompare"
                            Layout.fillWidth: true
                            onClicked: { root.cropping = false; root.comparing = !root.comparing }
                        }
                        MallowButton {
                            theme: root.theme
                            text: qsTr("보정 초기화")
                            Layout.fillWidth: true
                            enabled: root.photoState.dirty
                            onClicked: { root.cropping = false; root.comparing = false; root.host.resetPhoto() }
                        }
                        MallowLabel {
                            theme: root.theme
                            text: root.photoState.dimensions + " px · " + qsTr("원본은 변경하지 않습니다.")
                            Layout.fillWidth: true
                            color: root.theme.muted
                        }
                    }
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: root.photoState.count > 0
            MallowButton {
                theme: root.theme
                text: "‹"
                Accessible.name: qsTr("이전 사진")
                enabled: root.photoState.index > 0
                onClicked: root.select(root.photoState.index - 1)
            }
            ListView {
                id: strip
                objectName: "photosFilmstrip"
                Layout.fillWidth: true
                Layout.preferredHeight: 82
                orientation: ListView.Horizontal
                spacing: 6
                clip: true
                model: root.host.photoRows
                currentIndex: root.photoState.index
                onCurrentIndexChanged: if (currentIndex >= 0 && currentIndex < count) positionViewAtIndex(currentIndex, ListView.Contain)
                delegate: MallowButton {
                    required property var modelData
                    required property int index
                    theme: root.theme
                    width: 82
                    height: 78
                    padding: 4
                    checked: index === root.photoState.index
                    Accessible.name: modelData.name
                    onClicked: root.select(index)
                    contentItem: Image {
                        source: modelData.thumb
                        asynchronous: true
                        fillMode: Image.PreserveAspectFit
                    }
                }
            }
            MallowButton {
                theme: root.theme
                text: "›"
                Accessible.name: qsTr("다음 사진")
                enabled: root.photoState.index + 1 < root.photoState.count
                onClicked: root.select(root.photoState.index + 1)
            }
        }
        MallowLabel {
            theme: root.theme
            Layout.fillWidth: true
            text: root.photoState.error || root.photoState.notice || root.photoState.folder
            color: root.theme.muted
            elide: Text.ElideMiddle
            wrapMode: Text.NoWrap
            visible: text.length > 0
            Accessible.name: text
        }
    }
}
