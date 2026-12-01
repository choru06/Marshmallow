pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as QQC
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import "design.js" as Design
import "icons/Fluent.js" as Fluent

Scope {
    id: scene
    required property var targetScreen
    required property var theme
    required property var clock
    property bool blurAvailable: false
    readonly property color panelColor: theme.surfaceColor(blurAvailable)
    property string page: ""
    property string displayedPage: ""
    onPageChanged: if (page !== "") displayedPage = page
    property var shortcuts: []
    property var modules: []
    property var windows: []
    property bool pairingVerified: false
    property bool notificationModule: false
    property string notificationPhase: "idle"
    readonly property bool notificationBusy: notificationPhase !== "idle"
    property var sound: null
    property string windowMessage: ""
    property string actionMessage: ""
    readonly property string helper: Quickshell.shellPath("bridge.py")

    function openPage(name) {
        if (notificationBusy || (content.item && content.item.operationBusy)) return;
        page = name;
        actionMessage = "";
        if (name === "windows") refreshWindows();
        if (name === "controls") readSound.running = true;
    }
    function refreshWindows() {
        if (!readWindows.running) readWindows.running = true;
    }
    function runAction(verb, arg) {
        if (action.running) return;
        actionMessage = "";
        action.verb = verb;
        action.command = ["python3", helper, verb, arg];
        action.running = true;
    }
    function parse(text) {
        try { return JSON.parse(text); } catch (_) { return {ok: false}; }
    }
    function openNotifications() {
        if (page !== "controls" || notificationBusy) return;
        if (!notificationModule) {
            actionMessage = "이 환경에서 알림 센터를 열 수 없습니다.";
            return;
        }
        actionMessage = "";
        notificationPhase = "loading";
        notificationAction.source = Qt.resolvedUrl("NotificationAction.qml");
        Qt.callLater(prepareNotificationAction);
    }
    function prepareNotificationAction() {
        if (notificationPhase !== "loading") return;
        if (notificationAction.status === Loader.Error) {
            finishNotification("알림 센터 모듈을 불러올 수 없습니다.");
            return;
        }
        if (notificationAction.status !== Loader.Ready) return;
        const item = notificationAction.item;
        if (!item || item.busy || typeof item.open !== "function") {
            finishNotification("알림 센터가 준비되지 않았습니다.");
            return;
        }
        notificationPhase = "closing";
        page = "";
        Qt.callLater(beginNotificationAction);
    }
    function beginNotificationAction() {
        if (notificationPhase !== "closing" || overlay.visible) return;
        const adapter = notificationAction.item;
        if (!adapter || adapter.busy || typeof adapter.open !== "function") {
            finishNotification("알림 센터가 준비되지 않았습니다.");
            return;
        }
        notificationPhase = "opening";
        try { adapter.open(); }
        catch (_) { finishNotification("알림 센터에 연결할 수 없습니다."); }
    }
    function finishNotification(reason) {
        if (!notificationBusy || notificationPhase === "finishing") return;
        notificationPhase = "finishing";
        // Release this request's adapter after its signal has returned.
        Qt.callLater(() => {
            notificationAction.source = "";
            notificationPhase = "idle";
            if (reason) {
                if (page !== "controls") openPage("controls");
                actionMessage = reason;
            }
        });
    }
    Loader {
        id: notificationAction
        onStatusChanged: Qt.callLater(scene.prepareNotificationAction)
    }
    Connections {
        target: notificationAction.item
        function onOpened() {
            if (scene.notificationPhase === "opening") scene.finishNotification("");
        }
        function onFailed(reason) {
            if (scene.notificationPhase === "opening")
                scene.finishNotification(reason ? "알림 센터를 열 수 없습니다. " + reason : "알림 센터를 열 수 없습니다.");
        }
    }
    onNotificationModuleChanged: {
        if (!notificationModule && notificationBusy) finishNotification("알림 센터 모듈을 찾을 수 없습니다.");
    }

    Process {
        command: ["python3", scene.helper, "capabilities"]
        running: true
        stdout: StdioCollector {
            onStreamFinished: {
                const result = scene.parse(text);
                if (result.ok) {
                    scene.shortcuts = result.value.shortcuts;
                    scene.modules = result.value.modules;
                    scene.pairingVerified = result.value.pairing === true;
                    scene.notificationModule = result.value.notifications === true;
                }
            }
        }
    }
    Process {
        id: readWindows
        command: ["python3", scene.helper, "windows"]
        stdout: StdioCollector {
            onStreamFinished: {
                const result = scene.parse(text);
                const current = result.ok ? result.value : [];
                if (JSON.stringify(current) !== JSON.stringify(scene.windows))
                    scene.windows = current;
                scene.windowMessage = result.ok ? "열린 창이 없습니다." : "창 목록을 읽을 수 없습니다.";
            }
        }
    }
    Timer { interval: 3500; running: scene.page === "windows"; repeat: true; onTriggered: scene.refreshWindows() }
    Process {
        id: readSound
        command: ["python3", scene.helper, "volume"]
        stdout: StdioCollector {
            onStreamFinished: {
                const result = scene.parse(text);
                scene.sound = result.ok ? result.value : null;
            }
        }
    }
    Timer { interval: 4000; running: scene.page === "controls"; repeat: true; onTriggered: if (!action.running) readSound.running = true }
    Process {
        id: action
        property string verb: ""
        stdout: StdioCollector {
            onStreamFinished: {
                const result = scene.parse(text);
                if (!result.ok) {
                    scene.actionMessage = result.message || "실행하지 못했습니다. 다시 시도하세요.";
                    if (action.verb === "activate") scene.refreshWindows();
                } else if (action.verb === "sound") {
                    scene.sound = result.value;
                } else scene.page = "";
            }
        }
    }

    Variants {
        model: [0, 1, 2, 3]
        Corner {
            required property int modelData
            quadrant: modelData
            theme: scene.theme
            targetScreen: scene.targetScreen
        }
    }

    PanelWindow {
        id: top
        screen: scene.targetScreen
        anchors.top: true
        anchors.right: true
        margins.top: 0
        margins.right: 2
        implicitWidth: status.implicitWidth + 2 * statusShadow.padding
        implicitHeight: 32 + 2 * statusShadow.padding
        color: "transparent"
        mask: Region {
            Region { id: statusVisualRegion; item: statusBody; radius: statusBody.radius }
            // Extend the middle of the target upwards. Its visible cutouts
            // and the shadow below the chip still pass through to other apps.
            Region {
                x: statusBody.x + statusBody.radius
                y: status.y
                width: status.width - 2 * statusBody.radius
                height: status.height - statusBody.height
            }
        }
        BackgroundEffect.blurRegion: scene.blurAvailable ? statusVisualRegion : null
        exclusionMode: ExclusionMode.Normal
        exclusiveZone: 0
        WlrLayershell.namespace: "marshmallow-status"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
        WlrLayershell.layer: WlrLayer.Top
        Rectangle {
            id: statusBody
            anchors.fill: parent
            anchors.margins: statusShadow.padding
            radius: Math.min(scene.theme.radius, width / 2, height / 2)
            antialiasing: radius > 0
            color: status.visualFocus || status.down ? scene.theme.pressed : status.hovered ? scene.theme.hover : scene.panelColor
            SurfaceShadow { id: statusShadow; cornerRadius: statusBody.radius; depth: status.down ? 0.25 : 0.55 }
            RowLayout {
                id: statusRow
                anchors.centerIn: parent
                spacing: 6
                Text {
                    text: status.text
                    font.family: scene.theme.fontFamily
                    font.pixelSize: 15
                    font.weight: Font.DemiBold
                    font.variableAxes: scene.theme.fontAxes(Font.DemiBold)
                    color: scene.theme.ink
                }
                Image {
                    source: Fluent.urlFor("configure")
                    sourceSize: Qt.size(14, 14)
                    Layout.preferredWidth: 14
                    Layout.preferredHeight: 14
                    fillMode: Image.PreserveAspectFit
                }
            }
        }
        QQC.AbstractButton {
            id: status
            x: statusBody.x
            y: statusBody.y + statusBody.height - height
            implicitWidth: Math.max(Design.touchTarget + 32, statusRow.implicitWidth + 20)
            width: statusBody.width
            height: Design.touchTarget
            text: Qt.formatTime(scene.clock.date, "HH:mm")
            Accessible.name: "제어 센터 열기, " + text
            focusPolicy: Qt.StrongFocus
            hoverEnabled: true
            contentItem: null
            background: null
            onClicked: scene.openPage("controls")
        }
    }
    PanelWindow {
        id: dock
        screen: scene.targetScreen
        anchors.bottom: true
        implicitWidth: dockRow.implicitWidth + 16 + 2 * dockShadow.padding
        implicitHeight: 66 + 2 * dockShadow.padding
        color: "transparent"
        mask: Region { item: dockBody; radius: dockBody.radius }
        BackgroundEffect.blurRegion: scene.blurAvailable ? dock.mask : null
        exclusionMode: ExclusionMode.Normal
        exclusiveZone: 0
        WlrLayershell.namespace: "marshmallow-dock"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
        WlrLayershell.layer: WlrLayer.Top
        Rectangle {
            id: dockBody
            anchors.fill: parent
            anchors.margins: dockShadow.padding
            radius: Math.min(scene.theme.radius, width / 2, height / 2)
            antialiasing: radius > 0
            color: scene.panelColor
            SurfaceShadow { id: dockShadow; cornerRadius: dockBody.radius }
            RowLayout {
                id: dockRow
                anchors.centerIn: parent
                spacing: 8
                TouchButton {
                    theme: scene.theme
                    symbol: "view-grid"
                    text: "앱"
                    label: "앱 보관함"
                    accent: true
                    onClicked: scene.openPage("apps")
                }
                TouchButton {
                    theme: scene.theme
                    symbol: "preferences-system-windows"
                    text: "열린 창"
                    filled: false
                    onClicked: scene.openPage("windows")
                }
            }
        }
    }
    PanelWindow {
        id: overlay
        screen: scene.targetScreen
        anchors { left: true; right: true; top: true; bottom: true }
        visible: scene.page !== "" || (scene.theme.motionEnabled && content.reveal > 0)
        onVisibleChanged: if (!visible && scene.notificationPhase === "closing") Qt.callLater(scene.beginNotificationAction)
        color: "transparent"
        // Keep the dismissible backdrop while passing the sheet's soft shadow
        // and rounded cutouts through to the window underneath.
        mask: Region {
            width: scene.page !== "" ? overlay.width : 0
            height: scene.page !== "" ? overlay.height : 0
            radius: scene.theme.roundedEdges ? scene.theme.edgeRadius : 0
            readonly property var sheet: scene.page !== "" && content.item && !content.item.full ? content.item : null
            readonly property int pad: sheet ? sheet.shadowPadding : 0
            id: overlayMask
            Region {
                intersection: Intersection.Subtract
                x: overlayMask.sheet ? Math.floor(overlayMask.sheet.panelBounds.x) - overlayMask.pad : 0
                y: overlayMask.sheet ? Math.floor(overlayMask.sheet.panelBounds.y) - overlayMask.pad : 0
                width: overlayMask.sheet ? Math.ceil(overlayMask.sheet.panelBounds.width) + 2 * overlayMask.pad : 0
                height: overlayMask.sheet ? Math.ceil(overlayMask.sheet.panelBounds.height) + 2 * overlayMask.pad : 0
                radius: overlayMask.sheet ? overlayMask.sheet.panelRadius + overlayMask.pad : 0
            }
            Region {
                id: sheetHit
                x: overlayMask.sheet ? Math.round(overlayMask.sheet.panelBounds.x) : 0
                y: overlayMask.sheet ? Math.round(overlayMask.sheet.panelBounds.y) : 0
                width: overlayMask.sheet ? overlayMask.sheet.panelBounds.width : 0
                height: overlayMask.sheet ? overlayMask.sheet.panelBounds.height : 0
                radius: overlayMask.sheet ? overlayMask.sheet.panelRadius : 0
            }
        }
        BackgroundEffect.blurRegion: scene.blurAvailable && overlayMask.sheet ? sheetHit : null
        exclusionMode: ExclusionMode.Ignore
        WlrLayershell.namespace: "marshmallow-surface"
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: scene.page !== "" ? WlrKeyboardFocus.Exclusive : WlrKeyboardFocus.None
        Loader {
            id: content
            anchors.fill: parent
            active: overlay.visible
            focus: true
            property real reveal: scene.page === "" ? 0 : 1
            Behavior on reveal {
                NumberAnimation {
                    duration: scene.theme.duration(scene.page === "" ? Design.closeMs : Design.openMs)
                    easing.type: scene.page === "" ? Easing.OutCubic : Easing.OutBack
                    easing.overshoot: Design.overshoot * scene.theme.motionStrength
                }
            }
            opacity: scene.theme.motionEnabled && scene.theme.fades ? Math.max(0, Math.min(1, reveal)) : 1
            enabled: scene.page !== ""
            sourceComponent: Surface { stateModel: scene; reveal: content.reveal }
        }
    }
}
