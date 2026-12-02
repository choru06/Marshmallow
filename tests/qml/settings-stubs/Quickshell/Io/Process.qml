import QtQml

// Tests explicitly finish streams and the process to exercise either signal order.
QtObject {
    property var command: []
    property bool running: false
    property QtObject stdout: null
    property QtObject stderr: null
    signal exited(int exitCode, int exitStatus)
    signal started()
}
