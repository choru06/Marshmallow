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
    // One countdown for the whole shell, shown in every screen's island.
    Scope {
        id: countdown
        property double endsAt: 0
        property int remaining: 0
        property bool finished: false
        // A focus session is a countdown that keeps popups away until it ends.
        property bool focus: false
        property bool quietBefore: false
        readonly property bool running: endsAt > 0
        function startFocus(minutes: int): void {
            if (!focus) quietBefore = palette.doNotDisturb;
            focus = true;
            if (palette.shellNotifications && !palette.doNotDisturb) palette.setOption("doNotDisturb", true);
            start(minutes);
        }
        function endFocus(): void {
            if (!focus) return;
            focus = false;
            if (palette.shellNotifications && palette.doNotDisturb !== quietBefore) palette.setOption("doNotDisturb", quietBefore);
        }
        function start(minutes: int): void {
            finished = false;
            endsAt = Date.now() + minutes * 60000;
            tick();
        }
        function add(minutes: int): void { if (running) { endsAt += minutes * 60000; tick(); } }
        function cancel(): void { endsAt = 0; remaining = 0; finished = false; endFocus(); }
        function tick(): void {
            if (endsAt <= 0) return;
            const left = Math.ceil((endsAt - Date.now()) / 1000);
            if (left > 0) { remaining = left; return; }
            endsAt = 0;
            remaining = 0;
            finished = true;
            const wasFocus = focus;
            endFocus();
            Quickshell.execDetached(["notify-send", "-a", "마시멜로 터치", "-i", "org.marshmallow.launcher",
                                     wasFocus ? "집중 시간이 끝났습니다" : "타이머가 끝났습니다"]);
            clearFinished.restart();
        }
        Timer { interval: 500; running: countdown.running; repeat: true; onTriggered: countdown.tick() }
        Timer { id: clearFinished; interval: 10000; onTriggered: countdown.finished = false }
    }
    Loader {
        id: notifyCenter
        active: palette.shellNotifications
        source: Quickshell.shellPath("NotifyCenter.qml")
        Binding {
            target: notifyCenter.item
            property: "quiet"
            value: palette.doNotDisturb
            when: notifyCenter.item !== null
        }
    }
    SystemClock { id: minuteClock; precision: SystemClock.Minutes }
    CaptureState { id: sharedCapture }
    Variants {
        model: Quickshell.screens
        ScreenShell {
            required property var modelData
            targetScreen: modelData
            theme: palette
            blurAvailable: palette.material === "translucent" && blurMonitor.available
            clock: minuteClock
            shellFocus: focusHold
            shellTimer: countdown
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
            captureTool: sharedCapture
        }
    }
}
