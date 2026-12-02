pragma Singleton
import QtQml

// Stand-in for the shell runtime so single components can be exercised on their own.
QtObject {
    property string clipboardText: ""
    property string testLastLaunch: ""
    function iconPath(name, fallback) { return ""; }
    function shellPath(path) {
        return decodeURIComponent(String(Qt.resolvedUrl("../../../../companion-shell/" + path)).replace(/^file:\/\//, ""));
    }
    function env(name) {
        if (name === "XDG_CONFIG_HOME") return "/test-config";
        if (name === "HOME") return "/test-home";
        return "";
    }
    function execDetached(command) {}
}
