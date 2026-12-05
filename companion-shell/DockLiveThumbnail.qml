// SPDX-License-Identifier: MIT
// This optional component uses the same installed Plasma/PipeWire QML APIs
// as the native task manager; no bundled plugin or screenshot files.
import QtQuick
import org.kde.taskmanager as TaskManager
import org.kde.pipewire as PipeWire

Item {
    id: thumbnail
    property string windowId: ""
    readonly property bool ready: player.ready
    TaskManager.ScreencastingRequest { id: request; uuid: thumbnail.windowId }
    PipeWire.PipeWireSourceItem {
        id: player
        anchors.fill: parent
        nodeId: request.nodeId
        visible: ready
    }
}
