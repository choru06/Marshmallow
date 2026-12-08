// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// A local illustration, independent of weather services and desktop frameworks.
// snowCover is a visual accumulation effect, never a measured snowfall value.
Item {
    id: weather
    clip: true
    Accessible.ignored: true
    property string scene: "clear"
    property bool isDay: true
    // Optional continuous lighting supplied by the standalone local clock.
    // Other consumers retain their exact day/night endpoint behavior.
    property real daylight: isDay ? 1 : 0
    readonly property real light: Number.isFinite(daylight) ? Math.max(0, Math.min(1, daylight)) : (isDay ? 1 : 0)
    readonly property real twilight: 4 * light * (1 - light)
    property bool animated: true
    property bool reducedMotion: false
    property real intensity: 0.55
    property bool active: true
    property var colors: ({paper: "#fff8f8", card: "#fff0f0", tint: "#f5d1d8", berry: "#934358", ink: "#493239", secondary: "#7b5d66"})
    property real snowCover: 0
    property real elapsed: 0
    // Tests and deterministic previews can advance the same scene manually.
    property bool automaticTicks: true
    readonly property string effectiveScene: ["clear", "cloudy", "rain", "snow", "storm", "fog"].includes(scene) ? scene : "clear"
    readonly property real amount: Number.isFinite(intensity) ? Math.max(0, Math.min(1, intensity)) : 0
    readonly property real time: Number.isFinite(elapsed) ? Math.max(0, elapsed) : 0
    readonly property bool motionRunning: active && visible && animated && !reducedMotion && width > 0 && height > 0
    readonly property bool clockRunning: frameClock.running
    readonly property bool wet: effectiveScene === "rain" || effectiveScene === "storm"
    readonly property int rainCount: wet && amount > 0 ? 12 + Math.round(52 * amount) : 0
    readonly property int snowCount: effectiveScene === "snow" && amount > 0 ? 16 + Math.round(48 * amount) : 0
    readonly property int particleCount: rainCount + snowCount
    readonly property real visibleSnow: effectiveScene === "snow" ? Math.max(0.08, snowCover) : snowCover
    readonly property color paper: colors && colors.paper || "#fff8f8"
    readonly property color card: colors && colors.card || "#fff0f0"
    readonly property color tint: colors && colors.tint || "#f5d1d8"
    readonly property color berry: colors && colors.berry || "#934358"
    readonly property color ink: colors && colors.ink || "#493239"
    readonly property color secondary: colors && colors.secondary || "#7b5d66"
    readonly property color nightBase: "#20253b"
    readonly property color frost: "#f4f8ff"
    readonly property color sunlight: "#f3d7a5"
    readonly property real warmLight: twilight * (effectiveScene === "clear" ? 0.24
        : effectiveScene === "cloudy" ? 0.16 : 0.06)
    readonly property color dayCloud: blend(paper, secondary, effectiveScene === "storm" ? 0.40 : wet ? 0.22 : 0.04)
    readonly property color nightCloud: blend(nightBase, tint, effectiveScene === "storm" ? 0.22 : 0.36)
    // All color changes happen on clock/observation updates, not frame ticks.
    // Preserve original palette endpoints and keep cloudy/wet skies subdued.
    readonly property color skyTop: blend(blend(nightBase, berry, 0.12),
        blend(paper, effectiveScene === "clear" ? tint : secondary, effectiveScene === "clear" ? 0.12 : 0.18), light)
    readonly property color skyBottom: blend(blend(blend(nightBase, secondary, 0.30),
        blend(card, tint, effectiveScene === "snow" ? 0.25 : 0.42), light), sunlight, warmLight)
    readonly property color cloudTone: blend(blend(nightCloud, dayCloud, light), sunlight, warmLight * 0.5)
    readonly property color cloudLight: blend(blend(blend(nightCloud, paper, 0.08), paper, light), sunlight, warmLight * 0.7)
    readonly property color rainTone: blend(blend(paper, tint, 0.30), blend(secondary, berry, 0.20), light)
    readonly property color groundTone: blend(blend(nightBase, tint, 0.18), blend(tint, paper, 0.45), light)
    readonly property color snowTone: blend(blend(frost, tint, 0.24), frost, light)

    function blend(first, second, amount) {
        return Qt.rgba(first.r + (second.r - first.r) * amount,
                       first.g + (second.g - first.g) * amount,
                       first.b + (second.b - first.b) * amount,
                       first.a + (second.a - first.a) * amount);
    }
    function seed(index, salt) {
        const value = Math.sin((index + 1) * 12.9898 + salt * 78.233) * 43758.5453;
        return value - Math.floor(value);
    }
    function advance(seconds) {
        if (!motionRunning || !Number.isFinite(seconds) || seconds <= 0) return false;
        const step = Math.min(60, seconds);
        elapsed = (time + step) % 86400;
        if (effectiveScene === "snow") snowCover = Math.min(1, snowCover + amount * 0.014 * step);
        else if (snowCover > 0) snowCover = Math.max(0, snowCover - (wet ? 0.024 : 0.010) * step);
        return true;
    }
    onSnowCoverChanged: {
        if (!Number.isFinite(snowCover)) snowCover = 0;
        else if (snowCover < 0 || snowCover > 1) snowCover = Math.max(0, Math.min(1, snowCover));
    }

    Timer {
        id: frameClock
        objectName: "weatherClock"
        interval: 34
        repeat: true
        running: weather.automaticTicks && weather.motionRunning
        onTriggered: weather.advance(interval / 1000)
    }

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: weather.skyTop }
            GradientStop { position: 1; color: weather.skyBottom }
        }
    }

    Repeater {
        model: weather.light < 1 ? 34 : 0
        Rectangle {
            required property int index
            readonly property real sparkle: weather.seed(index, 4)
            x: weather.seed(index, 1) * weather.width
            y: weather.seed(index, 2) * weather.height * 0.70
            width: 1 + sparkle * 2.2
            height: width
            radius: width / 2
            color: weather.paper
            opacity: (1 - weather.light) * ((weather.effectiveScene === "clear" ? 0.56 : 0.23) + sparkle * 0.20)
            antialiasing: true
        }
    }

    Item {
        id: celestial
        objectName: "weatherCelestial"
        x: weather.width * 0.73 - width / 2
        y: weather.height * 0.22 - height / 2
        width: Math.max(48, Math.min(140, Math.min(weather.width, weather.height) * 0.19))
        height: width
        // The sun/moon illustration changes at the midpoint. Fade it away
        // there so the silhouette does not visibly pop between the two.
        opacity: (weather.effectiveScene === "storm" ? 0.12 : weather.wet || weather.effectiveScene === "fog" ? 0.30 : 0.95)
            * Math.min(1, Math.abs(weather.light - 0.5) * 4)
        Rectangle {
            anchors.centerIn: parent
            width: parent.width * 1.65
            height: width
            radius: width / 2
            color: weather.isDay ? weather.sunlight : weather.paper
            opacity: weather.isDay ? 0.11 : 0.025
        }
        Rectangle {
            anchors.centerIn: parent
            width: parent.width * 1.35
            height: width
            radius: width / 2
            color: weather.isDay ? weather.sunlight : weather.paper
            opacity: weather.isDay ? 0.15 : 0.035
        }
        Item {
            anchors.fill: parent
            rotation: weather.time * 0.45
            visible: weather.isDay
            Repeater {
                model: 8
                Item {
                    required property int index
                    anchors.fill: parent
                    rotation: index * 45
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: -parent.height * 0.14
                        width: 3
                        height: parent.height * 0.10
                        radius: 1.5
                        color: weather.sunlight
                        opacity: 0.65
                    }
                }
            }
        }
        Canvas {
            id: orb
            anchors.fill: parent
            antialiasing: true
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            Connections {
                target: weather
                function onIsDayChanged() { orb.requestPaint(); }
                function onPaperChanged() { orb.requestPaint(); }
                function onSunlightChanged() { orb.requestPaint(); }
            }
            onPaint: {
                const p = getContext("2d");
                p.reset();
                p.clearRect(0, 0, width, height);
                p.fillStyle = weather.isDay ? weather.sunlight : weather.paper;
                p.beginPath();
                p.arc(width / 2, height / 2, width * 0.42, 0, Math.PI * 2);
                p.fill();
                if (!weather.isDay) {
                    p.globalCompositeOperation = "destination-out";
                    p.beginPath();
                    p.arc(width * 0.69, height * 0.32, width * 0.38, 0, Math.PI * 2);
                    p.fill();
                }
            }
        }
    }

    Canvas {
        id: distantGround
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        width: Math.min(1440, weather.width)
        height: Math.min(220, weather.height * 0.25)
        transform: Scale { xScale: weather.width / Math.max(1, distantGround.width) }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections {
            target: weather
            function onGroundToneChanged() { distantGround.requestPaint(); }
            function onSkyBottomChanged() { distantGround.requestPaint(); }
        }
        onPaint: {
            const p = getContext("2d");
            p.reset();
            p.clearRect(0, 0, width, height);
            p.fillStyle = weather.blend(weather.groundTone, weather.skyBottom, 0.42);
            p.beginPath();
            p.moveTo(0, height * 0.50);
            p.bezierCurveTo(width * 0.18, height * 0.05, width * 0.32, height * 0.20, width * 0.52, height * 0.57);
            p.bezierCurveTo(width * 0.72, height * 0.92, width * 0.85, height * 0.18, width, height * 0.44);
            p.lineTo(width, height);
            p.lineTo(0, height);
            p.closePath();
            p.fill();
            p.fillStyle = weather.groundTone;
            p.beginPath();
            p.moveTo(0, height * 0.72);
            p.bezierCurveTo(width * 0.23, height * 1.06, width * 0.42, height * 0.32, width * 0.64, height * 0.70);
            p.bezierCurveTo(width * 0.84, height * 1.02, width * 0.91, height * 0.61, width, height * 0.68);
            p.lineTo(width, height);
            p.lineTo(0, height);
            p.closePath();
            p.fill();
        }
    }

    Canvas {
        id: thunder
        visible: weather.effectiveScene === "storm"
        x: weather.width * 0.63
        y: weather.height * 0.34
        width: Math.max(26, Math.min(60, weather.width * 0.08))
        height: width * 1.65
        opacity: 0.40 + 0.15 * weather.light
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections { target: weather; function onSunlightChanged() { thunder.requestPaint(); } }
        onPaint: {
            const p = getContext("2d");
            p.reset();
            p.clearRect(0, 0, width, height);
            p.fillStyle = weather.sunlight;
            p.beginPath();
            p.moveTo(width * 0.53, 0);
            p.lineTo(width * 0.12, height * 0.54);
            p.lineTo(width * 0.45, height * 0.54);
            p.lineTo(width * 0.30, height);
            p.lineTo(width * 0.91, height * 0.38);
            p.lineTo(width * 0.58, height * 0.38);
            p.closePath();
            p.fill();
        }
    }

    Repeater {
        model: weather.effectiveScene === "clear" ? 3 : weather.effectiveScene === "fog" ? 4 : 6
        Canvas {
            id: cloud
            required property int index
            readonly property real placement: weather.seed(index, 8)
            width: Math.max(110, Math.min(380, weather.width * (0.25 + placement * 0.18)))
            height: width * 0.38
            x: weather.width * (weather.seed(index, 7) * 1.15 - 0.10) - width * 0.20 + Math.sin(weather.time / (45 + index * 9) + index) * weather.width * 0.045
            y: weather.height * (0.10 + weather.seed(index, 9) * (weather.effectiveScene === "clear" ? 0.35 : 0.26))
            opacity: (weather.effectiveScene === "clear" ? 0.42 : weather.effectiveScene === "fog" ? 0.28 : 0.84) * (0.7 + placement * 0.3)
            antialiasing: true
            onWidthChanged: requestPaint()
            onHeightChanged: requestPaint()
            Connections {
                target: weather
                function onCloudToneChanged() { cloud.requestPaint(); }
                function onCloudLightChanged() { cloud.requestPaint(); }
            }
            onPaint: {
                const p = getContext("2d");
                p.reset();
                p.clearRect(0, 0, width, height);
                const shade = p.createLinearGradient(0, 0, 0, height);
                shade.addColorStop(0, weather.cloudLight);
                shade.addColorStop(1, weather.cloudTone);
                p.fillStyle = shade;
                p.beginPath();
                p.moveTo(width * 0.19, height * 0.87);
                p.bezierCurveTo(-width * 0.01, height * 0.87, -width * 0.01, height * 0.39, width * 0.22, height * 0.38);
                p.bezierCurveTo(width * 0.23, -height * 0.02, width * 0.57, -height * 0.02, width * 0.64, height * 0.29);
                p.bezierCurveTo(width * 0.86, height * 0.12, width * 0.99, height * 0.43, width * 0.87, height * 0.60);
                p.bezierCurveTo(width * 1.06, height * 0.74, width * 0.88, height * 0.92, width * 0.70, height * 0.87);
                p.closePath();
                p.fill();
            }
        }
    }

    Item {
        id: rainfall
        anchors.fill: parent
        Repeater {
            model: weather.rainCount
            Rectangle {
                required property int index
                readonly property real offset: weather.seed(index, 12)
                readonly property real phase: (offset + weather.time * (0.32 + weather.amount * 0.24) * (0.65 + weather.seed(index, 14) * 0.55)) % 1
                x: ((weather.seed(index, 11) + phase * 0.045) % 1) * weather.width
                y: -height + phase * (weather.height * 0.90 + height)
                width: 1.1 + offset * 1.0
                height: 10 + offset * 10 + weather.amount * 8
                radius: width / 2
                rotation: 16
                color: weather.rainTone
                opacity: 0.22 + offset * 0.23
                antialiasing: true
            }
        }
    }

    Item {
        anchors.fill: parent
        Repeater {
            model: weather.snowCount
            Item {
                id: flake
                required property int index
                readonly property real offset: weather.seed(index, 22)
                readonly property real phase: (offset + weather.time * (0.045 + weather.seed(index, 23) * 0.038)) % 1
                readonly property bool crystal: index % 5 === 0
                width: crystal ? 7 + offset * 4 : 2.4 + offset * 3.6
                height: width
                x: weather.seed(index, 21) * weather.width + Math.sin(weather.time * (0.2 + offset * 0.15) + index * 2) * Math.min(26, weather.width * 0.04)
                y: -height + phase * (weather.height + height)
                rotation: weather.time * (offset * 12 - 6)
                opacity: 0.56 + offset * 0.38
                Rectangle {
                    anchors.fill: parent
                    radius: width / 2
                    color: weather.snowTone
                    visible: !flake.crystal
                }
                Repeater {
                    model: flake.crystal ? 3 : 0
                    Rectangle {
                        required property int index
                        anchors.centerIn: parent
                        width: 1.2
                        height: flake.height
                        radius: 0.6
                        rotation: index * 60
                        color: weather.snowTone
                        antialiasing: true
                    }
                }
            }
        }
    }

    Repeater {
        model: weather.effectiveScene === "fog" ? 5 : 0
        Rectangle {
            required property int index
            x: -weather.width * 0.12 + Math.sin(weather.time / (24 + index * 7) + index) * weather.width * 0.08
            y: weather.height * (0.30 + index * 0.12)
            width: weather.width * 1.25
            height: Math.max(20, weather.height * 0.08)
            radius: height / 2
            opacity: 0.12 + 0.22 * weather.light
            gradient: Gradient {
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.5; color: weather.paper }
                GradientStop { position: 1; color: "transparent" }
            }
        }
    }

    Repeater {
        model: weather.wet && weather.amount > 0 ? 8 : 0
        Canvas {
            id: ripple
            required property int index
            readonly property real phase: (weather.seed(index, 30) + weather.time * 0.46) % 1
            width: 56
            height: 14
            scale: 0.2 + phase * 0.8
            x: weather.seed(index, 31) * Math.max(0, weather.width - width)
            y: weather.height * (0.91 + weather.seed(index, 32) * 0.06)
            opacity: (1 - phase) * 0.30 * weather.amount
            antialiasing: true
            Connections { target: weather; function onRainToneChanged() { ripple.requestPaint(); } }
            onPaint: {
                const p = getContext("2d");
                p.reset();
                p.clearRect(0, 0, width, height);
                p.strokeStyle = weather.rainTone;
                p.lineWidth = 1.2;
                p.beginPath();
                p.moveTo(width / 2, 1);
                p.bezierCurveTo(width * 0.82, 1, width - 1, height * 0.28, width - 1, height / 2);
                p.bezierCurveTo(width - 1, height * 0.72, width * 0.82, height - 1, width / 2, height - 1);
                p.bezierCurveTo(width * 0.18, height - 1, 1, height * 0.72, 1, height / 2);
                p.bezierCurveTo(1, height * 0.28, width * 0.18, 1, width / 2, 1);
                p.closePath();
                p.stroke();
            }
        }
    }

    Canvas {
        id: snowBank
        objectName: "weatherSnowBank"
        anchors.left: parent.left
        anchors.bottom: parent.bottom
        width: Math.min(1440, weather.width)
        height: Math.min(180, weather.height * 0.20)
        visible: weather.visibleSnow > 0
        transform: Scale { xScale: weather.width / Math.max(1, snowBank.width) }
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        Connections {
            target: weather
            function onVisibleSnowChanged() { snowBank.requestPaint(); }
            function onSnowToneChanged() { snowBank.requestPaint(); }
        }
        onPaint: {
            const p = getContext("2d");
            p.reset();
            p.clearRect(0, 0, width, height);
            const depth = height * weather.visibleSnow * 0.84;
            const top = height - depth;
            p.fillStyle = weather.snowTone;
            p.beginPath();
            p.moveTo(0, top + depth * 0.15);
            p.bezierCurveTo(width * 0.10, top - depth * 0.10, width * 0.21, top + depth * 0.46, width * 0.34, top + depth * 0.18);
            p.bezierCurveTo(width * 0.51, top - depth * 0.21, width * 0.57, top + depth * 0.38, width * 0.74, top + depth * 0.15);
            p.bezierCurveTo(width * 0.86, top - depth * 0.08, width * 0.94, top + depth * 0.16, width, top);
            p.lineTo(width, height);
            p.lineTo(0, height);
            p.closePath();
            p.fill();
        }
    }
}
