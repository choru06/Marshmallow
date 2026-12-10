import QtQml

// Tests explicitly finish streams and the process to exercise either signal order.
QtObject {
    property var command: []
    property var environment: ({})
    property bool running: false
    // Keep the same PID contract as the common Process fixture: this file
    // overlays it in prepare_imports(), including the controls suite.
    property bool pidReady: true
    property var processId: running ? (pidReady ? 1234 : 0) : null
    property bool stdinEnabled: false
    property var writes: []
    function write(data) { writes = writes.concat([data]); }
    property var sentSignals: []
    property QtObject stdout: null
    property QtObject stderr: null
    signal exited(int exitCode, int exitStatus)
    signal started()
    function signal(number) { sentSignals = sentSignals.concat([number]); }
}
