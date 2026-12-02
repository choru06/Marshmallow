import QtQml

QtObject {
    property bool dark: false
    property int launches: 0
    function launch(entry, enabled, flavour) { launches += 1; }
}
