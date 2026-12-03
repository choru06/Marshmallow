pragma ComponentBehavior: Bound
import QtQuick
import "motion.js" as Motion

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
    property real playbackRate: 1
    property real playhead: 0
    readonly property real modelTime: lastPlan ? playhead * lastPlan.duration : 0
    readonly property real modelVelocity: lastPlan ? Motion.samplePlanVelocity(lastPlan, modelTime) : 0
    readonly property real modelAcceleration: lastPlan ? Motion.samplePlanAcceleration(lastPlan, modelTime) : 0
    readonly property var trace: lastPlan ? Motion.planTrace(lastPlan) : null
    property string status: "좌우로 밀어 보세요"
    readonly property real limit: Math.max(0, (width - sample.width) / 2 - 6)
    readonly property var response: style.dragResponse(swipe.translation, swipe.commitDistance, startOffset)
    readonly property real live: Math.max(-limit, Math.min(limit, response.offset))
    readonly property real offset: !style.spatial ? 0 : swipe.active ? live : resting
    readonly property bool running: driver.running
    readonly property real feedback: swipe.active ? swipe.progress
            : Math.min(1, Math.abs(offset) / Math.max(1, swipe.commitDistance))

    function reset() {
        if (!ready) return;
        releaseFallback.stop();
        swipe.cancel();
        driver.stop();
        parkedAtExit = false;
        resting = 0;
        startOffset = 0;
        lastVelocity = 0;
        lastPlan = null;
        playhead = 0;
        status = "좌우로 밀어 보세요";
    }
    function release(velocity, committed, direction) {
        lastVelocity = Number.isFinite(velocity) ? velocity : 0;
        const departing = exitMode && committed;
        exitDirection = direction < 0 ? -1 : 1;
        const target = departing && style.spatial ? exitDirection * limit : 0;
        status = departing ? "완료 · 단조 퇴장" : committed ? "완료 · 체험용 복귀" : "취소 · 정착";
        parkedAtExit = departing && target !== 0;
        lastPlan = style.gesturePlan(resting, target, lastVelocity, departing ? "exit" : "settle");
        playhead = lastPlan.duration > 0 ? 0 : 1;
        driver.start([lastPlan], playbackRate);
    }
    // Scrubbing never changes settings or sends an actual shell action.
    function seek(fraction) {
        if (!lastPlan || swipe.pressed) return;
        releaseFallback.stop();
        driver.stop();
        playhead = Motion.bounded(fraction, 0, 0, 1);
        resting = style.spatial ? Motion.samplePlan(lastPlan, modelTime) : 0;
        status = "시간 탐색";
    }
    function finish(committed) {
        const velocity = Math.abs(resting) >= limit ? 0 : swipe.visualVelocity * response.gain;
        release(velocity, committed, swipe.translation < 0 ? -1 : 1);
    }
    function replay(velocity) {
        reset();
        resting = style.spatial ? Math.min(limit * (exitMode ? 0.25 : 1), swipe.commitDistance * 0.8) : 0;
        const speed = Number.isFinite(velocity) ? Math.abs(velocity) : 500;
        release(style.spatial ? speed * (exitMode ? 1 : -1) : 0, exitMode, 1);
    }
    onScenarioChanged: if (ready) reset()
    Component.onCompleted: ready = true
    onVisibleChanged: if (ready && !visible) reset()

    Timer {
        id: releaseFallback
        interval: 0
        onTriggered: if (!swipe.pressed && !swipe.active && !driver.running && demo.resting !== 0 && !demo.parkedAtExit)
            demo.release(0, false, 1)
    }
    KineticDriver {
        id: driver
        onSampled: values => {
            demo.resting = values[0];
            demo.playhead = demo.lastPlan && demo.lastPlan.duration > 0 ? phase : 1;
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
            x: demo.width / 2 + modelData * Math.min(demo.limit, swipe.commitDistance) - width / 2
            anchors.verticalCenter: parent.verticalCenter
            width: 3
            height: 22
            radius: 1.5
            color: swipe.active && swipe.progress >= 1 && swipe.translation * modelData > 0
                ? demo.theme.berry : demo.theme.secondary
            opacity: swipe.active ? 0.9 : 0.35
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
        color: demo.theme.paper
        border.width: swipe.active ? 2 : 1
        border.color: swipe.active ? demo.theme.berry : demo.theme.tint
        SurfaceShadow { dark: demo.theme.isDark; cornerRadius: sample.radius; depth: 0.55 }
        Rectangle {
            width: demo.style.spatial ? 28 + 24 * demo.feedback : 28
            height: 5
            radius: 3
            anchors.centerIn: parent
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
        text: swipe.active ? "진행 " + Math.round(swipe.progress * 100) + "%" : demo.status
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
        text: "속도 " + Math.round(swipe.active ? swipe.visualVelocity * demo.response.gain : demo.lastVelocity) + " px/s"
    }
    SwipeGesture {
        id: swipe
        visualSmoothing: demo.style.resolved.gestureVelocitySmoothing
        objectName: "motionGestureInput"
        anchors.fill: parent
        enabled: demo.visible && demo.theme.touchGesturesEnabled !== false
        axis: Qt.Horizontal
        commitDistance: Math.min(72, Math.max(40, width * 0.22))
        onPressedChanged: if (pressed) {
            driver.stop();
            demo.parkedAtExit = false;
            demo.startOffset = demo.resting;
        } else if (!active && !driver.running && demo.resting !== 0) {
            // The terminal signal may still be in flight; do not overwrite
            // its captured velocity with a synthetic zero-speed return.
            releaseFallback.restart();
        }
        onActiveChanged: if (!active) demo.resting = demo.live
        onCanceled: demo.finish(false)
        onCommitted: demo.finish(true)
    }
}
