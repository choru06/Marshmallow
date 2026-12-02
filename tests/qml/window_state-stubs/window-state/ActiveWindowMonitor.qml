pragma Singleton
import QtQml

// Stand-in for Plasma's task model: the active task and the dock's app list.
QtObject {
    property rect activeScreen: Qt.rect(0, 0, 0, 0)
    property bool expanded: false
    property bool fullscreen: false
    property var appIds: []
    property string activeAppId: ""
    function activateApp(id) { return false }
}
