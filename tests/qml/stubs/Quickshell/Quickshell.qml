pragma Singleton
import QtQml

// Stand-in for the shell runtime so single components can be exercised on their own.
QtObject {
    property string clipboardText: ""
    property string testLastLaunch: ""
    function iconPath(name, fallback) { return ""; }
    function shellPath(path) { return path; }
    function execDetached(command) {}
}
