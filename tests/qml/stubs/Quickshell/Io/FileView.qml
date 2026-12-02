import QtQml

QtObject {
    id: view
    property string path: ""
    property bool blockLoading: false
    property bool blockAllReads: false
    property bool preload: true
    property bool printErrors: false
    property bool blockWrites: false
    property bool atomicWrites: false
    // Native FileView guards its notifications while text() blocks. Internal
    // plain-JS state avoids manufacturing QML dependencies during that read.
    property var state: ({cachedText: "", writingText: null, prepared: false, loading: false, serial: 0})
    signal saved()
    signal saveFailed(int error)
    signal loaded()
    signal loadFailed(int error)
    function text() {
        if (!state.prepared) load(blockLoading || blockAllReads);
        return state.cachedText;
    }
    function load(blocking) {
        if (!path) { state.cachedText = ""; state.prepared = true; return; }
        state.loading = true;
        TestFileStore.read(path, view, ++state.serial, blocking);
    }
    function reload() {
        state.prepared = false;
        state.loading = false;
        if (preload) load(false);
    }
    function setText(value) {
        // Native FileView returns without any signal for equal cached text.
        if ((state.writingText === null ? state.cachedText : state.writingText) === value) {
            TestFileStore.noopWrites++;
            return;
        }
        state.writingText = value;
        TestFileStore.write(path, value, view, ++state.serial);
    }
    onPathChanged: reload()
    Component.onCompleted: if (preload && !state.prepared && !state.loading) load(false)
}
