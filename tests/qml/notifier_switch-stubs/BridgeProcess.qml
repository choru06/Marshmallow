import QtQml

// Only the native process boundary is substituted. Config's atomic save queue,
// controller state, Loader readiness, and Qt signal delivery remain real.
QtObject {
    property bool running: false
    property int timeoutMs: 45000
    property var commands: []
    signal finished(var result)
    function start(command) {
        if (running) return false;
        commands = commands.concat([command.slice()]);
        running = true;
        return true;
    }
    function complete(result) {
        running = false;
        finished(result);
    }
}
