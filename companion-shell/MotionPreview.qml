pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "motion.js" as Motion
import "gesture.js" as Gesture

// A finite, interactive sample driven by the same motion resolver as the shell.
Item {
    id: preview
    required property var theme
    property string mode: "sheet"
    property string gestureChannel: "sheet"
    property string gestureScenario: "settle"
    property string gestureKind: "swipe"
    readonly property bool pinchMode: mode === "gesture" && gestureKind === "pinch"
    readonly property bool practiceMode: mode === "gesture" && gestureKind === "local"
    readonly property bool singleSwipeMode: mode === "gesture" && !pinchMode && !practiceMode
    onGestureKindChanged: reset(true)
    property bool compact: false
    property bool open: true
    readonly property real reveal: sampleTransition.reveal
    readonly property real poseX: sampleTransition.poseX
    readonly property real poseY: sampleTransition.poseY
    readonly property real poseScale: sampleTransition.poseScale
    readonly property real poseRotation: sampleTransition.poseRotation
    readonly property real fadeAmount: sampleTransition.fadeAmount
    readonly property bool kineticActive: sampleTransition.kineticActive
    property bool demoPressed: false
    readonly property bool playing: sampleTransition.running || releasePress.running || gesturePreview.running || pinchReturn.running
    readonly property string role: open ? "enter" : "exit"
    implicitHeight: content.implicitHeight

    MotionStyle {
        id: motion
        objectName: "motionPreviewStyle"
        theme: preview.theme
        channel: preview.mode === "gesture" ? preview.gestureChannel
            : preview.mode === "press" ? "controls" : preview.mode === "dock" ? "dock" : "sheet"
        onSignatureChanged: preview.reset()
    }
    function reset(showSample) {
        if (releasePress) releasePress.stop();
        if (gesturePreview && gesturePreview.ready) gesturePreview.reset();
        if (pinchStage && pinchStage.ready) pinchStage.resetPose();
        if (practice && practice.ready) practice.abort();
        demoPressed = false;
        if (showSample === true) open = true;
        if (sampleTransition && sampleTransition.initialized) sampleTransition.settle();
    }
    function replay() {
        sampleTransition.settle();
        releasePress.stop();
        if (mode === "gesture") {
            if (pinchMode) pinchStage.replay();
            else if (practiceMode) practice.simulate();
            else gesturePreview.replay();
        } else if (mode === "press") {
            demoPressed = true;
            releasePress.interval = Math.max(80, motion.duration("press") + 60);
            releasePress.restart();
        } else {
            open = true;
            sampleTransition.replay();
        }
    }
    function togglePanel() { open = !open; }
    onModeChanged: reset(true)
    onVisibleChanged: if (!visible) reset()
    // Use the same finite pose driver as the real dock and sheet. The
    // laboratory now exercises normal retargeting and velocity handoff too.
    MotionTransition {
        id: sampleTransition
        objectName: "motionPreviewPoseDriver"
        style: motion
        shown: preview.open
        animateOnCompleted: false
        entryRotation: motion.resolved.timelineEntryRotation
    }
    Timer { id: releasePress; onTriggered: preview.demoPressed = false }

    ColumnLayout {
        id: content
        width: parent.width
        spacing: 12
        Segmented {
            objectName: "motionPreviewModes"
            theme: preview.theme
            Layout.fillWidth: true
            label: "움직임 미리보기"
            options: [["sheet", "패널"], ["press", "눌림"], ["dock", "독"], ["gesture", "스와이프"]]
            current: preview.mode
            onChosen: value => preview.mode = value
        }
        Segmented {
            objectName: "motionGestureKinds"
            theme: preview.theme
            Layout.fillWidth: true
            visible: preview.mode === "gesture"
            label: "제스처 실험"
            options: [["swipe", "한 손가락"], ["pinch", "두 손가락"], ["local", "실제 판정"]]
            current: preview.gestureKind
            onChosen: value => preview.gestureKind = value
        }
        Segmented {
            objectName: "motionGestureChannels"
            theme: preview.theme
            Layout.fillWidth: true
            visible: preview.mode === "gesture" && !preview.practiceMode
            label: "제스처 영역"
            options: [["sheet", "패널"], ["dock", "독"], ["launcher", "앱"], ["notifications", "알림"]]
            current: preview.gestureChannel
            onChosen: value => preview.gestureChannel = value
        }
        Segmented {
            objectName: "motionGestureScenarios"
            theme: preview.theme
            Layout.fillWidth: true
            visible: preview.singleSwipeMode
            label: "체험 동작"
            options: [["settle", "복귀"], ["exit", "퇴장"]]
            current: preview.gestureScenario
            onChosen: value => preview.gestureScenario = value
        }
        Segmented {
            objectName: "motionLocalGestureKinds"
            theme: preview.theme
            Layout.fillWidth: true
            visible: preview.practiceMode
            label: "실제 셸 판정 연습"
            options: [["pair","두 손가락"],["three","세 손가락"],["corner","모서리"]]
            current: practice.kind
            onChosen: value => practice.kind=value
        }
        Rectangle {
            id: stage
            objectName: "motionPreviewStage"
            Layout.fillWidth: true
            implicitHeight: preview.compact ? 168 : 216
            radius: Math.max(4, Math.min(preview.theme.radius, 24))
            color: preview.theme.tint
            clip: true
            Accessible.role: Accessible.Grouping
            Accessible.name: "선택한 움직임 견본"
            Rectangle {
                width: parent.width * 0.9
                height: width
                radius: width / 2
                x: -width * 0.45
                y: parent.height - height * 0.45
                color: preview.theme.paper
                opacity: 0.36
            }
            Rectangle {
                width: parent.width * 0.6
                height: width
                radius: width / 2
                x: parent.width - width * 0.55
                y: -height * 0.6
                color: preview.theme.paper
                opacity: 0.32
            }
            Item {
                id: animatedSample
                objectName: "motionAnimatedSample"
                visible: (preview.mode === "sheet" || preview.mode === "dock") && (preview.open || sampleTransition.running)
                width: Math.min(stage.width - 32, preview.mode === "dock" ? 232 : 248)
                height: preview.mode === "dock" ? 72 : preview.compact ? 102 : 126
                x: (stage.width - width) / 2
                y: preview.mode === "dock" ? stage.height - height - 22 : preview.compact ? 46 : 60
                opacity: motion.fade ? Math.max(0, Math.min(1, preview.fadeAmount)) : 1
                scale: preview.poseScale
                rotation: preview.poseRotation
                transform: Translate {
                    x: preview.poseX
                    y: preview.poseY
                }
                Rectangle {
                    anchors.fill: parent
                    radius: preview.mode === "dock" ? height / 2 : 22
                    color: preview.theme.paper
                    SurfaceShadow { dark: preview.theme.isDark; cornerRadius: parent.radius; depth: 0.55 }
                }
                ColumnLayout {
                    visible: preview.mode === "sheet"
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        Rectangle { width: 32; height: 32; radius: 12; color: preview.theme.tint }
                        Text {
                            text: "오늘의 작은 여유"
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            color: preview.theme.ink
                            font.family: preview.theme.fontFamily
                            font.pixelSize: preview.theme.typeScale.control
                            font.weight: Font.DemiBold
                        }
                    }
                    Rectangle { Layout.fillWidth: true; height: 8; radius: 4; color: preview.theme.tint }
                    Rectangle { Layout.preferredWidth: animatedSample.width * 0.5; height: 8; radius: 4; color: preview.theme.tint }
                    Item { Layout.fillHeight: true }
                }
                Row {
                    visible: preview.mode === "dock"
                    anchors.centerIn: parent
                    spacing: 8
                    Repeater {
                        model: ["view-grid", "user-home", "preferences-system-windows"]
                        TouchButton {
                            required property string modelData
                            theme: preview.theme
                            width: 52
                            height: 52
                            curve: 26
                            symbol: modelData
                            label: "독 움직임 다시 보기"
                            onClicked: preview.replay()
                        }
                    }
                }
            }
            MotionGesturePreview {
                id: gesturePreview
                objectName: "motionGesturePreview"
                anchors.fill: parent
                theme: preview.theme
                style: motion
                scenario: preview.gestureScenario
                visible: preview.singleSwipeMode
            }
            Item {
                id: pinchStage
                objectName: "motionPinchPreview"
                anchors.fill: parent
                visible: preview.pinchMode
                property bool ready: false
                property bool session: false
                property var anchorPose: [0, 0, 0, 0]
                property var pose: [0, 0, 0, 0]
                readonly property real limitX: Math.max(0, Math.min(36, width / 2 - 72))
                readonly property real limitY: Math.max(0, Math.min(36, height / 2 - 72))
                readonly property real scaleFactor: Math.exp(pose[2])
                readonly property bool pinching: pinch.active && session
                readonly property bool returning: pinchReturn.running
                function resetPose() {
                    // PinchHandler can publish enabled changes before the
                    // driver's QML methods exist, or while leaving the page.
                    if (!ready || !pinchReturn || typeof pinchReturn.stop !== "function") return;
                    session = false;
                    pinchReturn.stop();
                    pose = [0, 0, 0, 0];
                    anchorPose = pose.slice();
                }
                function beginPose() {
                    pinchReturn.stop();
                    anchorPose = pose.slice();
                    session = true;
                }
                function updatePose() {
                    if (!pinch.active || !session || !motion.spatial) return;
                    pose = Motion.pinchPose(anchorPose, pinch.activeScale, pinch.activeRotation,
                        pinch.activeTranslation.x, pinch.activeTranslation.y,
                        motion.resolved.pinchZoom, motion.resolved.pinchTwist, motion.resolved.pinchPan, limitX, limitY);
                }
                function settlePose() {
                    session = false;
                    if (!motion.spatial) { resetPose(); return; }
                    const time = motion.duration("settle");
                    // Shared clock and bounded spring in each pose axis.
                    // The default remains the original monotone return.
                    const axes = ["x", "y", "scale", "rotation"];
                    const lower = [-limitX, -limitY, Math.log(0.65), -32];
                    const upper = [limitX, limitY, Math.log(1.45), 32];
                    pinchReturn.start(pose.map((value, i) => Motion.pinchReturnPlan(
                        motion.resolved, axes[i], value, time, lower[i], upper[i])));
                }
                function replay() {
                    if (pinch.active) return;
                    resetPose();
                    if (!motion.spatial) return;
                    pose = Motion.pinchPose([0, 0, 0, 0], 1.4, 30, 20, 14,
                        motion.resolved.pinchZoom, motion.resolved.pinchTwist, motion.resolved.pinchPan, limitX, limitY);
                    settlePose();
                }
                Component.onCompleted: ready = true
                Component.onDestruction: ready = false
                onVisibleChanged: if (ready && !visible) resetPose()
                onWidthChanged: if (ready) resetPose()
                onHeightChanged: if (ready) resetPose()
                KineticDriver {
                    id: pinchReturn
                    onSampled: values => pinchStage.pose = values
                }
                Rectangle {
                    objectName: "motionPinchSample"
                    anchors.centerIn: parent
                    width: 84
                    height: 60
                    radius: 17
                    color: preview.theme.paper
                    border.width: 2
                    border.color: preview.theme.berry
                    scale: pinchStage.scaleFactor
                    rotation: pinchStage.pose[3]
                    transform: Translate { x: pinchStage.pose[0]; y: pinchStage.pose[1] }
                    Rectangle {
                        anchors.centerIn: parent
                        width: 28
                        height: 5
                        radius: 3
                        color: preview.theme.berry
                    }
                }
                Text {
                    anchors.top: parent.top
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.topMargin: 8
                    text: "두 손가락으로 확대 · 회전 · 이동"
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                }
                Text {
                    anchors.bottom: parent.bottom
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottomMargin: 8
                    text: pinchStage.scaleFactor.toFixed(2) + "× · " + Math.round(pinchStage.pose[3]) + "°"
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                }
                PinchHandler {
                    id: pinch
                    objectName: "motionPinchInput"
                    target: null
                    enabled: pinchStage.visible && preview.theme.touchGesturesEnabled !== false
                    acceptedDevices: PointerDevice.TouchScreen | PointerDevice.TouchPad
                    minimumPointCount: 2
                    maximumPointCount: 2
                    onActiveChanged: {
                        if (active) {
                            pinchStage.beginPose();
                            pinchStage.updatePose();
                        } else if (pinchStage.session) pinchStage.settlePose();
                    }
                    onScaleChanged: pinchStage.updatePose()
                    onRotationChanged: pinchStage.updatePose()
                    onTranslationChanged: pinchStage.updatePose()
                    onCanceled: pinchStage.resetPose()
                    onEnabledChanged: if (!enabled) pinchStage.resetPose()
                }
            }
            Item {
                id: practice
                objectName: "motionLocalGesturePractice"
                anchors.fill: parent
                visible: preview.practiceMode
                property bool ready: false
                property string kind: "pair"
                property var session: Gesture.pairIdle()
                property int contactCount: 0
                property int result: 0
                property int completed: 0
                property bool simulated: false
                readonly property int candidate: session.candidate
                readonly property bool touchReady: visible && preview.theme.touchGesturesEnabled !== false
                    && width>=168 && height>=144
                readonly property var recipe: visible ? Motion.localContactRecipe(preview.theme) : Motion.localContactRecipe({})
                readonly property string policyKey: JSON.stringify(recipe)
                onPolicyKeyChanged: if (ready) abort()
                readonly property real sensitivity: kind==="corner"?recipe.sheetCornerSensitivity
                    : kind==="three"?recipe.sheetThreeSensitivity:recipe.sheetPairSensitivity
                readonly property real distanceDetent: Gesture.localDetents(kind,sensitivity,session.initial).distance
                onSensitivityChanged: if(ready) abort()
                function abort() {
                    // Do not allow a mode or policy edit to promote an
                    // existing contact sequence into the new recognizer.
                    session=contactCount>0 ? Gesture.pairBlocked() : Gesture.pairIdle();
                    result=0;
                    simulated=false;
                }
                function actionFor(direction) {
                    if(kind==="corner") return recipe.sheetCornerAction;
                    if(kind==="three") return direction<0?recipe.sheetThreeLeftAction:recipe.sheetThreeRightAction;
                    return direction<0?recipe.sheetPinchInAction:recipe.sheetPinchOutAction;
                }
                function actionLabel(direction) {
                    const key=actionFor(direction);
                    return ({close:"패널 닫기",back:"뒤로가기",apps:"앱 보관함",windows:"열린 창",controls:"제어 센터"})[key]
                        || "미지정";
                }
                function update(points) {
                    contactCount=points.length;
                    if(!touchReady) { abort(); return; }
                    const next=kind==="corner"?Gesture.cornerUpdate(session,points,1,width,height,sensitivity)
                        : kind==="three"?Gesture.tripleUpdate(session,points,sensitivity):Gesture.pairUpdate(session,points,sensitivity);
                    session=next;
                    if(points.length && session.stage==="waiting") result=0;
                    if(next.action!==0){ result=next.action; completed++; }
                }
                function simulate() {
                    if(!touchReady||contactCount>0) return;
                    abort();
                    simulated=true;
                    const x=width/2-36,y=height/2;
                    if(kind==="corner"){
                        update([{id:0,x:16,y:height-16}]);
                        update([{id:0,x:58,y:height-58}]);
                    }else if(kind==="three"){
                        update([{id:0,x:x-24,y:y},{id:1,x:x+24,y:y},{id:2,x:x,y:y+24}]);
                        update([{id:0,x:x+36,y:y},{id:1,x:x+84,y:y},{id:2,x:x+60,y:y+24}]);
                    }else{
                        update([{id:0,x:x-30,y:y},{id:1,x:x+30,y:y}]);
                        update([{id:0,x:x-10,y:y},{id:1,x:x+10,y:y}]);
                    }
                    update([]);
                }
                Component.onCompleted: ready=true
                onKindChanged: if(ready) abort()
                onWidthChanged: if(ready) abort()
                onHeightChanged: if(ready) abort()
                onTouchReadyChanged: if(ready && !touchReady) abort()
                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.top: parent.top
                    anchors.topMargin: 8
                    width: parent.width-16
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    text: (practice.kind==="corner"?"왼쪽 아래에서 오른쪽 위로":practice.kind==="three"?"세 손가락을 함께 좌우로":"두 손가락을 오므리거나 벌리기")
                        + "\n판정 거리 " + Math.round(practice.distanceDetent*10)/10 + "px"
                        + (practice.kind==="pair" && practice.session.stage!=="tracking"?" 이상":"")
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                }
                Row {
                    anchors.centerIn: parent
                    spacing: 10
                    Repeater {
                        model: practice.kind==="corner"?1:practice.kind==="three"?3:2
                        Rectangle {
                            required property int index
                            width: 32; height: 32; radius: 16
                            color: index<practice.contactCount?preview.theme.berry:preview.theme.paper
                            border.width: 2
                            border.color: preview.theme.berry
                            // Static state feedback also works in reduced motion.
                            opacity: practice.session.stage==="blocked"?0.4:1
                        }
                    }
                }
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    anchors.bottom: feedback.top
                    anchors.bottomMargin: 8
                    width: Math.min(160,parent.width-20)
                    height: 5; radius: 3
                    color: preview.theme.paper
                    Rectangle {
                        anchors.horizontalCenter: parent.horizontalCenter
                        width: Math.abs(practice.session.progress)*parent.width
                        height: parent.height; radius: 3
                        color: preview.theme.berry
                    }
                }
                Text {
                    id: feedback
                    objectName: "motionLocalGestureFeedback"
                    anchors.bottom: parent.bottom
                    anchors.bottomMargin: 8
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: parent.width-12
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    text: practice.session.stage==="blocked"?"취소 · 모두 놓으세요"
                        : practice.candidate!==0?"놓아서 판정 · "+practice.actionLabel(practice.candidate)
                        : practice.result!==0?(practice.simulated?"예시 판정 · ":"판정 성공 · ")+practice.actionLabel(practice.result)
                        : "접촉 "+practice.contactCount+" · 실제 동작 없음"
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                }
                MultiPointTouchArea {
                    objectName: "motionLocalGestureInput"
                    anchors.fill: parent
                    enabled: practice.touchReady
                    mouseEnabled: false
                    minimumTouchPoints: 1
                    onTouchUpdated: points => {
                        if(practice.contactCount===0 && points.length>0){
                            practice.simulated=false;
                            practice.result=0;
                        }
                        practice.update(Array.from(points,p=>({id:p.pointId,x:p.x,y:p.y})));
                    }
                    onCanceled: points => {
                        practice.contactCount=0;
                        practice.abort();
                    }
                    onEnabledChanged: if(!enabled){
                        practice.contactCount=0;
                        practice.abort();
                    }
                }
            }
            Button {
                id: sampleButton
                objectName: "motionPressSample"
                visible: preview.mode === "press"
                anchors.centerIn: parent
                width: Math.min(192, stage.width - 48)
                height: 72
                focusPolicy: Qt.StrongFocus
                Accessible.name: "눌림 움직임 체험"
                background: PressSurface {
                    id: sampleFace
                    theme: preview.theme
                    pressed: sampleButton.down || preview.demoPressed
                    hovered: sampleButton.hovered
                    keyboardFocus: sampleButton.visualFocus
                    baseColor: preview.theme.paper
                    curve: 24
                    raised: true
                }
                contentItem: Text {
                    text: "눌러 보기"
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.control
                    transform: Translate { x: sampleFace.contentOffsetX; y: sampleFace.contentOffset }
                }
            }
        }
        ColumnLayout {
            id: inspector
            objectName: "motionCurveInspector"
            visible: preview.singleSwipeMode
            Layout.fillWidth: true
            spacing: 6
            readonly property var trace: gesturePreview.trace
            property string plotMode: "position"
            property var comparisonTrace: null
            property string baselineChannel: ""
            property string baselineScenario: ""
            readonly property bool comparable: comparisonTrace !== null && baselineChannel === preview.gestureChannel
                && baselineScenario === preview.gestureScenario
            function pinBaseline() {
                if (!trace || trace.duration <= 0) return;
                comparisonTrace = trace;
                baselineChannel = preview.gestureChannel;
                baselineScenario = preview.gestureScenario;
            }
            function clearBaseline() { comparisonTrace = null; }
            function signed(value, digits) {
                const n = Number(value.toFixed(digits));
                return (n > 0 ? "+" : "") + n;
            }
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: preview.gestureScenario === "exit" ? "퇴장 곡선" : "정착 곡선"
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.control
                    font.weight: Font.DemiBold
                }
                Text {
                    text: inspector.trace ? inspector.trace.duration + " ms" : "—"
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                }
            }
            Segmented {
                objectName: "motionCurveModes"
                theme: preview.theme
                Layout.fillWidth: true
                label: "곡선 표시"
                options: [["position", "위치"], ["velocity", "속도"], ["acceleration", "가속도"]]
                current: inspector.plotMode
                onChosen: value => inspector.plotMode = value
            }
            Canvas {
                id: curvePlot
                objectName: "motionCurvePlot"
                Layout.fillWidth: true
                Layout.preferredHeight: 96
                readonly property var trace: inspector.trace
                readonly property var comparisonTrace: inspector.comparable ? inspector.comparisonTrace : null
                onComparisonTraceChanged: if (visible) requestPaint()
                readonly property string plotMode: inspector.plotMode
                readonly property bool velocityMode: plotMode === "velocity"
                readonly property bool accelerationMode: plotMode === "acceleration"
                onPlotModeChanged: if (visible) requestPaint()
                readonly property color plotColor: preview.theme.berry
                readonly property color guideColor: preview.theme.secondary
                onTraceChanged: if (visible) requestPaint()
                onPlotColorChanged: if (visible) requestPaint()
                onGuideColorChanged: if (visible) requestPaint()
                onWidthChanged: if (visible) requestPaint()
                onHeightChanged: if (visible) requestPaint()
                onVisibleChanged: if (visible) requestPaint()
                onPaint: {
                    const ctx = getContext("2d");
                    ctx.clearRect(0, 0, width, height);
                    if ((!trace && !comparisonTrace) || width <= 16 || height <= 16) return;
                    const left = 8, top = 8, w = width - 16, h = height - 16;
                    const reference = trace || comparisonTrace;
                    function minimum(item) { return accelerationMode ? item.minAcceleration : velocityMode ? item.minVelocity : item.min; }
                    function maximum(item) { return accelerationMode ? item.maxAcceleration : velocityMode ? item.maxVelocity : item.max; }
                    const lower = comparisonTrace ? Math.min(minimum(reference), minimum(comparisonTrace)) : minimum(reference);
                    const upper = comparisonTrace ? Math.max(maximum(reference), maximum(comparisonTrace)) : maximum(reference);
                    const timeSpan = Math.max(1, reference.duration, comparisonTrace ? comparisonTrace.duration : 0);
                    const span = Math.max(1, upper - lower);
                    function y(value) { return top + h * (upper - value) / span; }
                    function draw(item, color, alpha, thickness) {
                        const samples = accelerationMode ? item.accelerations : velocityMode ? item.velocities : item.values;
                        ctx.strokeStyle = color;
                        ctx.globalAlpha = alpha;
                        ctx.lineWidth = thickness;
                        ctx.beginPath();
                        for (let i = 0; i < samples.length; i++) {
                            const x = left + i * w / (samples.length - 1) * item.duration / timeSpan;
                            if (i === 0) ctx.moveTo(x, y(samples[i]));
                            else ctx.lineTo(x, y(samples[i]));
                        }
                        if (item.duration < timeSpan)
                            ctx.lineTo(left + w, y(samples[samples.length - 1]));
                        ctx.stroke();
                        ctx.globalAlpha = 1;
                    }
                    ctx.strokeStyle = guideColor;
                    ctx.globalAlpha = 0.32;
                    ctx.lineWidth = 1;
                    ctx.beginPath();
                    ctx.moveTo(left, y(velocityMode || accelerationMode ? 0 : reference.target));
                    ctx.lineTo(left + w, y(velocityMode || accelerationMode ? 0 : reference.target));
                    ctx.stroke();
                    for (let i = 0; i <= 4; i++) {
                        const x = left + i * w / 4;
                        ctx.beginPath();
                        ctx.moveTo(x, top);
                        ctx.lineTo(x, top + h);
                        ctx.stroke();
                    }
                    ctx.globalAlpha = 1;
                    ctx.lineJoin = "round";
                    if (comparisonTrace) draw(comparisonTrace, guideColor, 0.65, 1.5);
                    if (trace) draw(trace, plotColor, 1, 2);
                    if (trace && trace.duration > 0 && !accelerationMode && (velocityMode || trace.overshoot > 0)) {
                        const time = velocityMode ? trace.peakTime : trace.overshootTime;
                        const value = velocityMode
                            ? (Math.abs(trace.minVelocity) >= Math.abs(trace.maxVelocity) ? trace.minVelocity : trace.maxVelocity)
                            : (trace.values[0] > trace.target ? trace.min : trace.max);
                        ctx.fillStyle = plotColor;
                        ctx.beginPath();
                        ctx.arc(left + time / timeSpan * w, y(value), 3, 0, Math.PI * 2);
                        ctx.fill();
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    objectName: "motionPinBaseline"
                    theme: preview.theme
                    Layout.fillWidth: true
                    enabled: inspector.trace !== null && inspector.trace.duration > 0
                    text: "비교 기준 저장"
                    onClicked: inspector.pinBaseline()
                }
                TouchButton {
                    objectName: "motionClearBaseline"
                    theme: preview.theme
                    Layout.fillWidth: true
                    enabled: inspector.comparisonTrace !== null
                    text: "기준 지우기"
                    onClicked: inspector.clearBaseline()
                }
            }
            Text {
                objectName: "motionComparisonMetrics"
                Layout.fillWidth: true
                visible: inspector.comparisonTrace !== null
                text: !inspector.comparable ? "기준과 같은 영역·시나리오를 선택하세요."
                    : !inspector.trace ? "비교 기준 유지 · 새 설정에서 동일 입력을 재생하세요."
                    : "회색 기준 / 강조색 현재 · 시간 "
                        + inspector.signed(inspector.trace.duration - inspector.comparisonTrace.duration, 0) + " ms · 반동 "
                        + inspector.signed(inspector.trace.overshoot - inspector.comparisonTrace.overshoot, 1) + " px · 최대 속도 "
                        + inspector.signed(inspector.trace.peakSpeed - inspector.comparisonTrace.peakSpeed, 0) + " px/s"
                wrapMode: Text.Wrap
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.theme.typeScale.caption
            }
            // Keep the plot static during playback; the lightweight slider
            // below tracks time without repainting the entire Canvas.
            Slider {
                id: timeline
                objectName: "motionTimeline"
                Layout.fillWidth: true
                from: 0
                to: 1
                stepSize: 0.001
                value: gesturePreview.playhead
                enabled: inspector.trace !== null && inspector.trace.duration > 0
                Accessible.name: "모션 시간 탐색"
                onMoved: gesturePreview.seek(value)
            }
            Text {
                Layout.fillWidth: true
                objectName: "motionTimelineReadout"
                text: inspector.trace ? Math.round(gesturePreview.modelTime) + " / " + inspector.trace.duration
                    + " ms · " + Math.round(gesturePreview.modelVelocity) + " px/s · "
                    + Math.round(gesturePreview.modelAcceleration) + " px/s²" : "재생 후 시간을 탐색할 수 있습니다."
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.theme.typeScale.caption
                wrapMode: Text.Wrap
            }
            Segmented {
                objectName: "motionPlaybackRates"
                theme: preview.theme
                Layout.fillWidth: true
                label: "미리보기 재생 속도"
                options: [["0.1", "0.1×"], ["0.25", "0.25×"], ["0.5", "0.5×"], ["1", "1×"], ["2", "2×"]]
                current: String(gesturePreview.playbackRate)
                onChosen: value => gesturePreview.playbackRate = Number(value)
            }
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    objectName: "motionReplayRecorded"
                    theme: preview.theme
                    Layout.fillWidth: true
                    enabled: gesturePreview.recorded !== null && motion.spatial
                    text: "기록 재생"
                    onClicked: gesturePreview.replayRecorded()
                }
                TouchButton {
                    objectName: "motionClearRecording"
                    theme: preview.theme
                    Layout.fillWidth: true
                    enabled: gesturePreview.recorded !== null
                    text: "기록 지우기"
                    onClicked: gesturePreview.clearRecording()
                }
            }
            Text {
                objectName: "motionRecordingStatus"
                Layout.fillWidth: true
                text: gesturePreview.recorded ? "입력 " + gesturePreview.recorded.samples.length + "점 · "
                    + gesturePreview.recorded.duration + " ms · 설정 변경 후 동일 입력 재생 가능"
                    : "스와이프 입력을 메모리에 기록합니다 (최대 8초, 512점)."
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.theme.typeScale.caption
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: "프레임 진단"
                    color: preview.theme.ink
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.control
                }
                Switch {
                    objectName: "motionFrameDiagnostics"
                    checked: gesturePreview.frameDiagnostics
                    Accessible.name: "미리보기 프레임 진단"
                    onToggled: gesturePreview.frameDiagnostics = checked
                }
            }
            ColumnLayout {
                id: frameDetails
                property bool showExport: false
                visible: gesturePreview.frameDiagnostics
                Layout.fillWidth: true
                spacing: 4
                Segmented {
                    objectName: "motionFrameBudget"
                    theme: preview.theme
                    Layout.fillWidth: true
                    label: "목표 주사율 (측정 기준)"
                    options: [["60", "60"], ["90", "90"], ["120", "120"], ["144", "144"], ["240", "240"]]
                    current: String(gesturePreview.targetRefresh)
                    onChosen: value => gesturePreview.targetRefresh = Number(value)
                }
                Text {
                    objectName: "motionFrameReport"
                    Layout.fillWidth: true
                    text: gesturePreview.measuringFrames ? "Qt 애니메이션 프레임 수집 중"
                        : gesturePreview.frameReport.count === 0 ? "재생하여 프레임 간격을 수집하세요."
                        : gesturePreview.frameReport.count + "점 · p50 " + gesturePreview.frameReport.p50.toFixed(1)
                            + " · p95 " + gesturePreview.frameReport.p95.toFixed(1)
                            + " · p99 " + gesturePreview.frameReport.p99.toFixed(1) + " ms · 예산 "
                            + gesturePreview.frameReport.budget.toFixed(2) + " ms 초과 "
                            + gesturePreview.frameReport.overBudget + "점 ("
                            + Math.round(100 * gesturePreview.frameReport.overBudgetRatio) + "%) · 최장 연속 "
                            + gesturePreview.frameReport.longestLateRun + "점"
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                    wrapMode: Text.Wrap
                }
                Text {
                    objectName: "motionFrameDisplayContext"
                    Layout.fillWidth: true
                    readonly property var context: gesturePreview.measuringFrames
                        ? gesturePreview.frameContext : gesturePreview.lastFrameContext
                    readonly property var display: context.display
                    visible: !!display && (gesturePreview.measuringFrames || gesturePreview.frameReport.count>0)
                    text: display ? display.width + " × " + display.height + " · DPR " + display.dpr
                        + " · " + display.renderer + " · 수집 기준 " + context.captureTargetHz + "Hz" : ""
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                    wrapMode: Text.Wrap
                }
                Text {
                    Layout.fillWidth: true
                    visible: gesturePreview.frameDisplayInvalidated
                    text: "수집 중 화면 정보 변경: 이번 기록은 제외됩니다."
                    color: preview.theme.berry
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                    wrapMode: Text.Wrap
                }
                Row {
                    id: timingBands
                    objectName: "motionFrameBands"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 10
                    visible: gesturePreview.frameReport.count > 0
                    Accessible.name: "프레임 간격 분포"
                    spacing: 0
                    Repeater {
                        model: gesturePreview.frameReport.bands
                        Rectangle {
                            required property int index
                            required property int modelData
                            width: timingBands.width * modelData / Math.max(1, gesturePreview.frameReport.count)
                            height: timingBands.height
                            color: [preview.theme.secondary, preview.theme.tint, preview.theme.berry, preview.theme.ink][index]
                        }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: timingBands.visible
                    text: "예산 이내 " + gesturePreview.frameReport.bands[0] + " · 1–2배 "
                        + gesturePreview.frameReport.bands[1] + " · 2–4배 " + gesturePreview.frameReport.bands[2]
                        + " · 4배 초과 " + gesturePreview.frameReport.bands[3]
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                    wrapMode: Text.Wrap
                }
                RowLayout {
                    Layout.fillWidth: true
                    visible: gesturePreview.frameReport.count > 0 && !gesturePreview.measuringFrames
                    TouchButton {
                        objectName: "motionFrameExportToggle"
                        theme: preview.theme
                        Layout.fillWidth: true
                        text: frameDetails.showExport ? "JSON 닫기" : "진단 JSON"
                        onClicked: frameDetails.showExport = !frameDetails.showExport
                    }
                    TouchButton {
                        objectName: "motionFrameClear"
                        theme: preview.theme
                        Layout.fillWidth: true
                        text: "기록 지우기"
                        onClicked: {
                            frameDetails.showExport = false;
                            gesturePreview.clearFrameReport();
                        }
                    }
                }
                ScrollView {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 132
                    visible: frameDetails.showExport && gesturePreview.frameReport.count > 0 && !gesturePreview.measuringFrames
                    TextArea {
                        objectName: "motionFrameExportText"
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.WrapAnywhere
                        text: gesturePreview.frameExport
                        color: preview.theme.ink
                        font.family: preview.theme.fontFamily
                        font.pixelSize: preview.theme.typeScale.caption
                        Accessible.name: "프레임 진단 JSON"
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: "Qt 콜백 간격 기준 · GPU 표시 시각이나 실제 터치 지연은 아님"
                    color: preview.theme.secondary
                    font.family: preview.theme.fontFamily
                    font.pixelSize: preview.theme.typeScale.caption
                    wrapMode: Text.Wrap
                }
            }
            Text {
                objectName: "motionCurveMetrics"
                Layout.fillWidth: true
                text: inspector.trace ? "최대 반동 " + inspector.trace.overshoot.toFixed(1) + " px · 최대 속도 "
                    + Math.round(inspector.trace.peakSpeed) + " px/s (" + Math.round(inspector.trace.peakTime) + " ms)"
                    + " · 가속도 경계 최대 차이 " + Math.round(inspector.trace.maxAccelerationJump) + " px/s²" : "스와이프하거나 재생하여 곡선을 확인하세요."
                color: preview.theme.secondary
                font.family: preview.theme.fontFamily
                font.pixelSize: preview.theme.typeScale.caption
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                TouchButton {
                    theme: preview.theme
                    Layout.fillWidth: true
                    text: preview.gestureScenario === "exit" ? "느린 퇴장" : "느린 복귀"
                    onClicked: gesturePreview.replay(0)
                }
                TouchButton {
                    theme: preview.theme
                    Layout.fillWidth: true
                    text: preview.gestureScenario === "exit" ? "빠른 퇴장" : "빠른 복귀"
                    onClicked: gesturePreview.replay(-1400)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            TouchButton {
                objectName: "motionReplay"
                theme: preview.theme
                Layout.fillWidth: true
                symbol: "media-playback-start"
                text: "다시 재생"
                onClicked: preview.replay()
            }
            TouchButton {
                objectName: "motionPreviewToggle"
                theme: preview.theme
                Layout.fillWidth: true
                visible: preview.mode === "sheet" || preview.mode === "dock"
                text: preview.open ? "닫아보기" : "열어보기"
                onClicked: preview.togglePanel()
            }
        }
        Text {
            objectName: "motionPreviewState"
            Layout.fillWidth: true
            visible: text !== ""
            text: !motion.enabled ? "애니메이션이 꺼져 있어 바로 바뀝니다."
                : preview.theme.reducedMotion ? "움직임 줄이기가 켜져 있습니다."
                : !motion.spatial ? (motion.fade ? "이동 없이 페이드만 보입니다." : "이동과 페이드 없이 바로 바뀝니다.")
                : ""
            wrapMode: Text.Wrap
            color: preview.theme.secondary
            font.family: preview.theme.fontFamily
            font.pixelSize: preview.theme.typeScale.caption
        }
    }
}
