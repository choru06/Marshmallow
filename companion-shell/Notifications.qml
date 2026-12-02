pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// Everything that has arrived and was not dismissed, newest first.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property var center: stateModel.notify
    readonly property var notes: center ? center.list : []
    implicitHeight: Math.max(190, Math.min(520, list.contentHeight + 60))

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        ListView {
            id: list
            objectName: "notificationHistory"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            // Only displaced rows animate: the dragged card stays under the finger.
            displaced: Transition {
                NumberAnimation {
                    properties: "y"
                    duration: page.theme.motionEnabled && page.theme.reducedMotion !== true && page.theme.travel > 0 ? page.theme.duration(220) : 0
                    easing.type: Easing.OutCubic
                }
            }
            model: page.notes
            ScrollIndicator.vertical: ScrollIndicator {}
            delegate: ToastCard {
                required property var modelData
                width: list.width
                theme: page.theme
                center: page.center
                note: modelData
                when: page.center.age(modelData, page.stateModel.clock.date)
                onCloseRequested: modelData.dismiss()
                onSwiped: modelData.dismiss()
                onActivated: page.stateModel.page = ""
            }
            Mascot {
                id: resting
                visible: list.count === 0
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.max(0, parent.height / 2 - height - 8)
                theme: page.theme
                mood: "sleep"
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.top: resting.bottom
                anchors.topMargin: 12
                visible: list.count === 0
                text: "새 알림이 없습니다."
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.body
            }
        }
        TouchButton {
            theme: page.theme
            Layout.fillWidth: true
            visible: list.count > 0
            text: "모두 지우기"
            onClicked: page.center.clearAll()
        }
    }
}
