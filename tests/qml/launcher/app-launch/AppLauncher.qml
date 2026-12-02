import QtQml
import Quickshell

QtObject {
    property bool dark: false
    function launch(entry, enabled, flavour) { Quickshell.testLastLaunch = entry.id; }
}
