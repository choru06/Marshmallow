pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

ShellRoot {
    id: root
    Config { id: palette }
    Process {
        command: ["python3", Quickshell.shellPath("bridge.py"), "prepare-notifications"]
        running: true
    }
    Process {
        id: blurMonitor
        property bool available: false
        command: ["python3", Quickshell.shellPath("blur-capability.py")]
        running: palette.material === "translucent"
        onRunningChanged: if (!running) available = false
        stdout: SplitParser {
            onRead: line => blurMonitor.available = line.trim() === "1"
        }
    }
    QtObject { id: focusHold; property int count: 0 }
    SystemClock { id: minuteClock; precision: SystemClock.Minutes }
    Variants {
        model: Quickshell.screens
        ScreenShell {
            required property var modelData
            targetScreen: modelData
            theme: palette
            blurAvailable: palette.material === "translucent" && blurMonitor.available
            clock: minuteClock
            shellFocus: focusHold
        }
    }
}
