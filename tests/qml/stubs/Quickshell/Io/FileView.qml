import QtQml

QtObject {
    property string path: ""
    property bool blockLoading: false
    property bool preload: false
    property bool printErrors: false
    property bool blockWrites: false
    property bool atomicWrites: false
    signal saved()
    signal saveFailed(int error)
    signal loadFailed(int error)
    function text() { return TestFileStore.files[path] || ""; }
    function setText(value) { TestFileStore.write(path, value, this); }
}
