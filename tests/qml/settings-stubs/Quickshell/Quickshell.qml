pragma Singleton
import QtQml

QtObject {
    property string clipboardText: ""
    property string testCompositor: ""
    property string testDaemon: ""
    function env(name) {
        if (name === "MARSHMALLOW_DAEMON") return testDaemon;
        if (name === "MARSHMALLOW_COMPOSITOR") return testCompositor;
        return name === "HOME" ? "/nonexistent/marshmallow-test" : "";
    }
    function shellPath(path) {
        return decodeURIComponent(Qt.resolvedUrl("../../../../companion-shell/" + path).toString().replace(/^file:\/\//, ""));
    }
    function iconPath(name, fallback) { return ""; }
    // Detached launches (for example xdg-open of a folder), newest last.
    property var testDetached: []
    function execDetached(command) { testDetached = testDetached.concat([command]); }
}
