pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "app-icons" as Artwork
import "../data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather" as Weather

ShellRoot {
    id: root
    Config { id: palette }
    AppLabState {
        id: appLaboratory
        theme: palette
        onConfigurationChanged: Artwork.AppIcons.refreshOverrides()
    }
    Weather.WeatherProvider {
        id: currentWeather
        enabled: palette.weatherEnabled
        latitude: palette.weatherLatitude
        longitude: palette.weatherLongitude
        locationName: palette.weatherLocationName
        units: palette.weatherUnits
    }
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
    TimerState {
        id: countdown
        theme: palette
        onCompleted: wasFocus => {
            Quickshell.execDetached(["notify-send", "-a", "마시멜로 터치", "-i", "org.marshmallow.launcher",
                                     wasFocus ? "집중 시간이 끝났습니다" : "타이머가 끝났습니다"]);
        }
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
            appLab: appLaboratory
            weather: currentWeather
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
        }
    }
}
