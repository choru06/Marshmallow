import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("MallowKit 갤러리")
    width: 560
    height: 700
    property string statusText: qsTr("실행 중인 이 창에만 적용됩니다.")
    readonly property bool pagePresentation: visible
        && visibility !== Window.Hidden && visibility !== Window.Minimized

    function choose(flavour, dark, radius, reduced) {
        if (!host.selectTheme(flavour, dark, radius, reduced))
            statusText = qsTr("모양을 적용하지 못했습니다.")
        else
            statusText = qsTr("이 창에 적용했습니다.")
    }

    MallowConfirmDialog {
        id: confirmation
        objectName: "galleryConfirmDialog"
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(420, parent.width - 32)
        title: qsTr("예제 확인")
        message: qsTr("이 대화상자는 실제 파일이나 설정을 바꾸지 않습니다.")
        confirmationText: qsTr("계속")
        onAccepted: root.statusText = qsTr("계속하기를 선택했습니다.")
        onRejected: root.statusText = qsTr("취소했습니다.")
    }

    MallowPageMotion {
        id: controlsMotion
        objectName: "galleryControlsMotion"
        theme: root.theme
        presentationActive: root.pagePresentation
        active: tabs.currentIndex === 0
    }
    MallowPageMotion {
        id: dialogsMotion
        objectName: "galleryDialogsMotion"
        theme: root.theme
        presentationActive: root.pagePresentation
        active: tabs.currentIndex === 1
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 16
            MallowLabel {
                theme: root.theme
                heading: true
                text: "MallowKit"
                Layout.fillWidth: true
                Layout.margins: 16
            }
            MallowTabBar {
                id: tabs
                objectName: "galleryTabBar"
                theme: root.theme
                Layout.fillWidth: true
                Layout.leftMargin: 16
                Layout.rightMargin: 16
                MallowTabButton {
                    objectName: "tabControls"
                    theme: root.theme
                    text: qsTr("컨트롤")
                }
                MallowTabButton {
                    objectName: "tabDialogs"
                    theme: root.theme
                    text: qsTr("대화상자")
                }
            }
            Item {
                id: pageStack
                Layout.fillWidth: true
                Layout.leftMargin: 16
                Layout.rightMargin: 16
                // Both real page trees stay alive. Reserve the larger page
                // while either transition runs, then shrink the scroll extent.
                implicitHeight: Math.max(controlsPage.visible ? controlsPage.implicitHeight : 0,
                                         dialogsPage.visible ? dialogsPage.implicitHeight : 0)
                clip: true
                ColumnLayout {
                    id: controlsPage
                    objectName: "galleryControlsPage"
                    width: parent.width
                    spacing: 12
                    visible: controlsMotion.active || controlsMotion.running
                    enabled: controlsMotion.active
                    Accessible.ignored: !enabled
                    z: enabled ? 1 : 0
                    opacity: controlsMotion.opacity
                    scale: controlsMotion.scale
                    transformOrigin: Item.Top
                    transform: Translate { x: controlsMotion.x; y: controlsMotion.y }
                    GridLayout {
                        columns: 2
                        Layout.fillWidth: true
                        Repeater {
                            model: [{name:"딸기우유", id:"Strawberry"}, {name:"크림", id:"Cream"},
                                    {name:"라벤더", id:"Lavender"}, {name:"민트", id:"Mint"}]
                            MallowButton {
                                required property var modelData
                                objectName: "palette" + modelData.id
                                theme: root.theme
                                text: modelData.name
                                primary: root.theme.flavour === modelData.id
                                Layout.fillWidth: true
                                onClicked: root.choose(modelData.id, root.theme.dark, root.theme.radius, root.theme.reducedMotion)
                            }
                        }
                        MallowSwitch {
                            theme: root.theme
                            text: qsTr("밤 테마")
                            objectName: "toggleDark"
                            checked: root.theme.dark
                            Layout.columnSpan: 2
                            Layout.fillWidth: true
                            onToggled: root.choose(root.theme.flavour, checked, root.theme.radius, root.theme.reducedMotion)
                        }
                        MallowSwitch {
                            theme: root.theme
                            text: qsTr("모션 줄이기")
                            objectName: "toggleMotion"
                            checked: root.theme.reducedMotion
                            Layout.columnSpan: 2
                            Layout.fillWidth: true
                            onToggled: root.choose(root.theme.flavour, root.theme.dark, root.theme.radius, checked)
                        }
                    }
                    MallowCard {
                        objectName: "sampleRoleCard"
                        theme: root.theme
                        Layout.fillWidth: true
                        implicitHeight: samples.implicitHeight + 32
                        ColumnLayout {
                            id: samples
                            anchors.fill: parent
                            anchors.margins: 16
                            MallowLabel { theme: root.theme; heading: true; text: qsTr("컨트롤"); Layout.fillWidth: true }
                            MallowField {
                                theme: root.theme
                                placeholderText: qsTr("한글과 숫자를 입력해 보세요")
                                Accessible.name: qsTr("예제 입력")
                                objectName: "sampleField"
                                Layout.fillWidth: true
                            }
                            MallowSwitch {
                                objectName: "sampleSwitch"
                                theme: root.theme
                                text: qsTr("예제 스위치")
                                Layout.fillWidth: true
                            }
                            RowLayout {
                                MallowButton {
                                    theme: root.theme
                                    objectName: "samplePlainButton"
                                    text: qsTr("보조")
                                    plain: true
                                    Layout.fillWidth: true
                                    onClicked: root.statusText = qsTr("보조 버튼을 눌렀습니다.")
                                }
                                MallowButton {
                                    theme: root.theme
                                    objectName: "sampleNormalButton"
                                    text: qsTr("일반")
                                    Layout.fillWidth: true
                                    onClicked: root.statusText = qsTr("일반 버튼을 눌렀습니다.")
                                }
                                MallowButton {
                                    theme: root.theme
                                    objectName: "samplePrimaryButton"
                                    text: qsTr("강조")
                                    primary: true
                                    Layout.fillWidth: true
                                    onClicked: root.statusText = qsTr("강조 버튼을 눌렀습니다.")
                                }
                            }
                            MallowButton {
                                theme: root.theme
                                text: qsTr("사용할 수 없음")
                                enabled: false
                                Layout.fillWidth: true
                            }
                            RowLayout {
                                MallowButton {
                                    theme: root.theme
                                    text: "−"
                                    Accessible.name: qsTr("모서리 줄이기")
                                    enabled: root.theme.radius > 8
                                    onClicked: root.choose(root.theme.flavour, root.theme.dark, Math.max(8, root.theme.radius - 4), root.theme.reducedMotion)
                                }
                                MallowLabel {
                                    theme: root.theme
                                    text: qsTr("모서리 %1px").arg(root.theme.radius)
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                }
                                MallowButton {
                                    theme: root.theme
                                    text: "+"
                                    Accessible.name: qsTr("모서리 늘리기")
                                    enabled: root.theme.radius < 40
                                    onClicked: root.choose(root.theme.flavour, root.theme.dark, Math.min(40, root.theme.radius + 4), root.theme.reducedMotion)
                                }
                            }
                            MallowLabel { theme: root.theme; text: root.statusText; Layout.fillWidth: true }
                        }
                    }
                }
                ColumnLayout {
                    id: dialogsPage
                    objectName: "galleryDialogsPage"
                    width: parent.width
                    visible: dialogsMotion.active || dialogsMotion.running
                    enabled: dialogsMotion.active
                    Accessible.ignored: !enabled
                    z: enabled ? 1 : 0
                    opacity: dialogsMotion.opacity
                    scale: dialogsMotion.scale
                    transformOrigin: Item.Top
                    transform: Translate { x: dialogsMotion.x; y: dialogsMotion.y }
                    MallowCard {
                        theme: root.theme
                        Layout.fillWidth: true
                        implicitHeight: dialogSamples.implicitHeight + 32
                        ColumnLayout {
                            id: dialogSamples
                            anchors.fill: parent
                            anchors.margins: 16
                            MallowLabel {
                                theme: root.theme
                                heading: true
                                text: qsTr("확인 대화상자")
                                Layout.fillWidth: true
                            }
                            MallowButton {
                                objectName: "openConfirm"
                                theme: root.theme
                                text: qsTr("예제 대화상자 열기")
                                Layout.fillWidth: true
                                onClicked: confirmation.open()
                            }
                            MallowLabel { theme: root.theme; text: root.statusText; Layout.fillWidth: true }
                        }
                    }
                }
            }
            Item { Layout.preferredHeight: 16 }
        }
    }
}
