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

    function choose(flavour, dark, radius, reduced) {
        if (!host.selectTheme(flavour, dark, radius, reduced))
            statusText = qsTr("모양을 적용하지 못했습니다.")
        else
            statusText = qsTr("이 창에 적용했습니다.")
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 12
            MallowLabel {
                theme: root.theme
                heading: true
                text: "MallowKit"
                Layout.fillWidth: true
                Layout.margins: 12
            }
            MallowLabel {
                theme: root.theme
                text: qsTr("공통 모양과 입력을 시험해 보세요.")
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
            }
            GridLayout {
                columns: 2
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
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
                MallowButton {
                    theme: root.theme
                    text: root.theme.dark ? qsTr("밝게") : qsTr("어둡게")
                    objectName: "toggleDark"
                    Layout.fillWidth: true
                    onClicked: root.choose(root.theme.flavour, !root.theme.dark, root.theme.radius, root.theme.reducedMotion)
                }
                MallowButton {
                    theme: root.theme
                    text: root.theme.reducedMotion ? qsTr("모션 켜기") : qsTr("모션 줄이기")
                    Layout.fillWidth: true
                    onClicked: root.choose(root.theme.flavour, root.theme.dark, root.theme.radius, !root.theme.reducedMotion)
                }
            }
            MallowCard {
                theme: root.theme
                Layout.fillWidth: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                implicitHeight: samples.implicitHeight + 24
                ColumnLayout {
                    id: samples
                    anchors.fill: parent
                    anchors.margins: 12
                    MallowLabel { theme: root.theme; heading: true; text: qsTr("컨트롤"); Layout.fillWidth: true }
                    MallowField {
                        theme: root.theme
                        placeholderText: qsTr("한글과 숫자를 입력해 보세요")
                        Accessible.name: qsTr("예제 입력")
                        objectName: "sampleField"
                        Layout.fillWidth: true
                    }
                    RowLayout {
                        MallowButton {
                            theme: root.theme
                            text: qsTr("일반")
                            Layout.fillWidth: true
                            onClicked: root.statusText = qsTr("일반 버튼을 눌렀습니다.")
                        }
                        MallowButton {
                            theme: root.theme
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
            Item { Layout.preferredHeight: 12 }
        }
    }
}
