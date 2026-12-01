pragma Singleton
import QtQml

// Stand-in for the shell runtime so single components can be exercised on their own.
QtObject {
    function iconPath(name, fallback) { return ""; }
    function shellPath(path) { return path; }
    function execDetached(command) {}
}
