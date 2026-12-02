pragma Singleton
import QtQml

// In-memory persistence boundary for the REAL Config.qml. No host settings are
// read or written; deferred callbacks exercise rapid successive atomic saves.
QtObject {
    property var files: ({})
    property var writes: []
    property var pending: []
    property bool deferWrites: false
    property bool failWrites: false
    function reset() {
        files = {};
        writes = [];
        pending = [];
        deferWrites = false;
        failWrites = false;
    }
    function write(path, contents, view) {
        const request = {path: path, contents: contents, view: view};
        writes = writes.concat([{path: path, contents: contents}]);
        if (deferWrites) pending = pending.concat([request]);
        else complete(request);
    }
    function complete(request) {
        if (failWrites) {
            request.view.saveFailed(FileViewError.AccessDenied);
            return;
        }
        const next = Object.assign({}, files);
        next[request.path] = request.contents;
        files = next;
        request.view.saved();
    }
    function finishOne() {
        if (!pending.length) return;
        const request = pending[0];
        pending = pending.slice(1);
        complete(request);
    }
}
