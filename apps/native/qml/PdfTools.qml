import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

GridLayout {
    id: tools
    required property var theme
    required property var host
    signal addRequested()
    signal removeRequested()
    signal extractRequested()
    signal rangeRequested()
    signal moveRequested()
    columns: width >= 680 ? 5 : 3
    rowSpacing: 6
    columnSpacing: 6
    MallowButton {
        theme: tools.theme
        text: qsTr("앞으로")
        Accessible.name: qsTr("페이지를 앞쪽으로 이동")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.index > 0
        onClicked: tools.host.move(-1)
    }
    MallowButton {
        theme: tools.theme
        text: qsTr("뒤로")
        Accessible.name: qsTr("페이지를 뒤쪽으로 이동")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.index + 1 < tools.host.count
        onClicked: tools.host.move(1)
    }
    MallowButton {
        theme: tools.theme
        objectName: "pdfRotate"
        text: qsTr("회전")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.index >= 0
        onClicked: tools.host.rotate()
    }
    MallowButton {
        theme: tools.theme
        text: qsTr("PDF 추가")
        Layout.fillWidth: true
        enabled: !tools.host.busy
        onClicked: tools.addRequested()
    }
    MallowButton {
        theme: tools.theme
        text: qsTr("추출")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.index >= 0
        onClicked: tools.extractRequested()
    }
    MallowButton {
        theme: tools.theme
        objectName: "pdfRemove"
        text: qsTr("제외")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.count > 1
        onClicked: tools.removeRequested()
    }
    MallowButton {
        theme: tools.theme
        objectName: "pdfUndo"
        text: qsTr("실행 취소")
        Layout.fillWidth: true
        enabled: tools.host.canUndo
        onClicked: tools.host.undo()
    }
    MallowButton {
        theme: tools.theme
        objectName: "pdfRedo"
        text: qsTr("다시 실행")
        Layout.fillWidth: true
        enabled: tools.host.canRedo
        onClicked: tools.host.redo()
    }
    MallowButton {
        theme: tools.theme
        objectName: "pdfRangeExtract"
        text: qsTr("범위 추출")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.count > 0
        onClicked: tools.rangeRequested()
    }
    MallowButton {
        theme: tools.theme
        text: qsTr("위치 이동")
        Layout.fillWidth: true
        enabled: !tools.host.busy && tools.host.count > 1
        onClicked: tools.moveRequested()
    }
}
