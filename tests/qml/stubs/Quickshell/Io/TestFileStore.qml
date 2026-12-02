pragma Singleton
import QtQml

// In-memory boundary for REAL Config.qml, matching the relevant native FileView
// semantics: async completion, silent equal-text no-ops, failed writes updating
// the text cache, and dropped callbacks for reentrant operations. No host files
// are accessed. The native source is src/io/fileview.cpp in Quickshell.
QtObject {
    property var files: ({})
    property var writes: []
    property var pending: []
    property var pendingReads: []
    property bool deferWrites: false
    property bool deferReads: false
    property bool failWrites: false
    property bool failReads: false
    property int noopWrites: 0
    property int reentrantOperations: 0
    property int generation: 0
    property var callbacks: ({view: null})
    function reset() {
        files = {};
        writes = [];
        pending = [];
        pendingReads = [];
        deferWrites = false;
        deferReads = false;
        failWrites = false;
        failReads = false;
        noopWrites = 0;
        reentrantOperations = 0;
        generation++;
        callbacks.view = null;
    }
    function request(path, view, serial) {
        const reentrant = callbacks.view === view;
        if (reentrant) reentrantOperations++;
        return {path: path, view: view, serial: serial, generation: generation, dropCompletion: reentrant};
    }
    function current(request) {
        return request.generation === generation && request.view && request.serial === request.view.state.serial;
    }
    function write(path, contents, view, serial) {
        const operation = request(path, view, serial);
        operation.contents = contents;
        writes = writes.concat([{path: path, contents: contents}]);
        if (deferWrites) pending = pending.concat([operation]);
        else if (view.blockWrites) complete(operation);
        else Qt.callLater(() => complete(operation));
    }
    function complete(request) {
        if (!current(request)) return;
        // Native updateState() publishes attempted data even on failure.
        request.view.state.cachedText = request.contents;
        request.view.state.prepared = true;
        request.view.state.writingText = null;
        request.view.state.loading = false;
        if (!failWrites) {
            const next = Object.assign({}, files);
            next[request.path] = request.contents;
            files = next;
        }
        if (request.dropCompletion) return;
        const previous = callbacks.view;
        callbacks.view = request.view;
        if (failWrites) request.view.saveFailed(FileViewError.PermissionDenied);
        else request.view.saved();
        callbacks.view = previous;
    }
    function read(path, view, serial, blocking) {
        const operation = request(path, view, serial);
        if (blocking) completeRead(operation);
        else if (deferReads) pendingReads = pendingReads.concat([operation]);
        else Qt.callLater(() => completeRead(operation));
    }
    function completeRead(request) {
        if (!current(request)) return;
        const exists = Object.prototype.hasOwnProperty.call(files, request.path);
        request.view.state.cachedText = !failReads && exists ? files[request.path] : "";
        request.view.state.prepared = true;
        request.view.state.writingText = null;
        request.view.state.loading = false;
        if (request.dropCompletion) return;
        const previous = callbacks.view;
        callbacks.view = request.view;
        if (failReads) request.view.loadFailed(FileViewError.PermissionDenied);
        else if (!exists) request.view.loadFailed(FileViewError.FileNotFound);
        else request.view.loaded();
        callbacks.view = previous;
    }
    function finishOne() {
        if (!pending.length) return;
        const request = pending[0];
        pending = pending.slice(1);
        complete(request);
    }
    function finishRead() {
        if (!pendingReads.length) return;
        const request = pendingReads[0];
        pendingReads = pendingReads.slice(1);
        completeRead(request);
    }
}
