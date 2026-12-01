import QtQml

QtObject {
    property string path: ""
    property bool blockLoading: false
    property bool preload: false
    property bool printErrors: false
    function text() { return ""; }
}
