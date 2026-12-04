import QtQuick
import Quickshell
import "motion.js" as Motion
import "design.js" as Design

// A cached raster shadow also works with the Qt Quick software renderer.
Item {
    id: shadow
    required property real cornerRadius
    property var theme: null
    property real depth: 1
    // Callers whose depth changes during a gesture reserve a fixed maximum
    // padding; native input geometry must not resize on every sample.
    property real paddingDepth: depth
    property real strength: theme && typeof theme.shadowStrength === "number" ? Math.max(0, Math.min(100, theme.shadowStrength)) / 100 : 1
    property bool dark: false
    readonly property color tone: dark ? "#09060a" : "#51313c"
    // Keep the surrounding layer geometry steady during a press animation.
    readonly property int padding: Math.ceil((Design.elevation.panel.blur + Design.elevation.panel.y)
                                             * Math.max(1, Math.min(1.5, paddingDepth) * 2 - 1)) + 1
    anchors.fill: parent
    anchors.margins: -padding
    z: -1
    // A press animates depth every frame. The raster follows it in steps of
    // 0.05, a few repaints per press instead of one per frame.
    // Optional real shell trail. The loader lives behind the surface and
    // fits the existing padding; no additional native input or blur mask.
    property real motionBlurStrength: 0
    property real velocityX: 0
    property real velocityY: 0
    readonly property bool gpuTrailAvailable: motionBlurStrength>0 && visible && width>0 && height>0
        && Motion.surfaceGpuBudget(width,height,Screen.devicePixelRatio,1.04)
        && Quickshell.env("MARSHMALLOW_MOTION_BLUR_SHADER")==="1"
        && GraphicsInfo.api!==GraphicsInfo.Software && GraphicsInfo.api!==GraphicsInfo.Unknown
    readonly property var trailVector: Motion.motionBlurVector(velocityX,velocityY,motionBlurStrength,gpuTrailAvailable,padding)
    Loader {
        objectName: "surfaceMotionBlurShader"
        anchors.fill: parent
        enabled: false
        active: shadow.gpuTrailAvailable && Math.hypot(shadow.trailVector[0],shadow.trailVector[1])>0.5
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width,height)
            property vector2d cardSize: Qt.vector2d(Math.max(1,width-2*shadow.padding),Math.max(1,height-2*shadow.padding))
            property real corner: shadow.cornerRadius
            property real displacement: 0
            property vector2d trailVector: Qt.vector2d(shadow.trailVector[0],shadow.trailVector[1])
            property real strength: shadow.motionBlurStrength
            property color ink: shadow.tone
            fragmentShader: Qt.resolvedUrl("shaders/motion-blur.frag.qsb")
            Accessible.ignored: true
        }
    }
    readonly property real paintedDepth: Math.round(Math.max(0, Math.min(1.5, depth)) * 20) / 20
    Canvas {
        id: raster
        objectName: "shadowRaster"
        antialiasing: true
        // Qt repaints a Canvas on every geometry change. A shadow that paints
        // quickly follows every frame of a resize; a costly one (a sheet's)
        // takes this item's size only in throttled steps and is stretched in between.
        property size rasterSize: Qt.size(0, 0)
        width: rasterSize.width
        height: rasterSize.height
        transform: Scale {
            xScale: raster.rasterSize.width > 0 ? shadow.width / raster.rasterSize.width : 1
            yScale: raster.rasterSize.height > 0 ? shadow.height / raster.rasterSize.height : 1
        }
        function syncRaster() {
            rasterSize = Qt.size(Math.max(0, shadow.width), Math.max(0, shadow.height));
            requestPaint();
        }
        // A one-off size change paints at once. During a resize animation a
        // costly raster follows at most every 90 ms, and once more at the final size.
        property bool resizePending: false
        property real paintMs: 0
        property real throttleAboveMs: 4
        property double paintStarted: 0
        onPainted: paintMs = Date.now() - paintStarted
        function resized() {
            if (resizePaint.running) { resizePending = true; return; }
            syncRaster();
            if (paintMs > throttleAboveMs) resizePaint.start();
        }
        Timer {
            id: resizePaint
            interval: 90
            onTriggered: if (raster.resizePending) { raster.resizePending = false; raster.syncRaster(); restart(); }
        }
        Connections {
            target: shadow
            function onWidthChanged() { raster.resized(); }
            function onHeightChanged() { raster.resized(); }
            function onCornerRadiusChanged() { raster.resized(); }
            function onPaintedDepthChanged() { raster.requestPaint(); }
            function onStrengthChanged() { raster.requestPaint(); }
            function onToneChanged() { raster.requestPaint(); }
        }
        onPaint: {
            paintStarted = Date.now();
            const p = getContext("2d");
            p.reset();
            p.clearRect(0, 0, raster.rasterSize.width, raster.rasterSize.height);
            const bodyWidth = raster.rasterSize.width - 2 * shadow.padding;
            const bodyHeight = raster.rasterSize.height - 2 * shadow.padding;
            const elevation = shadow.paintedDepth;
            if (bodyWidth <= 0 || bodyHeight <= 0 || elevation === 0) return;
            // The three elevations share one raster path so a pressed control can
            // interpolate without a shader or a second copy of its contents.
            let low, high, t;
            if (elevation < 0.25) {
                low = {y: 0, blur: 0, opacity: 0};
                high = Design.elevation.pressed;
                t = elevation / 0.25;
            } else if (elevation < 0.55) {
                low = Design.elevation.pressed;
                high = Design.elevation.rest;
                t = (elevation - 0.25) / 0.30;
            } else {
                low = Design.elevation.rest;
                high = Design.elevation.panel;
                t = (elevation - 0.55) / 0.45;
            }
            const blur = low.blur + (high.blur - low.blur) * t;
            const offset = low.y + (high.y - low.y) * t;
            const opacity = (low.opacity + (high.opacity - low.opacity) * t) * Math.max(0, Math.min(1, shadow.strength));
            // Start the penumbra below the top edge so the upper face stays clear.
            const shade = p.createLinearGradient(0, shadow.padding, 0, shadow.padding + Math.max(1, bodyHeight));
            shade.addColorStop(0, Qt.rgba(shadow.tone.r, shadow.tone.g, shadow.tone.b, 0));
            shade.addColorStop(0.45, Qt.rgba(shadow.tone.r, shadow.tone.g, shadow.tone.b, 0.35));
            shade.addColorStop(1, shadow.tone);
            p.fillStyle = shade;
            // Each step adds part of a Gaussian falloff (sum of the nine weights).
            const weightSum = 5.6863;
            for (let layer = 8; layer >= 0; --layer) {
                const spread = layer * blur / 8;
                const r = Math.min(shadow.cornerRadius, bodyWidth / 2, bodyHeight / 2) + spread;
                p.globalAlpha = 1 - Math.pow(1 - opacity, Math.exp(-layer * layer / 38) / weightSum);
                p.beginPath();
                // Keep the upper tangent at or below the top of the surface.
                p.roundedRect(shadow.padding - spread, shadow.padding + Math.max(offset, spread) - spread,
                              bodyWidth + 2 * spread, bodyHeight + 2 * spread, r, r);
                p.fill();
            }
        }
    }
}
