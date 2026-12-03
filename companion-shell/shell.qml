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
        cache: palette.weatherCache
    }
    Process {
        id: prepareNotifications
        command: ["python3", Quickshell.shellPath("bridge.py"), "prepare-notifications"]
        running: true
    }
    BlurMonitor { id: blurMonitor; wanted: palette.usesBackdropBlur }
    QtObject { id: focusHold; property int count: 0 }
    // The output whose sheet is open; opening a sheet elsewhere closes it.
    QtObject { id: openSheet; property var owner: null }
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
    RemoteState { id: sharedRemote }
    // One player choice for every output. A missing MPRIS service only hides media.
    Loader { id: playerChoice; source: Quickshell.shellPath("MediaState.qml") }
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
            remoteTool: sharedRemote
            sharedMedia: playerChoice.item
            sheetOwner: openSheet
        }
    }
}
