import QtQml

// Explicit completion lets tests interleave edits with successful and failed writes.
QtObject {
    property string path: ""
    property bool preload: false
    property bool blockLoading: false
    property bool blockWrites: false
    property bool atomicWrites: false
    property bool printErrors: false
    property string pendingText: ""
    property string persistedText: ""
    property int writeCount: 0
    signal loaded()
    signal loadFailed(int error)
    signal saveFailed()
    signal saved()
    function text() { return persistedText; }
    function setText(value) { pendingText = value; writeCount++; }
    function finishSave() { persistedText = pendingText; saved(); }
    function failSave() { saveFailed(); }
    // Config reloads after a failed write; the persisted text is already current.
    function reload() { Qt.callLater(loaded); }
}
