pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import "motion.js" as Motion
import "gesture.js" as Gesture

// An isolated sandbox: identical drag/velocity policy and rebound engine,
// but committing a demonstration never opens an app or dismisses a panel.
Item {
    id: demo
    required property var theme
    required property var style
    property bool ready: false
    property string scenario: "settle"
    readonly property bool exitMode: scenario === "exit"
    property int exitDirection: 1
    property bool parkedAtExit: false
    property real resting: 0
    property real startOffset: 0
    property real lastVelocity: 0
    property var lastPlan: null
    // At most 512 points / 8 seconds, no pointer IDs or absolute coordinates.
    // The last completed gesture is memory-only and survives a recipe edit.
    property var recorded: null
    property var captureSamples: []
    property double captureStart: 0
    property real captureAnchor: 0
    property bool capturing: false
    property bool captureOverflow: false
    property real recordedPhase: 0
    readonly property bool replayingInput: recordedClock.running
    // Only run frame callbacks for an explicitly enabled, visible playback.
    // Keep a private mutable ring; publish once at the end, not every frame.
    property bool frameDiagnostics: false
    property int targetRefresh: 60
    property var frameIntervals: []
    property var lastFrameIntervals: []
    property var frameContext: ({})
    property var lastFrameContext: ({})
    property bool skipFrame: true
    property bool frameDisplayInvalidated: false
    readonly property var displayContext: Motion.frameDisplayContext(Screen.width,Screen.height,Screen.devicePixelRatio,
        GraphicsInfo.api===GraphicsInfo.Software?"software":GraphicsInfo.api===GraphicsInfo.OpenGL?"opengl":
        GraphicsInfo.api===GraphicsInfo.Vulkan?"vulkan":GraphicsInfo.api===GraphicsInfo.Metal?"metal":
        GraphicsInfo.api===GraphicsInfo.Direct3D11?"d3d11":"unknown")
    readonly property string frameDisplayKey: JSON.stringify(displayContext)
    onFrameDisplayKeyChanged: if (measuringFrames) frameDisplayInvalidated=true
    readonly property var frameReport: Motion.frameStats(lastFrameIntervals, targetRefresh)
    readonly property string frameExport: Motion.frameReportJSON(lastFrameIntervals, targetRefresh, lastFrameContext)
    readonly property bool measuringFrames: frameProbe.running
    function clearFrameReport() {
        if (measuringFrames) return;
        lastFrameIntervals = [];
        lastFrameContext = {};
        frameDisplayInvalidated = false;
    }
    function noteFrame(ms) {
        if (!Number.isFinite(ms) || ms <= 0 || ms > 10000) return;
        if (frameIntervals.length >= 240) frameIntervals.shift();
        frameIntervals.push(ms);
    }
    FrameAnimation {
        id: frameProbe
        running: demo.frameDiagnostics && demo.visible && demo.style.spatial && (demo.running || swipe.active)
        onRunningChanged: {
            if (running) {
                demo.frameIntervals = [];
                demo.skipFrame = true;
                demo.frameDisplayInvalidated = false;
                demo.frameContext = {channel: demo.style.channel, scenario: demo.scenario,
                    source: swipe.active ? "drag" : demo.replayingInput ? "recorded" : "curve",
                    playbackRate: swipe.active ? 1 : demo.playbackRate,
                    display: demo.displayContext, captureTargetHz: demo.targetRefresh,
                    quality: Motion.value(demo.theme,"motionQuality"), inputDevice: swipe.inputDevice};
            } else {
                // A quick zero-frame gesture must not erase a useful report.
                if (demo.frameIntervals.length > 0 && !demo.frameDisplayInvalidated) {
                    demo.lastFrameIntervals = demo.frameIntervals.slice();
                    demo.lastFrameContext = demo.frameContext;
                }
            }
        }
        // Explicit per-run first-frame exclusion, independent of Qt's frame counter.
        onTriggered: {
            if (demo.skipFrame) demo.skipFrame = false;
            else demo.noteFrame(frameTime * 1000);
        }
    }
    property real playbackRate: 1
    property real playhead: 0
    readonly property real modelTime: lastPlan ? playhead * lastPlan.duration : 0
    readonly property real modelVelocity: lastPlan ? Motion.samplePlanVelocity(lastPlan, modelTime) : 0
    readonly property real modelAcceleration: lastPlan ? Motion.samplePlanAcceleration(lastPlan, modelTime) : 0
    readonly property var trace: lastPlan ? Motion.planTrace(lastPlan) : null
    property string status: "좌우로 밀어 보세요"
    readonly property real limit: Math.max(0, (width - sample.width) / 2 - 6)
    readonly property var response: style.boundedDragResponse(swipe.translation, swipe.effectiveCommitDistance, startOffset, -limit, limit)
    readonly property real live: response.offset
    readonly property real offset: !style.spatial ? 0 : swipe.active ? live : resting
    readonly property real paintedVelocity: swipe.active ? style.boundaryVelocity(response, swipe.visualVelocity)
        : recordedClock.running ? recordedPaintedVelocity : swipe.pressed ? 0 : modelVelocity
    property real recordedPaintedVelocity: 0
    readonly property var shape: style.gestureShape(offset, swipe.effectiveCommitDistance, paintedVelocity)
    readonly property real layerOffset: style.layerLag(offset, paintedVelocity, 8)
    readonly property bool gpuLiquidAvailable: Quickshell.env("MARSHMALLOW_LIQUID_SHADER") === "1"
        && GraphicsInfo.api !== GraphicsInfo.Software && GraphicsInfo.api !== GraphicsInfo.Unknown
    readonly property bool liquidEnabled: gpuLiquidAvailable && style.spatial && style.resolved.liquidBridge > 0
    readonly property bool gpuGlassAvailable: Quickshell.env("MARSHMALLOW_GLASS_SHADER") === "1"
        && GraphicsInfo.api !== GraphicsInfo.Software && GraphicsInfo.api !== GraphicsInfo.Unknown
    readonly property bool glassEnabled: gpuGlassAvailable && visible && style.spatial && style.resolved.glassRefraction > 0
    readonly property var glassLens: Motion.glassLensGeometry(sample.x,sample.y,sample.width,sample.height,
        shape.along,shape.cross)
    readonly property bool gpuBlurAvailable: Quickshell.env("MARSHMALLOW_MOTION_BLUR_SHADER") === "1"
        && GraphicsInfo.api !== GraphicsInfo.Software && GraphicsInfo.api !== GraphicsInfo.Unknown
    // Model velocity is not playback velocity when time is slowed or sped up.
    // Manual seek is stationary and never produces an artificial trail.
    readonly property real blurVelocity: swipe.active ? style.boundaryVelocity(response, swipe.visualVelocity)
        : driver.running && driver.velocities.length ? driver.velocities[0]
        : recordedClock.running && recorded && recordedClock.duration > 0
          ? recordedPaintedVelocity * recorded.duration / recordedClock.duration : 0
    readonly property real blurDistance: Motion.motionBlurDistance(blurVelocity, style.resolved.motionBlur,
        visible && style.spatial && (swipe.active || running))
    readonly property bool running: driver.running || recordedClock.running
    readonly property real feedback: swipe.active ? swipe.progress
            : Math.min(1, Math.abs(offset) / Math.max(1, swipe.effectiveCommitDistance))

    function reset() {
        if (!ready) return;
        releaseFallback.stop();
        capturing = false;
        captureSamples = [];
        recordedClock.stop();
        swipe.cancel();
        driver.stop();
        parkedAtExit = false;
        resting = 0;
        startOffset = 0;
        lastVelocity = 0;
        recordedPaintedVelocity = 0;
        lastPlan = null;
        playhead = 0;
        status = "좌우로 밀어 보세요";
    }
    function beginCapture() {
        captureStart = Date.now();
        captureAnchor = startOffset;
        captureSamples = [{time: 0, distance: 0}];
        captureOverflow = false;
        capturing = true;
        addCapture(swipe.translation, false);
    }
    function addCapture(distance, terminal) {
        if (!capturing || captureOverflow || !Number.isFinite(distance)) return;
        const time = Math.max(1, Math.round(Date.now() - captureStart));
        if (time > 8000 || captureSamples.length >= 512) {
            captureOverflow = true;
            return;
        }
        const last = captureSamples[captureSamples.length - 1];
        if (!terminal && last.distance === distance) return;
        if (last.time === time) captureSamples[captureSamples.length - 1] = {time: time, distance: distance};
        else captureSamples.push({time: time, distance: distance});
    }
    function finishCapture(committed, direction) {
        if (!capturing) return;
        addCapture(swipe.translation, true);
        if (!captureOverflow && captureSamples.length > 1) {
            recorded = {samples: captureSamples.slice(), anchor: captureAnchor,
                committed: committed, direction: direction, duration: captureSamples[captureSamples.length - 1].time};
        }
        capturing = false;
        captureSamples = [];
    }
    function clearRecording() {
        if (recordedClock.running) reset();
        recorded = null;
    }
    function replayRecorded() {
        if (!recorded || swipe.pressed || !style.spatial) return;
        reset();
        startOffset = recorded.anchor;
        resting = Math.max(-limit, Math.min(limit, recorded.anchor));
        recordedPhase = 0;
        status = "기록 입력 재생";
        recordedClock.duration = Math.max(1, Math.round(recorded.duration / Motion.bounded(playbackRate, 1, 0.1, 2)));
        recordedClock.start();
    }
    function applyRecorded(fraction) {
        if (!recorded) return;
        const time = fraction * recorded.duration;
        const distance = Gesture.recordedTranslation(recorded.samples, time);
        const pose = style.boundedDragResponse(distance, swipe.effectiveCommitDistance, startOffset, -limit, limit);
        resting = Math.max(-limit, Math.min(limit, pose.offset));
        // Symmetric 8ms model-time estimate, independent of replay speed.
        const a = Math.max(0, time - 4), b = Math.min(recorded.duration, time + 4);
        const rawSpeed = b > a ? 1000 * (Gesture.recordedTranslation(recorded.samples, b)
            - Gesture.recordedTranslation(recorded.samples, a)) / (b - a) : 0;
        recordedPaintedVelocity = style.boundaryVelocity(pose, rawSpeed);
    }
    function finishRecorded() {
        if (!recorded) return;
        applyRecorded(1);
        const lastSample = recorded.samples[recorded.samples.length - 1];
        const pose = style.boundedDragResponse(lastSample.distance, swipe.effectiveCommitDistance, startOffset, -limit, limit);
        const speed = style.boundaryVelocity(pose, Gesture.recordedVisualVelocity(recorded.samples,
            style.resolved.gestureVelocitySmoothing));
        release(speed, recorded.committed, recorded.direction);
    }
    onRecordedPhaseChanged: if (recordedClock.running) applyRecorded(recordedPhase)
    NumberAnimation {
        id: recordedClock
        target: demo
        property: "recordedPhase"
        from: 0
        to: 1
        easing.type: Easing.Linear
        onFinished: demo.finishRecorded()
    }
    function release(velocity, committed, direction) {
        lastVelocity = Number.isFinite(velocity) ? velocity : 0;
        const departing = exitMode && committed;
        exitDirection = direction < 0 ? -1 : 1;
        const target = departing && style.spatial ? exitDirection * limit : 0;
        status = departing ? "완료 · 단조 퇴장" : committed ? "완료 · 체험용 복귀" : "취소 · 정착";
        parkedAtExit = departing && target !== 0;
        lastPlan = style.boundedGesturePlan(resting, target, lastVelocity, departing ? "exit" : "settle",
            Math.min(-limit, resting), Math.max(limit, resting));
        playhead = lastPlan.duration > 0 ? 0 : 1;
        driver.start([lastPlan], playbackRate);
    }
    // Scrubbing never changes settings or sends an actual shell action.
    function seek(fraction) {
        if (!lastPlan || swipe.pressed || recordedClock.running) return;
        releaseFallback.stop();
        driver.stop();
        playhead = Motion.bounded(fraction, 0, 0, 1);
        resting = style.spatial ? Motion.samplePlan(lastPlan, modelTime) : 0;
        status = "시간 탐색";
    }
    function finish(committed) {
        const velocity = style.boundaryVelocity(response, swipe.visualVelocity);
        const direction = swipe.translation < 0 ? -1 : 1;
        finishCapture(committed, direction);
        release(velocity, committed, direction);
    }
    function replay(velocity) {
        reset();
        resting = style.spatial ? Math.min(limit * (exitMode ? 0.25 : 1), swipe.effectiveCommitDistance * 0.8) : 0;
        const speed = Number.isFinite(velocity) ? Math.abs(velocity) : 500;
        release(style.spatial ? speed * (exitMode ? 1 : -1) : 0, exitMode, 1);
    }
    onScenarioChanged: if (ready) reset()
    Component.onCompleted: ready = true
    onVisibleChanged: if (ready && !visible) reset()

    Timer {
        id: releaseFallback
        interval: 0
        onTriggered: if (!swipe.pressed && !swipe.active && !demo.running && demo.resting !== 0 && !demo.parkedAtExit)
            demo.release(0, false, 1)
    }
    KineticDriver {
        id: driver
        onSampled: values => {
            demo.resting = values[0];
            demo.playhead = demo.lastPlan && demo.lastPlan.duration > 0 ? phase : 1;
        }
    }
    // Capture only the isolated, non-interactive background of this
    // laboratory. The actual background is also painted under the lens.
    // The texture is never a window/desktop screenshot. The static source
    // is refreshed only when geometry or palette changes.
    Loader {
        id: glassBackdrop
        objectName: "motionGlassBackdrop"
        anchors.fill: parent
        active: demo.glassEnabled
        sourceComponent: Item {
            id: glassScene
            property alias texture: glassTexture
            readonly property color baseColor: demo.theme.tint
            readonly property color accentColor: demo.theme.berry
            readonly property color lightColor: demo.theme.paper
            readonly property var captureSize: Motion.glassTextureSize(width,height)
            function refresh() { if (glassTexture) glassTexture.scheduleUpdate(); }
            onWidthChanged: refresh()
            onHeightChanged: refresh()
            onBaseColorChanged: refresh()
            onAccentColorChanged: refresh()
            onLightColorChanged: refresh()
            Component.onCompleted: refresh()
            Item {
                id: glassPattern
                anchors.fill: parent
                clip: true
                Rectangle {
                    anchors.fill: parent
                    color: glassScene.lightColor
                }
                Repeater {
                    model: 9
                    Rectangle {
                        required property int index
                        x: (index % 3) * glassScene.width / 3 + glassScene.width / 12 - width/2
                        y: Math.floor(index/3)*glassScene.height/3 + glassScene.height/6 - height/2
                        width: Math.min(64,glassScene.width/4)
                        height: width
                        radius: width/2
                        color: index%2 ? glassScene.baseColor : glassScene.accentColor
                        opacity: index%2 ? 0.65 : 0.24
                    }
                }
                Repeater {
                    model: 11
                    Rectangle {
                        required property int index
                        x: index*glassScene.width/10 - 1
                        width: 2
                        height: glassScene.height
                        color: glassScene.accentColor
                        opacity: 0.16
                    }
                }
            }
            ShaderEffectSource {
                id: glassTexture
                sourceItem: glassPattern
                textureSize: Qt.size(glassScene.captureSize[0],glassScene.captureSize[1])
                live: false
                hideSource: false
                visible: false
                recursive: false
            }
        }
    }
    Rectangle {
        x: 12
        width: Math.max(0, parent.width - 24)
        anchors.verticalCenter: parent.verticalCenter
        height: 3
        radius: 1.5
        color: demo.theme.secondary
        opacity: 0.22
    }
    Repeater {
        model: [-1, 1]
        Rectangle {
            required property int modelData
            x: demo.width / 2 + modelData * Math.min(demo.limit, swipe.effectiveCommitDistance) - width / 2
            anchors.verticalCenter: parent.verticalCenter
            width: 3
            height: 22
            radius: 1.5
            color: swipe.releaseCandidate === modelData
                ? demo.theme.berry : demo.theme.secondary
            opacity: swipe.active ? 0.9 : 0.35
        }
    }
    // The shader is local procedural paint only: no desktop sampling,
    // offscreen texture or frame callback. Software/unprepared runtimes keep
    // the existing track and sample with no shader resource lookup.
    Loader {
        objectName: "motionLiquidShader"
        anchors.fill: parent
        active: demo.visible && demo.liquidEnabled && Math.abs(demo.offset) > 1
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width, height)
            property real displacement: demo.offset
            property real strength: demo.style.resolved.liquidBridge
            property color ink: demo.theme.berry
            fragmentShader: Qt.resolvedUrl("shaders/liquid.frag.qsb")
            Accessible.ignored: true
        }
    }
    // Procedural silhouette exposure behind the crisp original. Fixed
    // seven-tap kernel, no texture capture, no extra rendering pass at rest.
    Loader {
        objectName: "motionBlurShader"
        anchors.fill: parent
        active: demo.gpuBlurAvailable && demo.visible && Math.abs(demo.blurDistance) > 0.5
        sourceComponent: ShaderEffect {
            property vector2d resolution: Qt.vector2d(width, height)
            property vector2d cardSize: Qt.vector2d(sample.width * demo.shape.along, sample.height * demo.shape.cross)
            property real corner: Math.min(sample.radius, cardSize.x / 2, cardSize.y / 2)
            property real displacement: demo.offset
            property vector2d trailVector: Qt.vector2d(demo.blurDistance,0)
            property real strength: demo.style.resolved.motionBlur
            property color ink: demo.theme.berry
            fragmentShader: Qt.resolvedUrl("shaders/motion-blur.frag.qsb")
            Accessible.ignored: true
        }
    }
    Rectangle {
        id: sample
        objectName: "motionGestureSample"
        x: (parent.width - width) / 2 + demo.offset
        anchors.verticalCenter: parent.verticalCenter
        width: Math.min(100, Math.max(48, parent.width * 0.44))
        height: 58
        radius: 23
        transform: Scale {
            origin.x: sample.width / 2
            origin.y: sample.height / 2
            xScale: demo.shape.along
            yScale: demo.shape.cross
        }
        color: demo.theme.paper
        border.width: swipe.active ? 2 : 1
        border.color: swipe.active ? demo.theme.berry : demo.theme.tint
        SurfaceShadow { dark: demo.theme.isDark; cornerRadius: sample.radius; depth: 0.55 }
        // Only the lens surface is refracted. Content and hit testing remain
        // crisp and independent; the source is static while the lens moves.
        Loader {
            objectName: "motionGlassShader"
            anchors.fill: parent
            active: demo.glassEnabled && glassBackdrop.item !== null
            sourceComponent: ShaderEffect {
                property var backdrop: glassBackdrop.item ? glassBackdrop.item.texture : null
                property vector2d sourceSize: Qt.vector2d(demo.width,demo.height)
                property vector2d lensSize: Qt.vector2d(sample.width,sample.height)
                property vector4d lensRect: Qt.vector4d(demo.glassLens[0],demo.glassLens[1],demo.glassLens[2],demo.glassLens[3])
                property real corner: sample.radius
                property real distortion: Motion.glassRefractionDistance(demo.style.resolved.glassRefraction,demo.glassEnabled)
                property real strength: demo.style.resolved.glassRefraction
                property color tint: demo.theme.paper
                fragmentShader: Qt.resolvedUrl("shaders/glass.frag.qsb")
                Accessible.ignored: true
            }
        }
        Rectangle {
            width: demo.style.spatial ? 28 + 24 * demo.feedback : 28
            height: 5
            radius: 3
            anchors.centerIn: parent
            transform: Translate { x: demo.layerOffset }
            color: demo.theme.berry
        }
    }
    Text {
        anchors.top: parent.top
        anchors.topMargin: 12
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.max(0, parent.width - 20)
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        color: demo.theme.ink
        font.family: demo.theme.fontFamily
        font.pixelSize: demo.theme.typeScale.caption
        text: swipe.active ? (swipe.awaitingHold ? "잠시 유지 · " : swipe.releaseCandidate !== 0 ? "놓아서 완료 · " : "진행 ") + Math.round(swipe.progress * 100) + "%" : demo.status
    }
    Text {
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 12
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.max(0, parent.width - 20)
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        color: demo.theme.secondary
        font.family: demo.theme.fontFamily
        font.pixelSize: demo.theme.typeScale.caption
        text: "속도 " + Math.round(swipe.active ? demo.style.boundaryVelocity(demo.response, swipe.visualVelocity) : demo.lastVelocity)
            + " px/s" + (demo.lastPlan && demo.lastPlan.collisions !== undefined ? " · 충돌 " + demo.lastPlan.collisions : "")
    }
    SwipeGesture {
        id: swipe
        visualSmoothing: demo.style.resolved.gestureVelocitySmoothing
        distanceSensitivity: demo.style.resolved.gestureDistanceSensitivity
        flickSensitivity: demo.style.resolved.gestureFlickSensitivity
        deviceFactors: demo.style.resolved.gestureDeviceFactors
        holdDuration: demo.style.resolved.gestureHoldDuration
        objectName: "motionGestureInput"
        anchors.fill: parent
        enabled: demo.visible && demo.theme.touchGesturesEnabled !== false
        axis: Qt.Horizontal
        commitDistance: Math.min(72, Math.max(40, width * 0.22))
        onPressedChanged: if (pressed) {
            recordedClock.stop();
            driver.stop();
            demo.parkedAtExit = false;
            demo.startOffset = demo.resting;
        } else if (!active && !driver.running && demo.resting !== 0) {
            // The terminal signal may still be in flight; do not overwrite
            // its captured velocity with a synthetic zero-speed return.
            releaseFallback.restart();
        }
        onActiveChanged: if (active) demo.beginCapture(); else demo.resting = demo.live
        onTranslationChanged: if (active) demo.addCapture(translation, false)
        onCanceled: demo.finish(false)
        onCommitted: demo.finish(true)
    }
}
