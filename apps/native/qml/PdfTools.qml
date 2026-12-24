pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import Marshmallow.Kit 1.0

GridLayout {
    id: tools
    objectName: "pdfEditTools"
    required property var theme
    required property var host
    signal addRequested()
    signal removeRequested()
    signal extractRequested()
    signal rangeRequested()
    signal moveRequested()
    // Measure translated labels before choosing columns. At least two
    // rows on wide screens keeps targets balanced rather than stretched.
    readonly property size cell: {
        let w = theme.target
        let h = theme.target
        for (const button of children) {
            w = Math.max(w, button.implicitWidth)
            h = Math.max(h, button.implicitHeight)
        }
        return Qt.size(Math.ceil(w), Math.ceil(h))
    }
    columns: Math.max(1, Math.min(Math.ceil(children.length / 2),
        Math.floor((width + columnSpacing) / (cell.width + columnSpacing))))
    rowSpacing: theme.spacing[0]
    columnSpacing: theme.spacing[0]

    component EditAction: MallowButton {
        theme: tools.theme
        horizontalPadding: theme.spacing[1]
        verticalPadding: theme.spacing[1]
        Layout.fillWidth: true
        Layout.preferredWidth: tools.cell.width
    }
    EditAction {
        objectName: "pdfMoveEarlier"
        text: qsTr("앞으로")
        Accessible.name: qsTr("페이지를 앞쪽으로 이동")
        enabled: !tools.host.busy && tools.host.index > 0
        onClicked: tools.host.move(-1)
    }
    EditAction {
        objectName: "pdfMoveLater"
        text: qsTr("뒤로")
        Accessible.name: qsTr("페이지를 뒤쪽으로 이동")
        enabled: !tools.host.busy && tools.host.index + 1 < tools.host.count
        onClicked: tools.host.move(1)
    }
    EditAction {
        objectName: "pdfRotate"
        text: qsTr("회전")
        enabled: !tools.host.busy && tools.host.index >= 0
        onClicked: tools.host.rotate()
    }
    EditAction {
        objectName: "pdfAppend"
        text: qsTr("PDF 추가")
        enabled: !tools.host.busy
        onClicked: tools.addRequested()
    }
    EditAction {
        objectName: "pdfExtract"
        text: qsTr("추출")
        enabled: !tools.host.busy && tools.host.index >= 0
        onClicked: tools.extractRequested()
    }
    EditAction {
        objectName: "pdfRemove"
        text: qsTr("제외")
        enabled: !tools.host.busy && tools.host.count > 1
        onClicked: tools.removeRequested()
    }
    EditAction {
        objectName: "pdfUndo"
        text: qsTr("실행 취소")
        enabled: tools.host.canUndo
        onClicked: tools.host.undo()
    }
    EditAction {
        objectName: "pdfRedo"
        text: qsTr("다시 실행")
        enabled: tools.host.canRedo
        onClicked: tools.host.redo()
    }
    EditAction {
        objectName: "pdfRangeExtract"
        text: qsTr("범위 추출")
        enabled: !tools.host.busy && tools.host.count > 0
        onClicked: tools.rangeRequested()
    }
    EditAction {
        objectName: "pdfMoveTo"
        text: qsTr("위치 이동")
        enabled: !tools.host.busy && tools.host.count > 1
        onClicked: tools.moveRequested()
    }
}
