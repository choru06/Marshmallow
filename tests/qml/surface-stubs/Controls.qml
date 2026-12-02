import QtQuick
Item {
    required property var stateModel
    property bool operationBusy: stateModel.busy
    implicitHeight: 340
    Rectangle { anchors.fill: parent; color: stateModel.theme.card; radius: 16 }
}
