// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

StarterWindow {
    id: root
    property string preview: ""
    title: qsTr("산책 초대장")
    StarterScroll {
        id: viewport
        anchors {
            horizontalCenter: parent.horizontalCenter
            top: parent.top
            bottom: parent.bottom
            margins: root.gutter
        }
        width: Math.min(root.readingWidth, parent.width - 2 * root.gutter)
        ColumnLayout {
            width: viewport.availableWidth
            spacing: root.theme.spacing[2]
            MallowLabel {
                theme: root.theme
                text: root.title
                heading: true
                Layout.fillWidth: true
            }
            MallowLabel {
                theme: root.theme
                color: theme.muted
                text: qsTr("이 창에서만 미리 봅니다. 초대장을 보내지 않아요.")
                Layout.fillWidth: true
            }
            MallowLabel {
                theme: root.theme
                text: qsTr("모임 이름")
                font.bold: true
                Layout.fillWidth: true
            }
            MallowField {
                id: name
                objectName: "profileName"
                theme: root.theme
                text: qsTr("토요일 산책")
                placeholderText: qsTr("모임 이름을 입력하세요")
                Accessible.name: qsTr("모임 이름")
                Layout.fillWidth: true
            }
            MallowSwitch {
                id: reminder
                objectName: "notifySwitch"
                theme: root.theme
                text: qsTr("준비물 안내 넣기")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "applyForm"
                theme: root.theme
                text: qsTr("미리 보기")
                primary: true
                enabled: name.text.trim().length > 0
                Layout.fillWidth: true
                onClicked: root.preview = reminder.checked
                    ? qsTr("%1에 초대합니다. 편한 신발과 물을 챙겨 오세요.").arg(name.text.trim())
                    : qsTr("%1에 초대합니다.").arg(name.text.trim())
            }
            MallowCard {
                visible: root.preview !== ""
                theme: root.theme
                implicitHeight: status.implicitHeight + 2 * root.gutter
                Layout.fillWidth: true
                MallowLabel {
                    id: status
                    objectName: "formStatus"
                    anchors.fill: parent
                    anchors.margins: root.gutter
                    theme: root.theme
                    text: root.preview
                }
            }
        }
    }
}
