import QtQuick
import Quickshell
import "motion.js" as Motion
import "ShadowLighting.js" as Lighting
import "mallow-kit/MaterialFinishPolicy.js" as FinishPolicy

// Default: cached raster shadow. Opt-in: scene-graph rounded gradient geometry.
Item {
    id: shadow
    required property real cornerRadius
    property var theme: null
    property real depth: 1
    // Callers whose depth changes during a gesture reserve a fixed maximum
    // padding; native input geometry must not resize on every sample.
    property real paddingDepth: depth
    property real strength: theme && typeof theme.shadowStrength === "number" && isFinite(theme.shadowStrength) ? Math.max(0, Math.min(100, theme.shadowStrength)) / 100 : 1
    property bool dark: false
    readonly property var lightRgb: Lighting.shadowRgb(theme ? theme.berry : null,
        dark, !!theme && theme.highContrast === true)
    readonly property color tone: Qt.rgba(lightRgb[0], lightRgb[1], lightRgb[2], 1)
    readonly property string graphics: theme ? (theme.effectiveGraphicsQuality || theme.graphicsQuality || "balanced") : "balanced"
    // Keep the surrounding layer geometry steady during a press animation.
    readonly property int padding: Lighting.paddingFor(paddingDepth)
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
    readonly property bool paintPresented: FinishPolicy.presented(visible, !!Window.window
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized)
    readonly property bool trailPolicyAllowed: Lighting.trailAllowed(theme, graphics,
        paintPresented,
        motionBlurStrength)
    readonly property bool gpuTrailAvailable: trailPolicyAllowed && width>0 && height>0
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
    // A caller that animates its own size sets this for the length of that
    // animation. The cached raster stretches throughout the hold, including
    // large geometry/radius changes, then repaints at the final size.
    property bool holdRaster: false
    readonly property real paintedDepth: Math.round(Lighting.bounded(depth, 0, 0, 1.5) * 20) / 20
    readonly property bool rasterRequested: FinishPolicy.shadowRaster(paintPresented, graphics, strength, paintedDepth)
        && width > 2 * padding && height > 2 * padding
    // No Canvas or texture upload on the experimental scene-graph path.
    property bool sceneGraphEnabled: !!theme && theme.sceneGraphShadows === true
    function elevationValues(elevation, reservedPadding) {
        return Lighting.elevationValues(elevation, strength,
            reservedPadding === undefined ? padding : reservedPadding);
    }
    // An invisible or zero-strength shadow has no first-use allocation.
    // Keep the current backend's cache across hiding and policy changes.
    // A backend change while hidden is deferred until it has actual work.
    readonly property var graphValues: sceneGraphEnabled
        && FinishPolicy.shadowRaster(paintPresented, graphics, strength, depth)
        && width > 2 * padding && height > 2 * padding ? elevationValues(depth) : null
    readonly property var requestedRenderer: sceneGraphEnabled
        ? (graphValues && graphValues.opacity > 0 ? sceneGraphComponent : null)
        : (rasterRequested ? rasterComponent : null)
    function queueRenderer() {
        if (!renderer || !rendererTurn) return;
        if (!requestedRenderer || renderer.sourceComponent === requestedRenderer) {
            rendererTurn.stop();
            return;
        }
        if (!rendererTurn.running) rendererTurn.start();
    }
    function loadRenderer() {
        const target = requestedRenderer;
        if (!target || renderer.sourceComponent === target) return;
        // Re-read the live request on delivery, not the mode that queued us.
        renderer.sourceComponent = target;
    }
    onRequestedRendererChanged: queueRenderer()
    Component.onCompleted: queueRenderer()
    Timer {
        id: rendererTurn
        interval: 0
        onTriggered: shadow.loadRenderer()
    }
    Loader {
        id: renderer
        objectName: "shadowRenderer"
        sourceComponent: null
        // Never show a cached backend that no longer owns the selected mode.
        visible: shadow.requestedRenderer !== null && sourceComponent === shadow.requestedRenderer
    }
    Component {
        id: rasterComponent
        Canvas {
            id: raster
            objectName: "shadowRaster"
            visible: shadow.rasterRequested
            antialiasing: true
            // Qt repaints a Canvas on every geometry change. A shadow that paints
            // quickly follows every frame of a resize; a costly one (a sheet's)
            // takes this item's size only in throttled steps and is stretched in between.
            property size rasterSize: Qt.size(0, 0)
            property real rasterPadding: 0
            property real rasterRadius: 0
            width: rasterSize.width
            height: rasterSize.height
            transform: Scale {
                xScale: raster.rasterSize.width > 0 ? shadow.width / raster.rasterSize.width : 1
                yScale: raster.rasterSize.height > 0 ? shadow.height / raster.rasterSize.height : 1
            }
            function syncRaster() {
                // Keep the radius and padding in the same coordinate system as the cached size.
                rasterPadding = shadow.padding;
                rasterRadius = shadow.cornerRadius;
                rasterSize = Qt.size(Math.max(0, shadow.width), Math.max(0, shadow.height));
                invalidatePaint();
            }
            // A hidden or not-yet-available Canvas does not need a paint
            // request. Coalesce depth, tone, geometry and strength changes
            // into one turn, retaining the dirty bit until a visible paint.
            property bool paintDirty: true
            function invalidatePaint() {
                paintDirty = true;
                if (visible && available && paintTurn && !paintTurn.running) paintTurn.start();
            }
            Timer {
                id: paintTurn
                objectName: "shadowPaintTurn"
                interval: 0
                onTriggered: if (raster.visible && raster.available && raster.paintDirty) {
                    raster.paintDirty = false;
                    raster.requestPaint();
                }
            }
            onAvailableChanged: if (available && visible) invalidatePaint()
            // A one-off size change paints at once. During a resize animation a
            // costly raster follows at most every 90 ms, and once more at the final size.
            property bool resizePending: false
            property real paintMs: 0
            property real throttleAboveMs: shadow.graphics === "detail" ? 8 : 4
            property double paintStarted: 0
            onPainted: paintMs = Date.now() - paintStarted
            property bool heldStale: false
            function withinHold() {
                return shadow.holdRaster && rasterSize.width > 0 && rasterSize.height > 0;
            }
            function resized() {
                if (!visible) return;
                if (withinHold()) { heldStale = true; return; }
                heldStale = false;
                if (resizePaint.running) { resizePending = true; return; }
                syncRaster();
                if (paintMs > throttleAboveMs) resizePaint.start();
            }
            Timer {
                id: resizePaint
                interval: shadow.graphics === "detail" ? 60 : 90
                onTriggered: {
                    if (!raster.resizePending) return;
                    raster.resizePending = false;
                    if (!raster.visible) return;
                    if (raster.withinHold()) { raster.heldStale = true; return; }
                    raster.syncRaster();
                    restart();
                }
            }
            onVisibleChanged: {
                if (visible) syncRaster();
                else {
                    resizePaint.stop();
                    if (paintTurn) paintTurn.stop();
                    paintDirty = true;
                    resizePending = false;
                    heldStale = false;
                }
            }
            Component.onCompleted: if (visible) syncRaster()
            Connections {
                target: shadow
                function onWidthChanged() { raster.resized(); }
                function onHeightChanged() { raster.resized(); }
                function onCornerRadiusChanged() { raster.resized(); }
                function onPaddingChanged() { raster.resized(); }
                function onHoldRasterChanged() {
                    if (shadow.holdRaster) {
                        if (raster.resizePending) raster.heldStale = true;
                        resizePaint.stop();
                        raster.resizePending = false;
                    } else if (raster.heldStale) {
                        raster.heldStale = false;
                        if (raster.visible) raster.syncRaster();
                    }
                }
                function onPaintedDepthChanged() { raster.invalidatePaint(); }
                function onStrengthChanged() { raster.invalidatePaint(); }
                function onToneChanged() { raster.invalidatePaint(); }
            }
            onPaint: {
                if (!visible) { paintDirty = true; return; }
                // A geometry-driven Canvas paint may already satisfy the
                // explicit request queued for this turn.
                paintDirty = false;
                paintStarted = Date.now();
                const p = getContext("2d");
                p.reset();
                p.clearRect(0, 0, raster.rasterSize.width, raster.rasterSize.height);
                const padding = raster.rasterPadding;
                const bodyWidth = raster.rasterSize.width - 2 * padding;
                const bodyHeight = raster.rasterSize.height - 2 * padding;
                const elevation = shadow.paintedDepth;
                if (!visible || bodyWidth <= 0 || bodyHeight <= 0 || elevation === 0 || shadow.strength <= 0) return;
                // The three elevations share one raster path so a pressed control can
                // interpolate without a shader or a second copy of its contents.
                const values = shadow.elevationValues(elevation, padding);
                // Start the penumbra below the top edge so the upper face stays clear.
                const shade = p.createLinearGradient(0, padding, 0, padding + Math.max(1, bodyHeight));
                shade.addColorStop(0, Qt.rgba(shadow.tone.r, shadow.tone.g, shadow.tone.b, 0));
                shade.addColorStop(0.45, Qt.rgba(shadow.tone.r, shadow.tone.g, shadow.tone.b, 0.35));
                shade.addColorStop(1, shadow.tone);
                p.fillStyle = shade;
                for (let layer = 8; layer >= 0; --layer) {
                    const band = Lighting.bandGeometry(bodyWidth, bodyHeight, raster.rasterRadius,
                        padding, values, layer);
                    p.globalAlpha = band.opacity;
                    p.beginPath();
                    p.roundedRect(band.x, band.y, band.width, band.height, band.radius, band.radius);
                    p.fill();
                }
            }
        }
    }
    Component {
        id: sceneGraphComponent
        Item {
            id: geometry
            objectName: "shadowSceneGraph"
            width: shadow.width
            height: shadow.height
            readonly property real bodyWidth: Math.max(0, width - 2 * shadow.padding)
            readonly property real bodyHeight: Math.max(0, height - 2 * shadow.padding)
            // Unquantized depth is cheap on a scene graph; no JavaScript paint.
            readonly property var values: shadow.graphValues || ({blur:0,offset:0,contactMix:0,opacity:0})
            visible: shadow.graphValues !== null && values.opacity > 0
            function alphaAt(y) {
                return Lighting.alphaAt(y, shadow.padding, bodyHeight);
            }
            Repeater {
                model: 9
                Rectangle {
                    id: layer
                    required property int index
                    objectName: "shadowGeometryLayer-" + index
                    readonly property int band: 8 - index
                    readonly property var pose: Lighting.bandGeometry(geometry.bodyWidth,
                        geometry.bodyHeight, shadow.cornerRadius, shadow.padding, geometry.values, band)
                    x: pose.x
                    y: pose.y
                    width: pose.width
                    height: pose.height
                    radius: pose.radius
                    antialiasing: true
                    opacity: pose.opacity
                    function stopAt(y) { return Math.max(0, Math.min(1, (y - layer.y) / Math.max(1, layer.height))); }
                    function shade(alpha) { return Qt.rgba(shadow.tone.r, shadow.tone.g, shadow.tone.b, alpha); }
                    gradient: Gradient {
                        GradientStop { position: 0; color: layer.shade(geometry.alphaAt(layer.y)) }
                        // Match the raster's transparent upper region even when
                        // the blurred silhouette extends above the body.
                        GradientStop {
                            position: layer.stopAt(shadow.padding)
                            color: layer.shade(geometry.alphaAt(layer.y))
                        }
                        GradientStop {
                            position: layer.stopAt(shadow.padding + 0.45 * geometry.bodyHeight)
                            color: layer.shade(Math.max(0.35, geometry.alphaAt(layer.y)))
                        }
                        GradientStop {
                            position: layer.stopAt(shadow.padding + geometry.bodyHeight)
                            color: layer.shade(1)
                        }
                        GradientStop { position: 1; color: layer.shade(1) }
                    }
                }
            }
        }
    }
}
