import QtQuick
Item {
    required property var stateModel
    property bool operationBusy: stateModel.busy
    property bool compactMode: false
    property bool settingsMode: false
    signal settingsRequested()
    implicitHeight: 340
    Rectangle { anchors.fill: parent; color: stateModel.theme.card; radius: 16 }
}
