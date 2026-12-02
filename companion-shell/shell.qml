pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "app-icons" as Artwork
import "weather" as Weather

ShellRoot {
    id: root
    Config { id: palette }
    DeviceState { id: devices }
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
        id: prepareNotifications
        command: ["python3", Quickshell.shellPath("bridge.py"), "prepare-notifications"]
        running: true
    }
    Process {
        id: blurMonitor
        property bool available: false
        command: ["python3", Quickshell.shellPath("blur-capability.py")]
        running: palette.usesBackdropBlur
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
    NotifierState {
        id: notifier
        theme: palette
        deviceState: devices
        preparing: prepareNotifications.running
        serviceLoaded: notifyCenter.item !== null
        serviceReady: notifyCenter.status === Loader.Ready
        serviceFailed: notifyCenter.status === Loader.Error
    }
    Loader {
        id: notifyCenter
        active: notifier.shellEnabled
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
            blurAvailable: palette.usesBackdropBlur && blurMonitor.available
            clock: minuteClock
            shellFocus: focusHold
            shellTimer: countdown
            deviceState: devices
            notificationState: notifier
            appLab: appLaboratory
            weather: currentWeather
            notify: notifyCenter.item
            firstScreen: Quickshell.screens.length > 0 && modelData.name === Quickshell.screens[0].name
            captureTool: sharedCapture
        }
    }
}
