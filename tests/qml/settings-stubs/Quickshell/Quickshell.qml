pragma Singleton
import QtQml

QtObject {
    property string clipboardText: ""
    function env(name) { return name === "HOME" ? "/nonexistent/marshmallow-test" : ""; }
    function shellPath(path) {
        return decodeURIComponent(Qt.resolvedUrl("../../../../companion-shell/" + path).toString().replace(/^file:\/\//, ""));
    }
    function iconPath(name, fallback) { return ""; }
}
