import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ScrollView {
    id: tools
    required property var theme
    required property var host
    required property bool compare
    signal compareRequested()
    signal editingRequested()
    signal saveRequested()
    clip: true
    contentWidth: availableWidth

    ColumnLayout {
        width: tools.availableWidth
        spacing: 8
        MallowLabel {
            theme: tools.theme
            heading: true
            text: qsTr("사진 편집")
            Layout.fillWidth: true
        }
        MallowButton {
            theme: tools.theme
            text: tools.compare ? qsTr("편집 보기") : qsTr("원본 보기")
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: tools.compareRequested()
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: tools.theme
                objectName: "photoUndo"
                text: qsTr("실행 취소")
                Layout.fillWidth: true
                enabled: tools.host.canUndo
                onClicked: { tools.editingRequested(); tools.host.undo() }
            }
            MallowButton {
                theme: tools.theme
                objectName: "photoRedo"
                text: qsTr("다시 실행")
                Layout.fillWidth: true
                enabled: tools.host.canRedo
                onClicked: { tools.editingRequested(); tools.host.redo() }
            }
        }
        MallowButton {
            theme: tools.theme
            objectName: "photoRotate"
            text: qsTr("90° 회전")
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: { tools.editingRequested(); tools.host.rotate() }
        }
        MallowLabel {
            theme: tools.theme
            text: qsTr("가운데 자르기")
            Layout.fillWidth: true
        }
        GridLayout {
            columns: 2
            Layout.fillWidth: true
            Repeater {
                model: [
                    { "label": qsTr("원본 비율"), "value": "original" },
                    { "label": "1:1", "value": "square" },
                    { "label": "4:3", "value": "4:3" },
                    { "label": "16:9", "value": "16:9" }
                ]
                delegate: MallowButton {
                    required property var modelData
                    theme: tools.theme
                    text: modelData.label
                    Layout.fillWidth: true
                    checked: tools.host.ratio === modelData.value
                    enabled: tools.host.ready && !tools.host.busy
                    onClicked: { tools.editingRequested(); tools.host.setRatio(modelData.value) }
                }
            }
        }
        MallowLabel {
            theme: tools.theme
            text: qsTr("밝기") + "  " + tools.host.brightness
            Layout.fillWidth: true
        }
        Slider {
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            from: -100
            to: 100
            stepSize: 5
            value: tools.host.brightness
            enabled: tools.host.ready && !tools.host.busy
            Accessible.name: qsTr("밝기")
            onMoved: { tools.editingRequested(); tools.host.setBrightness(Math.round(value)) }
        }
        MallowButton {
            theme: tools.theme
            text: qsTr("원본으로 초기화")
            enabled: tools.host.ready && !tools.host.busy
            Layout.fillWidth: true
            onClicked: { tools.editingRequested(); tools.host.reset() }
        }
        MallowButton {
            theme: tools.theme
            text: qsTr("복사본 저장")
            primary: true
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: tools.saveRequested()
        }
    }
}
