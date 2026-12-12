// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import "../weather" as Weather
import "../weather/WeatherLogic.js" as WeatherLogic
import "WallpaperComposition.js" as Composition
import ".." as Shell

// The standalone session's own wallpaper. ScreenShell puts
// it in an input-transparent WlrLayer.Background window on every output, and
// NativeWallpaperSettings shows the same item as its live preview.
//
//   theme   - soft layered artwork drawn from the current palette (any flavour,
//             custom accent/tint, light or dark), never a fixed picture
//   weather - the shared WeatherScene, following the weather settings
//   media   - a local still image or GIF, cover-filled
//
// The theme artwork fills transparent media pixels and stays visible while a
// file loads or when it cannot be decoded.
Item {
    id: root
    clip: true
    Accessible.ignored: true

    required property var theme
    // Weather.WeatherProvider shared by the shell, or null.
    property var weather: null
    property string mode: theme && theme.wallpaperMode !== undefined ? theme.wallpaperMode : "theme"
    property string scene: theme && theme.wallpaperScene || "hills"
    property string mascot: theme && theme.wallpaperMascot || "right"
    property bool driftEnabled: !theme || theme.wallpaperDrift !== false
    property string mediaPath: theme && theme.wallpaperMediaPath !== undefined ? theme.wallpaperMediaPath : ""
    // False while a maximized/fullscreen window covers the output: every
    // animation stops, the last frame stays.
    property bool presentationActive: true
    // The settings preview draws a smaller copy of the same scene.
    property bool preview: false

    readonly property string effectiveMode: ["theme", "weather", "media"].includes(mode) ? mode : "theme"
    readonly property bool active: presentationActive && visible && width > 0 && height > 0
    readonly property bool reducedMotion: !!theme && theme.reducedMotion === true
    readonly property bool animationsEnabled: !theme || theme.animationsEnabled !== false
    readonly property bool motionAllowed: active && animationsEnabled && !reducedMotion
    // Slow drift of the theme artwork: an ambient motion, so the graphics
    // quality and battery choices that stop ambient motion stop it too.
    readonly property bool driftRunning: motionAllowed && driftEnabled && ambientMotion.ambient
        && effectiveMode === "theme" && scene !== "solid"

    readonly property var media: inspectMedia(mediaPath)
    readonly property bool mediaReady: effectiveMode === "media" && (media.kind === "gif" ? gif.status === Image.Ready
                                                                   : media.kind === "image" && still.status === Image.Ready)
    readonly property bool mediaLoading: effectiveMode === "media" && (media.kind === "gif" ? gif.status === Image.Loading
                                                                     : media.kind === "image" && still.status === Image.Loading)
    readonly property string mediaError: effectiveMode !== "media" ? ""
        : media.error ? media.error
        : media.kind === "gif" && gif.status === Image.Error ? "unreadable"
        : media.kind === "image" && still.status === Image.Error ? "unreadable" : ""
    // One short line for the settings card. Empty when all is well.
    readonly property string statusText: effectiveMode !== "media" ? ""
        : mediaError === "empty" ? "사진을 골라 주세요."
        : mediaError === "format" ? "PNG·JPG·WebP·GIF 사진만 쓸 수 있어요."
        : mediaError === "invalid" ? "이 컴퓨터에 있는 사진 경로를 넣어 주세요."
        : mediaError === "unreadable" ? "사진을 열 수 없어요. 위치와 권한을 확인해 주세요."
        : mediaLoading ? "사진을 불러오는 중…" : ""

    // Weather: the same choices as the weather settings page.
    readonly property var weatherData: weather && weather.dataValid ? weather.data : null
    property int localMinute: minuteOfDay(new Date())
    function minuteOfDay(date) { return date.getHours() * 60 + date.getMinutes(); }
    readonly property int hour: Math.floor(localMinute / 60)
    readonly property var observedDay: weatherData && typeof weatherData.isDay === "boolean" ? weatherData.isDay
        : theme && typeof theme.isDay === "boolean" ? theme.isDay : undefined
    readonly property real daylight: WeatherLogic.daylightForMinute(localMinute, observedDay)
    readonly property bool isDay: daylight >= 0.5
    readonly property string lightLabel: daylight === 0 ? "밤" : daylight === 1 ? "낮"
        : localMinute < 720 ? "새벽빛" : "노을빛"
    readonly property string weatherScene: WeatherLogic.resolveScene(theme ? theme.weatherSceneMode || "live" : "live", weatherData)

    // Palette roles. Each Config flavour, custom colours and the dark palettes
    // supply the same names, so the artwork follows whatever the user picked.
    readonly property color base: role("wallpaper", "#F5C6CD")
    readonly property color paper: role("paper", "#FFF8F8")
    readonly property color card: role("card", "#FFF0F0")
    readonly property color tint: role("tint", "#F5D1D8")
    readonly property color accent: role("berry", "#934358")
    readonly property color ink: role("ink", "#493239")
    readonly property bool dark: !!theme && theme.isDark === true

    function role(name, fallback) {
        const value = theme ? theme[name] : undefined;
        return value !== undefined && value !== null ? value : fallback;
    }
    function blend(first, second, amount) {
        return Qt.rgba(first.r + (second.r - first.r) * amount, first.g + (second.g - first.g) * amount,
                       first.b + (second.b - first.b) * amount, first.a + (second.a - first.a) * amount);
    }
    // Only explicitly chosen local files reach Qt's decoders. A path is encoded
    // segment by segment, so a literal # or ? stays part of the file name.
    function inspectMedia(value) {
        const input = String(value || "");
        if (!input) return {source: "", kind: "", error: "empty"};
        let path = input;
        if (/^file:\/\//i.test(input)) {
            const match = /^file:\/\/(?:localhost)?(\/[^?#]*)$/i.exec(input);
            if (!match) return {source: "", kind: "", error: "invalid"};
            try { path = decodeURIComponent(match[1]); } catch (_) { return {source: "", kind: "", error: "invalid"}; }
        }
        if (path.length > 4096 || !path.startsWith("/") || path.startsWith("//") || /[\x00-\x1f\x7f\\]/.test(path))
            return {source: "", kind: "", error: "invalid"};
        const extension = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
        const kind = extension === "gif" ? "gif" : ["png", "jpg", "jpeg", "webp", "bmp", "svg"].includes(extension) ? "image" : "";
        if (!kind) return {source: "", kind: "", error: "format"};
        try {
            return {source: "file://" + path.split("/").map(encodeURIComponent).join("/"), kind: kind, error: ""};
        } catch (_) {
            // A saved path can still contain an unpaired UTF-16 surrogate.
            return {source: "", kind: "", error: "invalid"};
        }
    }

    Shell.MotionStyle { id: ambientMotion; theme: root.theme; channel: "ambient" }
    Timer {
        objectName: "nativeWallpaperLightClock"
        interval: 5 * 60 * 1000
        repeat: true
        running: root.active && root.effectiveMode === "weather"
        triggeredOnStart: true
        onTriggered: root.localMinute = root.minuteOfDay(new Date())
    }

    // ---- theme artwork -------------------------------------------------
    Item {
        id: artwork
        objectName: "nativeWallpaperTheme"
        anchors.fill: parent
        // Still photos and GIF frames can contain transparent pixels.
        visible: root.effectiveMode !== "weather"
        // At 1920px the fastest moving ridge travels under 2px/s. Sample
        // its 90s cycle independently of the display's refresh rate. Keep
        // the current phase across cover/uncover and power policy changes.
        property int elapsed: 0
        Timer {
            id: driftClock
            objectName: "wallpaperDriftClock"
            interval: 112
            repeat: true
            running: root.driftRunning
            onTriggered: artwork.elapsed = (artwork.elapsed + interval) % 90000
        }
        WallpaperArt {
            anchors.fill: parent
            colors: root
            scene: root.effectiveMode === "theme" ? root.scene : "hills"
            phase: artwork.elapsed / 90000
        }

        // Signature artwork only in theme mode; personal photos retain the
        // plain hills as the fallback for transparent or unavailable pixels.
        readonly property var dessertBounds: Composition.dessertBounds(width, height)
        Loader {
            id: dessert
            objectName: "nativeWallpaperDessert"
            x: root.mascot === "left" ? artwork.width - artwork.dessertBounds.x - width : artwork.dessertBounds.x
            y: artwork.dessertBounds.y
            width: artwork.dessertBounds.width
            height: artwork.dessertBounds.height
            active: root.effectiveMode === "theme" && root.mascot !== "hidden" && width > 0 && height > 0
            sourceComponent: Item {
                id: composition
                Accessible.ignored: true
                Item {
                    width: 320; height: 190
                    transformOrigin: Item.TopLeft
                    scale: composition.width / width
                    WallpaperPuff {
                        objectName: "wallpaperSmallPuff"
                        x: 5; y: 53
                        scale: 0.82
                        rotation: -8
                        sleepy: true
                        lightColor: root.blend(root.card, root.tint, 0.48)
                        middleColor: root.blend(root.tint, root.accent, root.dark ? 0.12 : 0.08)
                        shadeColor: root.blend(root.tint, root.accent, 0.24)
                        highlightColor: root.blend(root.card, root.ink, root.dark ? 0.14 : 0.02)
                        faceColor: root.ink
                        blushColor: root.accent
                        shadowColor: root.dark ? root.paper : root.ink
                    }
                    WallpaperPuff {
                        objectName: "wallpaperLargePuff"
                        x: 140; y: 31
                        scale: 1.08
                        rotation: 5
                        lightColor: root.blend(root.paper, root.card, 0.28)
                        middleColor: root.blend(root.card, root.tint, 0.48)
                        shadeColor: root.blend(root.tint, root.accent, root.dark ? 0.18 : 0.15)
                        highlightColor: root.blend(root.paper, root.ink, root.dark ? 0.20 : 0.0)
                        faceColor: root.ink
                        blushColor: root.accent
                        shadowColor: root.dark ? root.paper : root.ink
                    }
                }
            }
        }
    }

    // ---- weather -------------------------------------------------------
    Loader {
        id: weatherLoader
        objectName: "nativeWallpaperWeatherLoader"
        anchors.fill: parent
        // Default theme and local media need no weather geometry, particles
        // or Canvas objects. Retain an opened scene to preserve elapsed time
        // and accumulated snow across mode switches.
        property bool visited: false
        active: visited || root.effectiveMode === "weather"
        visible: root.effectiveMode === "weather"
        Connections {
            target: root
            function onEffectiveModeChanged() {
                if (root.effectiveMode === "weather") weatherLoader.visited = true;
            }
        }
        sourceComponent: Weather.WeatherScene {
            objectName: "nativeWallpaperWeather"
            scene: root.weatherScene
            isDay: root.isDay
            daylight: root.daylight
            animated: !!root.theme && root.theme.weatherAnimations !== false
                && root.animationsEnabled && ambientMotion.ambient
            reducedMotion: root.reducedMotion
            active: root.active && weatherLoader.visible
            intensity: root.theme && root.theme.weatherIntensity !== undefined ? root.theme.weatherIntensity / 100 : 0.6
            colors: ({paper: root.paper, card: root.card, tint: root.tint, berry: root.accent, ink: root.ink,
                      secondary: root.role("secondary", "#7B5D66")})
        }
    }

    // ---- media ---------------------------------------------------------
    // Changing Image.sourceSize reloads the source, even if its URL is
    // unchanged. Keep the existing resolution cap and preview scale but
    // commit the final size only after a resize burst settles. No source is
    // submitted at a transient zero-sized layout.
    readonly property size targetDecodeSize: Qt.size(Math.max(1, Math.min(3840, Math.ceil(width * (preview ? 2 : 1)))),
                                                     Math.max(1, Math.min(3840, Math.ceil(height * (preview ? 2 : 1)))))
    readonly property bool decodeEnabled: effectiveMode === "media" && !!media.source && width > 0 && height > 0
    property size decodeSize: Qt.size(0, 0)
    readonly property bool decodeReady: decodeEnabled && decodeSize.width > 0 && decodeSize.height > 0
    function commitDecodeSize() {
        if (decodeTimer) decodeTimer.stop();
        if (decodeEnabled && (decodeSize.width !== targetDecodeSize.width || decodeSize.height !== targetDecodeSize.height))
            decodeSize = targetDecodeSize;
    }
    function queueDecodeSize() {
        if (!decodeTimer) return;
        if (!decodeEnabled || (decodeSize.width === targetDecodeSize.width && decodeSize.height === targetDecodeSize.height)) {
            decodeTimer.stop();
            return;
        }
        if (decodeSize.width === 0 || decodeSize.height === 0) commitDecodeSize();
        else decodeTimer.restart();
    }
    onDecodeEnabledChanged: commitDecodeSize()
    onTargetDecodeSizeChanged: queueDecodeSize()
    Component.onCompleted: {
        weatherLoader.visited = effectiveMode === "weather";
        commitDecodeSize();
    }
    Timer {
        id: decodeTimer
        objectName: "nativeWallpaperDecodeTimer"
        interval: 120
        onTriggered: root.commitDecodeSize()
    }
    Image {
        id: still
        objectName: "nativeWallpaperImage"
        anchors.fill: parent
        source: root.decodeReady && root.media.kind === "image" ? root.media.source : ""
        visible: status === Image.Ready
        opacity: 0
        function settle() {
            photoFade.stop();
            opacity = status === Image.Ready ? 1 : 0;
        }
        onStatusChanged: {
            if (status === Image.Ready && root.active && root.motionAllowed && photoFade.duration > 0)
                photoFade.restart();
            else settle();
        }
        Connections {
            target: ambientMotion
            function onSignatureChanged() { still.settle(); }
        }
        Connections {
            target: root
            function onActiveChanged() { if (!root.active) still.settle(); }
        }
        NumberAnimation {
            id: photoFade
            target: still; property: "opacity"
            from: 0; to: 1
            duration: ambientMotion.duration("fade")
            easing.type: Easing.OutCubic
        }
        fillMode: Image.PreserveAspectCrop
        sourceSize: root.decodeSize
        asynchronous: true
        cache: false
        smooth: true
        mipmap: true
    }
    AnimatedImage {
        id: gif
        objectName: "nativeWallpaperGif"
        anchors.fill: parent
        source: root.decodeReady && root.media.kind === "gif" ? root.media.source : ""
        visible: status === Image.Ready
        fillMode: Image.PreserveAspectCrop
        sourceSize: root.decodeSize
        asynchronous: true
        cache: false
        // Reduced motion and "animations off" keep the GIF's current frame.
        paused: !root.motionAllowed
        onStatusChanged: if (status === Image.Ready) playing = true
        onPlayingChanged: {
            // Restart a finite-loop GIF while motion is allowed.
            if (!playing && status === Image.Ready && frameCount > 1 && root.motionAllowed)
                Qt.callLater(function () { if (gif.status === Image.Ready && root.motionAllowed) gif.playing = true; });
        }
    }
}
