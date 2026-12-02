// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "Palettes.js" as Palettes
import "weather" as Weather
import "weather/WeatherLogic.js" as WeatherLogic

// Desktop-independent presentation, shared by the native host and its tests.
// The host supplies KConfig and visibility, never commands or automatic geolocation.
Item {
    id: root
    clip: true
    property var configuration: ({})
    property bool presentationActive: true
    property bool systemReducedMotion: false
    property color clockColor: "#ffffff"
    property var weatherTransport: null
    // The host passes the touch shell's settings file; empty means none.
    property url shellSettingsUrl: ""
    readonly property var scenePalette: Palettes.entries[Palettes.indexOf(option("Palette", "Strawberry"))]
    readonly property string mode: ["artwork", "weather", "animation"].includes(option("Mode", "artwork")) ? option("Mode", "artwork") : "artwork"
    readonly property bool portrait: height > width
    readonly property bool active: presentationActive && visible && width > 0 && height > 0
    readonly property bool reducedMotion: option("ReducedMotion", false) || systemReducedMotion
    readonly property bool animated: option("Animated", true)
    // Scene, weather motion and intensity follow the touch shell's choices
    // when FollowShell is on and the shell has saved them; otherwise the
    // plugin's own KConfig applies. The shell's "live" choice can only be
    // honoured with this wallpaper's own consent and location, so without
    // them the plugin's own scene stays.
    readonly property bool followShell: option("FollowShell", true)
    readonly property var shellValues: followShell ? shellSettings.values : ({})
    readonly property bool liveCapable: option("WeatherEnabled", false)
        && WeatherLogic.validCoordinates(option("Latitude", 91), option("Longitude", 181))
        && String(option("LocationName", "")).trim() !== ""
    readonly property string shellScene: shellValues.weatherSceneMode !== undefined ? shellValues.weatherSceneMode : ""
    readonly property bool sceneFromShell: shellScene !== "" && (shellScene !== "live" || liveCapable)
    readonly property bool liveWeather: sceneFromShell ? shellScene === "live" : option("WeatherSource", "manual") === "live"
    readonly property string manualScene: sceneFromShell && shellScene !== "live" ? shellScene : option("ManualScene", "clear")
    readonly property bool sceneAnimated: shellValues.weatherAnimations !== undefined
        ? shellValues.weatherAnimations && shellValues.animationsEnabled !== false : animated
    readonly property bool sceneReducedMotion: reducedMotion || shellValues.reducedMotion === true
    readonly property real sceneIntensity: shellValues.weatherIntensity !== undefined ? shellValues.weatherIntensity / 100 : option("Intensity", 0.65)
    readonly property bool weatherAllowed: mode === "weather" && liveWeather && option("WeatherEnabled", false) && active
    readonly property bool weatherReady: mode === "weather" && (!liveWeather || forecast.dataValid)
    readonly property bool lightClock: clockColor.hslLightness > 0.5
    readonly property color scrimColor: lightClock ? scenePalette.ink : scenePalette.view
    readonly property real scrimOpacity: !option("ProtectClock", true) ? 0 : mode === "artwork" ? (lightClock ? 0.72 : 0)
        : lightClock ? 0.78 : 0.80
    readonly property bool loading: mode === "animation" ? animation.loading : artwork.status === Image.Loading
    readonly property color accentColor: scenePalette.accent
    readonly property alias weather: forecast
    readonly property alias animatedWallpaper: animation

    function option(name, fallback) {
        const value = configuration ? configuration[name] : undefined;
        return value === undefined || value === null ? fallback : value;
    }

    ShellSettings {
        id: shellSettings
        objectName: "wallpaperShellSettings"
        enabled: root.followShell && root.mode === "weather"
        fileUrl: root.shellSettingsUrl
    }
    Weather.WeatherProvider {
        id: forecast
        objectName: "nativeWallpaperWeather"
        enabled: root.weatherAllowed
        latitude: root.option("Latitude", 91)
        longitude: root.option("Longitude", 181)
        locationName: root.option("LocationName", "")
        units: root.option("Units", "celsius")
        transport: root.weatherTransport
    }

    Rectangle { anchors.fill: parent; color: root.scenePalette.view }
    Image {
        id: artwork
        objectName: "wallpaperArtwork"
        anchors.fill: parent
        source: Qt.resolvedUrl("../images/" + root.scenePalette.id + (root.portrait ? "-Portrait.svg" : "-Landscape.svg"))
        sourceSize.width: Math.max(1, Math.ceil(Math.max(width, height * (root.portrait ? 0.625 : 1.6))))
        fillMode: Image.PreserveAspectCrop
        horizontalAlignment: Image.AlignRight
        verticalAlignment: Image.AlignBottom
        asynchronous: true
        cache: false
    }
    Weather.WeatherScene {
        id: scene
        objectName: "nativeWallpaperScene"
        anchors.fill: parent
        visible: root.weatherReady
        scene: WeatherLogic.resolveScene(root.liveWeather ? "live" : root.manualScene, forecast.data)
        isDay: root.liveWeather && forecast.dataValid ? forecast.data.isDay : root.option("ManualDay", true)
        animated: root.sceneAnimated
        reducedMotion: root.sceneReducedMotion
        active: root.active && visible
        intensity: root.sceneIntensity
        colors: ({paper: root.scenePalette.view, card: root.scenePalette.card, tint: root.scenePalette.tint,
                  berry: root.scenePalette.accent, ink: root.scenePalette.ink, secondary: root.scenePalette.secondary})
    }
    Weather.AnimatedWallpaper {
        id: animation
        objectName: "nativeAnimatedWallpaper"
        anchors.fill: parent
        visible: root.mode === "animation"
        source: visible ? root.option("AnimationSource", "") : ""
        active: root.active && visible
        animated: root.animated
        reducedMotion: root.reducedMotion
    }
    // Complementary greeters can use light or dark clock text. A stable tint
    // keeps either readable even over arbitrary video frames or a night scene.
    Rectangle {
        objectName: "wallpaperClockScrim"
        anchors.fill: parent
        color: root.scrimColor
        opacity: root.scrimOpacity
        Accessible.ignored: true
    }
}
