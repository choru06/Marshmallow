pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "icons/Fluent.js" as Fluent
import "Format.js" as Format
import "standalone/StandaloneLogic.js" as Standalone

Item {
    id: controls
    required property var stateModel
    readonly property var theme: stateModel.theme
    MotionStyle { id: motion; theme: controls.theme; channel: "controls" }
    readonly property var device: stateModel.device
    // PipeWire's default output, read live so hardware keys and a new output show
    // at once. The polled snapshot is the fallback where PipeWire is unavailable.
    readonly property var liveVolume: stateModel.liveVolume || null
    readonly property var sound: liveVolume ? {value: liveVolume.percent, muted: liveVolume.muted === true}
                                            : (device && device.sound) || null
    readonly property var mic: (device && device.mic) || null
    readonly property bool micAvailable: (!!liveVolume && liveVolume.micAvailable === true) || (!!mic && mic.available === true)
    readonly property bool micMuted: liveVolume && liveVolume.micAvailable === true
        ? liveVolume.micMuted === true : !!mic && mic.muted === true
    readonly property bool hasLiveOutputs: !!liveVolume && Array.isArray(liveVolume.outputs) && liveVolume.outputs.length > 0
    readonly property var outputs: hasLiveOutputs ? liveVolume.outputs : device && Array.isArray(device.sinks) ? device.sinks : []
    readonly property var activeSinkId: liveVolume && liveVolume.defaultSink !== null && liveVolume.defaultSink !== undefined
        ? liveVolume.defaultSink : device ? device.defaultSink : null
    readonly property var activeOutput: outputs.find(output => output.id === activeSinkId) || null
    readonly property bool hasOutputs: outputs.length > 0 || (!!sound && sound.value >= 0)
    readonly property var wifi: (device && device.wifi) || null
    readonly property var bluetooth: (device && device.bluetooth) || null
    readonly property var dnd: (device && device.dnd) || null
    readonly property bool hasBrightness: !!device && typeof device.brightness === "number" && Number.isFinite(device.brightness)
    readonly property var modules: stateModel.standaloneMode === true ? [] : stateModel.modules || []
    readonly property var displays: stateModel.standaloneMode === true ? (stateModel.standaloneDisplays || []) : []
    readonly property var displayLayout: Standalone.screenLayout(stateModel.standaloneMode === true ? (stateModel.standaloneScreens || []) : [])
    readonly property string currentDisplay: stateModel.targetScreen ? String(stateModel.targetScreen.name) : ""
    function displayGeometry(name) { return displayLayout.find(row=>row.name===name) || null; }
    readonly property var sessionActions: stateModel.sessionActions || []
    readonly property var idleInhibit: stateModel.standaloneMode === true ? (stateModel.idleInhibit || null) : null
    property bool logoutConfirmation: false
    property bool suspendConfirmation: false
    property bool diagnosticsExpanded: false
    property var diagnosticRows: []
    property string diagnosticMessage: ""
    function refreshDiagnostics() {
        if (stateModel.standaloneMode !== true || !diagnosticsExpanded || diagnosticsRequest.running) return;
        diagnosticRows=[];
        diagnosticMessage=qsTr("세션을 확인하는 중입니다.");
        if (!diagnosticsRequest.start(["python3","-B",Quickshell.shellPath("standalone/session_diagnostics.py"),"--bridge"]))
            diagnosticMessage=qsTr("진단을 시작하지 못했습니다.");
    }
    BridgeProcess {
        id: diagnosticsRequest
        objectName: "standaloneDiagnosticRequest"
        onFinished: result => {
            if (!controls.diagnosticsExpanded || controls.stateModel.standaloneMode !== true) return;
            const rows=result.ok ? Standalone.diagnosticRows(result.value) : null;
            controls.diagnosticRows=rows || [];
            controls.diagnosticMessage=rows ? qsTr("현재 관측된 상태입니다. 실제 캡처·입력·잠금 동작을 보장하지 않습니다.")
                : qsTr("세션 진단에 실패했습니다. 다시 확인하세요.");
        }
    }
    Timer { id: logoutDeadline; interval: 15000; onTriggered: controls.logoutConfirmation = false }
    Timer { id: suspendDeadline; interval: 15000; onTriggered: controls.suspendConfirmation = false }
    onSessionActionsChanged: {
        if (!sessionActions.includes("logout")) { logoutConfirmation=false; logoutDeadline.stop(); }
        if (!sessionActions.includes("suspend")) { suspendConfirmation=false; suspendDeadline.stop(); }
    }
    // System Settings modules offered by name, when installed.
    readonly property var systemPages: [["kcm_kscreen", "화면", "display"], ["kcm_networkmanagement", "인터넷", "wifi"],
                                        ["kcm_pulseaudio", "소리", "audio-volume-high"], ["kcm_bluetooth", "블루투스", "bluetooth"]]
    implicitHeight: contents.implicitHeight
    // Cards follow the roundness setting like every Group on this sheet.
    readonly property real cardRadius: typeof theme.surfaceRoundness === "number" ? theme.surfaceRoundness : theme.radius

    onVisibleChanged: if (!visible) { radioDrawer.expanded = false; logoutConfirmation = false; logoutDeadline.stop(); suspendConfirmation=false; suspendDeadline.stop(); diagnosticsExpanded=false; diagnosticRows=[]; diagnosticMessage=""; }
    onWifiChanged: if (!wifi && radioDrawer.isWifi) radioDrawer.expanded = false
    onBluetoothChanged: if (!bluetooth && !radioDrawer.isWifi) radioDrawer.expanded = false

    // The same "04:57" / "1:02:03" the island and the desktop timer show.
    function clock(seconds) { return Format.countdown(seconds); }

    function openModule(module) {
        if (typeof stateModel.openModule === "function") {
            stateModel.openModule(module);
        } else {
            Quickshell.execDetached(["systemsettings", module]);
            stateModel.page = "";
        }
    }

    function toggleRadioDrawer(action) {
        const wifiDrawer = action === "wifi";
        if (radioDrawer.expanded && radioDrawer.isWifi === wifiDrawer) {
            radioDrawer.expanded = false;
            return;
        }
        radioDrawer.isWifi = wifiDrawer;
        radioDrawer.expanded = true;
        stateModel.runAction(wifiDrawer ? "wifi-list" : "bt-list", "");
    }

    component ActionButton: TouchButton {
        theme: controls.theme
        baseHeight: 48
        property var keyboardAction: () => click()
        function activateFromKey(event) {
            event.accepted = true;
            if (!event.isAutoRepeat && enabled) keyboardAction();
        }
        Keys.onReturnPressed: event => activateFromKey(event)
        Keys.onEnterPressed: event => activateFromKey(event)
    }

    component Chevron: ShellGlyph {
        id: glyph
        property bool expanded: false
        property bool snappingMotion: false
        theme: controls.theme
        source: Fluent.urlFor("next")
        width: 18
        height: 18
        rotation: expanded ? 90 : 0
        Behavior on rotation {
            enabled: motion.spatial && controls.visible && !glyph.snappingMotion
            NumberAnimation { duration: motion.duration("settle"); easing.type: Easing.OutCubic }
        }
        Connections {
            target: motion
            function onSignatureChanged() {
                glyph.snappingMotion = true;
                glyph.rotation = Qt.binding(() => glyph.expanded ? 90 : 0);
                glyph.snappingMotion = false;
            }
        }
    }

    component InlineDrawer: Item {
        id: drawer
        default property alias rows: card.rows
        property bool expanded: false
        property bool snappingMotion: false
        property real reveal: expanded ? 1 : 0
        Layout.fillWidth: true
        implicitHeight: card.implicitHeight * reveal
        visible: expanded || reveal > 0
        clip: reveal < 1
        Behavior on reveal {
            enabled: motion.spatial && controls.visible && !drawer.snappingMotion
            NumberAnimation {
                duration: motion.duration(drawer.expanded ? "enter" : "exit")
                easing.type: Easing.OutCubic
                onRunningChanged: if (!running && drawer.expanded) scroller.revealFocus()
            }
        }
        Connections {
            target: motion
            function onSignatureChanged() {
                drawer.snappingMotion = true;
                drawer.reveal = Qt.binding(() => drawer.expanded ? 1 : 0);
                drawer.snappingMotion = false;
            }
        }
        Group {
            id: card
            theme: controls.theme
            width: drawer.width
            height: implicitHeight
            enabled: drawer.expanded
            opacity: motion.fade ? drawer.reveal : 1
        }
    }

    component DrawerRow: ActionButton {
        id: row
        property string status: ""
        property bool current: false
        property bool navigation: false
        plain: true
        Layout.fillWidth: true
        leftPadding: 12
        rightPadding: 12
        curve: Math.min(controls.cardRadius, 12)
        Accessible.description: status
        contentItem: RowLayout {
            spacing: 8
            Text {
                Layout.fillWidth: true
                text: row.text
                textFormat: Text.PlainText
                elide: Text.ElideRight
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                font.pixelSize: controls.theme.typeScale.control
                color: row.navigation && !row.visualFocus && !row.down ? controls.theme.berry : row.background.foreground
            }
            Rectangle {
                visible: row.current
                implicitWidth: 8
                implicitHeight: 8
                radius: 4
                color: controls.theme.berry
            }
            Text {
                visible: text !== ""
                text: row.status
                font.family: controls.theme.fontFamily
                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                font.pixelSize: controls.theme.typeScale.caption
                color: controls.theme.secondary
            }
            Chevron {
                visible: row.navigation
                tone: controls.theme.berry
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
        }
    }

    component DrawerMessage: Text {
        Layout.fillWidth: true
        Layout.preferredHeight: 48
        leftPadding: 12
        rightPadding: 12
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        font.family: controls.theme.fontFamily
        font.variableAxes: controls.theme.fontAxes(Font.Normal)
        font.pixelSize: controls.theme.typeScale.control
        color: controls.theme.secondary
    }

    component ShortcutTile: ActionButton {
        id: shortcut
        property string note: ""
        property bool wrapLabel: true
        property bool hasChevron: false
        property bool expanded: false
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        implicitWidth: 48
        implicitHeight: Math.max(48, shortcutContent.implicitHeight + 12)
        leftPadding: 8
        rightPadding: 8
        Accessible.description: note
        contentItem: RowLayout {
            id: shortcutContent
            transform: Translate {
                x: shortcut.background.contentOffsetX
                y: shortcut.background.contentOffset
            }
            spacing: 6
            ShellGlyph {
                visible: shortcut.symbol !== ""
                theme: controls.theme
                source: Fluent.urlFor(shortcut.symbol)
                tone: shortcut.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: shortcut.text
                    textFormat: Text.PlainText
                    wrapMode: shortcut.wrapLabel ? Text.Wrap : Text.NoWrap
                    elide: shortcut.wrapLabel ? Text.ElideNone : Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.DemiBold)
                    font.weight: Font.DemiBold
                    font.pixelSize: controls.theme.typeScale.control
                    color: shortcut.background.foreground
                }
                Text {
                    visible: shortcut.note !== ""
                    Layout.fillWidth: true
                    text: shortcut.note
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: shortcut.background.foreground
                }
            }
            Chevron {
                visible: shortcut.hasChevron
                expanded: shortcut.expanded
                tone: shortcut.background.foreground
                Layout.preferredWidth: 18
                Layout.preferredHeight: 18
            }
        }
    }

    component RadioTile: RowLayout {
        id: radio
        property alias text: power.text
        property alias on: power.on
        property alias status: power.status
        required property string action
        required property string drawerLabel
        readonly property bool expanded: radioDrawer.expanded && radioDrawer.isWifi === (action === "wifi")
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        spacing: 4

        ToggleTile {
            id: power
            objectName: radio.action + "Toggle"
            symbol: radio.action
            onClicked: {
                controls.stateModel.runAction(radio.action, on ? "off" : "on");
                if (!on && radio.expanded)
                    controls.stateModel.runAction(radio.action === "wifi" ? "wifi-list" : "bt-list", "");
            }
        }
        ActionButton {
            id: toggleDrawer
            objectName: radio.action + "Settings"
            Layout.preferredWidth: 48
            Layout.fillHeight: true
            label: radio.drawerLabel
            Accessible.expandable: true
            Accessible.expanded: radio.expanded
            contentItem: Item {
                transform: Translate {
                    x: toggleDrawer.background.contentOffsetX
                    y: toggleDrawer.background.contentOffset
                }
                Chevron {
                    anchors.centerIn: parent
                    expanded: radio.expanded
                    tone: toggleDrawer.background.foreground
                }
            }
            onClicked: controls.toggleRadioDrawer(radio.action)
        }
    }

    // A radio that is on carries the accent colour. One that is off stays quiet.
    component ToggleTile: Button {
        id: tile
        property bool on: false
        property string symbol: ""
        property string status: ""
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 48
        implicitHeight: 60
        leftPadding: 10
        rightPadding: 10
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        Accessible.description: status
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: on
        Accessible.onToggleAction: if (tile.enabled) tile.click()
        readonly property bool lit: on && !down && !visualFocus
        Keys.onReturnPressed: event => {
            event.accepted = true;
            if (!event.isAutoRepeat && enabled) click();
        }
        Keys.onEnterPressed: event => {
            event.accepted = true;
            if (!event.isAutoRepeat && enabled) click();
        }
        background: Rectangle {
            id: tileFace
            property bool snappingMotion: false
            radius: Math.min(controls.cardRadius, height / 2)
            border.width: tile.visualFocus ? 2 : 0
            border.color: controls.theme.berry
            readonly property color targetColor: tile.down || tile.visualFocus ? controls.theme.pressed : tile.on ? controls.theme.berry
                 : tile.hovered ? controls.theme.hover : controls.theme.card
            color: targetColor
            Behavior on color {
                id: tileColorBehavior
                enabled: motion.enabled && !tileFace.snappingMotion
                ColorAnimation { id: tileColorMotion; duration: motion.duration(Qt.colorEqual(tileColorBehavior.targetValue, controls.theme.pressed) ? "press" : "fade") }
            }
            // A tile dips a little under the finger.
            readonly property real targetScale: tile.down ? motion.pressedScale : 1
            scale: targetScale
            Behavior on scale {
                id: tileScaleBehavior
                enabled: motion.spatial && !tileFace.snappingMotion
                NumberAnimation {
                    id: tileScaleMotion
                    duration: motion.duration(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.type: motion.easing(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.bezierCurve: motion.bezierCurve(tileScaleBehavior.targetValue < 1 ? "press" : "release")
                    easing.overshoot: motion.overshoot
                }
            }
            Connections {
                target: motion
                function onSignatureChanged() {
                    tileFace.snappingMotion = true;
                    tileFace.scale = Qt.binding(() => tileFace.targetScale);
                    tileFace.color = Qt.binding(() => tileFace.targetColor);
                    tileFace.snappingMotion = false;
                }
            }
        }
        contentItem: RowLayout {
            spacing: 8
            Rectangle {
                Layout.preferredWidth: 30
                Layout.preferredHeight: 30
                radius: 15
                color: tile.lit ? Qt.rgba(controls.theme.paper.r, controls.theme.paper.g, controls.theme.paper.b, 0.18)
                                : controls.theme.tint
                ShellGlyph {
                    anchors.centerIn: parent
                    width: 18
                    height: 18
                    theme: controls.theme
                    tone: tile.lit ? controls.theme.paper : controls.theme.berry
                    source: Fluent.urlFor(tile.symbol)
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 3
                Text {
                    Layout.fillWidth: true
                    text: tile.text
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: controls.theme.typeScale.control
                    color: tile.lit ? controls.theme.paper : controls.theme.ink
                }
                Text {
                    Layout.fillWidth: true
                    text: tile.status
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: controls.theme.fontFamily
                    font.variableAxes: controls.theme.fontAxes(Font.Normal)
                    font.pixelSize: controls.theme.typeScale.caption
                    color: tile.lit ? controls.theme.paper : controls.theme.secondary
                }
            }
        }
    }

    Flickable {
        id: scroller
        anchors.fill: parent
        contentWidth: width
        contentHeight: contents.implicitHeight
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: contentHeight > height
        ScrollIndicator.vertical: ScrollIndicator {}
        function revealFocus() {
            const focused = controls.Window.window?.activeFocusItem;
            if (!focused) return;
            let ancestor = focused.parent;
            while (ancestor && ancestor !== contents) ancestor = ancestor.parent;
            if (!ancestor) return;
            const pos = focused.mapToItem(contents, 0, 0);
            if (pos.y < contentY) contentY = Math.max(0, pos.y - 4);
            else if (pos.y + focused.height > contentY + height)
                contentY = Math.min(Math.max(0, contentHeight - height), pos.y + focused.height - height + 4);
        }
        Connections {
            target: controls.Window.window
            function onActiveFocusItemChanged() { scroller.revealFocus(); }
        }
        ColumnLayout {
            id: contents
            width: scroller.width
            spacing: 12

            Group {
                objectName: "beginnerWelcome"
                visible: controls.theme.tipsSeen !== true
                theme: controls.theme
                ListRow {
                    objectName: "beginnerOpenTips"
                    theme: controls.theme
                    text: "처음 사용하시나요?"
                    note: "쓰는 법"
                    symbol: "help"
                    divider: false
                    function activateFromKey(event) {
                        event.accepted = true;
                        if (!event.isAutoRepeat && enabled) click();
                    }
                    Keys.onReturnPressed: event => activateFromKey(event)
                    Keys.onEnterPressed: event => activateFromKey(event)
                    onClicked: controls.stateModel.openPage("tips")
                }
            }

            // Month view, opened from the date under the clock. It is only built while open.
            Loader {
                Layout.fillWidth: true
                active: controls.stateModel.calendarOpen === true
                visible: active
                sourceComponent: Rectangle {
                    implicitHeight: calendar.implicitHeight + 28
                    radius: Math.min(controls.cardRadius, height / 2)
                    color: controls.theme.card
                    CalendarWidget {
                        id: calendar
                        objectName: "controlCalendar"
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        theme: controls.theme
                        today: controls.stateModel.clock.date
                    }
                }
            }

            GridLayout {
                id: toggles
                Layout.fillWidth: true
                visible: controls.wifi !== null || controls.bluetooth !== null || controls.dnd !== null || controls.sound !== null || !!controls.stateModel.notify
                readonly property bool wideRadios: width >= 360
                columns: width >= 240 ? 2 : 1
                columnSpacing: 8
                rowSpacing: 6
                RadioTile {
                    id: wifiTile
                    Layout.columnSpan: toggles.wideRadios ? 1 : toggles.columns
                    visible: controls.wifi !== null
                    action: "wifi"
                    drawerLabel: "저장된 Wi-Fi"
                    text: "Wi-Fi"
                    on: !!controls.wifi && controls.wifi.enabled === true
                    status: controls.wifi && controls.wifi.blocked === true ? "무선 차단됨"
                        : !on ? "꺼짐" : controls.wifi.name || "연결 안 됨"
                }
                RadioTile {
                    id: bluetoothTile
                    Layout.columnSpan: toggles.wideRadios ? 1 : toggles.columns
                    visible: controls.bluetooth !== null
                    action: "bluetooth"
                    drawerLabel: "페어링된 블루투스 기기"
                    text: "블루투스"
                    on: !!controls.bluetooth && controls.bluetooth.enabled === true
                    status: on ? "켜짐" : "꺼짐"
                }
                ToggleTile {
                    objectName: "dndToggle"
                    // With the shell's own notifications this is a shell setting. Otherwise it is Plasma's.
                    visible: !!controls.stateModel.notify || controls.dnd !== null
                    text: "방해 금지"
                    symbol: "moon"
                    on: controls.stateModel.quiet === true
                    status: on ? "알림 숨김" : "꺼짐"
                    onClicked: controls.stateModel.notify ? controls.theme.setOption("doNotDisturb", !on)
                                                          : controls.stateModel.runAction("dnd", on ? "off" : "on")
                }
                ToggleTile {
                    objectName: "muteToggle"
                    visible: controls.sound !== null
                    text: "음소거"
                    symbol: "audio-volume-high"
                    on: !!controls.sound && controls.sound.muted === true
                    status: on ? "소리 꺼짐" : "꺼짐"
                    onClicked: controls.stateModel.runAction("sound", "mute")
                }
            }

            InlineDrawer {
                id: radioDrawer
                objectName: "radioDrawer"
                property bool isWifi: true
                readonly property var radio: isWifi ? controls.wifi : controls.bluetooth
                readonly property bool radioOn: !!radio && radio.enabled && radio.blocked !== true
                readonly property var entries: controls.device
                    ? (isWifi ? controls.device.wifiList : controls.device.btDevices) : undefined
                readonly property string module: isWifi ? "kcm_networkmanagement" : "kcm_bluetooth"

                DrawerMessage {
                    objectName: "radioDrawerMessage"
                    visible: !radioDrawer.radioOn || !radioDrawer.entries || radioDrawer.entries.length === 0
                    text: {
                        if (!radioDrawer.radioOn) {
                            if (!radioDrawer.isWifi) return "블루투스가 꺼져 있습니다";
                            return radioDrawer.radio && radioDrawer.radio.blocked ? "Wi-Fi가 차단되어 있습니다" : "Wi-Fi가 꺼져 있습니다";
                        }
                        if (!radioDrawer.entries)
                            return controls.stateModel.actionMessage ? "목록을 불러오지 못했습니다" : "목록을 불러오는 중";
                        return radioDrawer.isWifi ? "저장된 네트워크가 없습니다" : "페어링된 기기가 없습니다";
                    }
                }
                Flickable {
                    id: radioList
                    objectName: "radioDrawerList"
                    Layout.fillWidth: true
                    implicitHeight: Math.min(contentHeight, 240)
                    contentWidth: width
                    contentHeight: radioRows.implicitHeight
                    interactive: contentHeight > height
                    flickableDirection: Flickable.VerticalFlick
                    boundsBehavior: Flickable.StopAtBounds
                    clip: true
                    ScrollIndicator.vertical: ScrollIndicator {}
                    Connections {
                        target: controls.Window.window
                        function onActiveFocusItemChanged() {
                            const focused = controls.Window.window?.activeFocusItem;
                            if (!focused) return;
                            let ancestor = focused.parent;
                            while (ancestor && ancestor !== radioRows) ancestor = ancestor.parent;
                            if (!ancestor) return;
                            const pos = focused.mapToItem(radioRows, 0, 0);
                            if (pos.y < radioList.contentY) radioList.contentY = Math.max(0, pos.y);
                            else if (pos.y + focused.height > radioList.contentY + radioList.height)
                                radioList.contentY = Math.min(Math.max(0, radioList.contentHeight - radioList.height),
                                                              pos.y + focused.height - radioList.height);
                        }
                    }
                    ColumnLayout {
                        id: radioRows
                        width: radioList.width
                        spacing: 0
                        Repeater {
                            model: radioDrawer.radioOn ? radioDrawer.entries || [] : []
                            DrawerRow {
                                required property var modelData
                                objectName: radioDrawer.isWifi ? "wifiProfile_" + modelData.name : "btDevice_" + modelData.address
                                text: modelData.name || modelData.address
                                current: radioDrawer.isWifi ? modelData.active === true : modelData.connected === true
                                status: current ? "연결됨" : radioDrawer.isWifi ? "" : "연결"
                                onClicked: {
                                    if (radioDrawer.isWifi) {
                                        if (!current) controls.stateModel.runAction("wifi-connect", modelData.name);
                                    } else controls.stateModel.runAction(current ? "bt-disconnect" : "bt-connect", modelData.address);
                                }
                            }
                        }
                    }
                }
                DrawerRow {
                    objectName: "radioDrawerSettings"
                    visible: controls.modules.includes(radioDrawer.module)
                    text: radioDrawer.isWifi ? "인터넷 설정 열기" : "블루투스 설정 열기"
                    navigation: true
                    onClicked: controls.openModule(radioDrawer.module)
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: controls.sound !== null || controls.hasBrightness || controls.micAvailable || controls.hasOutputs
                spacing: 6
                LevelBar {
                    objectName: "volumeBar"
                    theme: controls.theme
                    Layout.fillWidth: true
                    visible: controls.sound !== null
                    label: controls.sound && controls.sound.muted ? "음량 · 음소거" : "음량"
                    symbol: "audio-volume-high"
                    level: controls.sound ? Math.min(100, controls.sound.value) : 0
                    onSettled: level => controls.stateModel.runAction("volume", String(level))
                }
                LevelBar {
                    objectName: "brightnessBar"
                    theme: controls.theme
                    Layout.fillWidth: true
                    visible: controls.hasBrightness
                    label: "밝기"
                    symbol: "video-display-brightness"
                    level: controls.hasBrightness ? controls.device.brightness : 0
                    onSettled: level => controls.stateModel.runAction("brightness", String(level))
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: width >= 240 ? 2 : 1
                    columnSpacing: 6
                    rowSpacing: 6
                    visible: controls.micAvailable || controls.hasOutputs
                    ShortcutTile {
                        id: outputPicker
                        objectName: "audioOutputPicker"
                        visible: controls.hasOutputs
                        text: "소리 출력"
                        label: "소리 출력 선택"
                        note: (controls.activeOutput && controls.activeOutput.name) || "기본 출력"
                        hasChevron: true
                        Accessible.expandable: true
                        Accessible.expanded: expanded
                        onClicked: {
                            expanded = !expanded;
                            if (expanded && (!controls.hasLiveOutputs || !controls.liveVolume.sinkReady))
                                controls.stateModel.runAction("sinks", "");
                        }
                        onVisibleChanged: if (!visible) expanded = false
                    }
                    ShortcutTile {
                        objectName: "micToggle"
                        visible: controls.micAvailable
                        text: controls.micMuted ? "마이크 음소거" : "마이크 켜짐"
                        Accessible.description: controls.micMuted ? "누르면 마이크를 켭니다." : "누르면 마이크를 음소거합니다."
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: controls.micMuted
                        Accessible.onToggleAction: if (visible) click()
                        accent: controls.micMuted
                        onClicked: {
                            if (controls.liveVolume && controls.liveVolume.sourceReady) controls.liveVolume.toggleMic();
                            else controls.stateModel.runAction("mic", "toggle");
                        }
                    }
                }
                InlineDrawer {
                    expanded: outputPicker.expanded
                    DrawerMessage {
                        visible: controls.outputs.length === 0
                        text: {
                            if (controls.device && controls.device.sinks !== undefined) return "소리 출력 장치가 없습니다";
                            return controls.stateModel.actionMessage ? "소리 출력 장치를 불러오지 못했습니다"
                                                                     : "소리 출력 장치를 불러오는 중";
                        }
                    }
                    Repeater {
                        model: controls.outputs
                        DrawerRow {
                            id: output
                            required property var modelData
                            objectName: "audioOutput_" + modelData.id
                            text: modelData.name || "출력 장치 " + modelData.id
                            current: modelData.id === controls.activeSinkId
                            status: current ? "사용 중" : ""
                            onClicked: {
                                const id = modelData.id;
                                if (activeFocus) outputPicker.forceActiveFocus(focusReason);
                                outputPicker.expanded = false;
                                if (id === controls.activeSinkId) return;
                                if (controls.liveVolume && controls.liveVolume.sinkReady) controls.liveVolume.selectSink(id);
                                else controls.stateModel.runAction("set-sink", String(id));
                            }
                        }
                    }
                }
            }

            Loader {
                id: media
                objectName: "controlMediaLoader"
                Layout.fillWidth: true
                visible: status === Loader.Ready && item.present === true
                Component.onCompleted: setSource(Qt.resolvedUrl("MediaCard.qml"), {theme: controls.theme})
                Binding {
                    target: media.item
                    property: "media"
                    value: controls.stateModel.shellMedia || null
                    when: media.item !== null
                }
            }

            // The same timer is available in the widget board and the island.
            // Actions wrap on narrow sheets instead of squeezing the time label.
            Rectangle {
                id: timerCard
                readonly property var timer: controls.stateModel.shellTimer
                readonly property bool counting: !!timer && (timer.running || timer.paused)
                readonly property bool finished: !!timer && timer.finished
                Layout.fillWidth: true
                implicitHeight: timerLayout.implicitHeight + 24
                radius: Math.min(controls.cardRadius, height / 2)
                color: controls.theme.card
                ColumnLayout {
                    id: timerLayout
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 12
                    spacing: 10
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10
                        ShellGlyph {
                            theme: controls.theme
                            tone: controls.theme.berry
                            source: Fluent.urlFor("timer")
                            Layout.preferredWidth: 22
                            Layout.preferredHeight: 22
                        }
                        Text {
                            Layout.fillWidth: true
                            objectName: "timerHeading"
                            text: timerCard.finished ? "타이머가 끝났습니다" : timerCard.counting
                                ? (timerCard.timer.focus ? "집중 · " : "") + controls.clock(timerCard.timer.remaining)
                                : "타이머와 집중"
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Bold)
                            font.weight: Font.Bold
                            font.pixelSize: timerCard.counting ? 22 : controls.theme.typeScale.body
                            color: controls.theme.ink
                            Accessible.role: Accessible.Heading
                        }
                        Text {
                            visible: timerCard.counting && timerCard.timer.paused
                            text: "일시 정지"
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                            color: controls.theme.secondary
                        }
                    }
                    Rectangle {
                        visible: timerCard.counting || timerCard.finished
                        Layout.fillWidth: true
                        Layout.preferredHeight: 5
                        radius: 2.5
                        color: controls.theme.tint
                        Rectangle {
                            width: parent.width * (timerCard.timer ? timerCard.timer.progress : 0)
                            height: parent.height
                            radius: parent.radius
                            color: controls.theme.berry
                        }
                    }
                    Flow {
                        Layout.fillWidth: true
                        spacing: 6
                        enabled: !!timerCard.timer
                        Repeater {
                            model: [5, 10]
                            TouchButton {
                                required property int modelData
                                visible: !timerCard.counting && !timerCard.finished
                                theme: controls.theme
                                baseHeight: 48
                                curve: 24
                                plain: true
                                accent: true
                                text: modelData + "분"
                                label: modelData + "분 타이머 시작"
                                onClicked: timerCard.timer.start(modelData)
                            }
                        }
                        TouchButton {
                            objectName: "focusStart"
                            visible: !timerCard.counting && !timerCard.finished
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            strong: true
                            text: "집중 " + controls.theme.focusMinutes + "분"
                            label: text + (controls.stateModel.standaloneMode === true || controls.theme.shellNotifications ? ", 끝날 때까지 알림 팝업을 숨깁니다" : " 시작")
                            onClicked: timerCard.timer.startFocus()
                        }
                        TouchButton {
                            objectName: "breakStart"
                            visible: !timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            plain: true
                            text: "휴식 " + controls.theme.breakMinutes + "분"
                            label: text + " 시작"
                            onClicked: timerCard.timer.startBreak()
                        }
                        TouchButton {
                            objectName: "timerPause"
                            visible: timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            strong: true
                            symbol: timerCard.timer && timerCard.timer.paused ? "play" : "pause"
                            text: timerCard.timer && timerCard.timer.paused ? "재개" : "일시 정지"
                            label: "타이머 " + text
                            onClicked: timerCard.timer.togglePause()
                        }
                        TouchButton {
                            visible: timerCard.counting
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            plain: true
                            accent: true
                            text: "+1분"
                            label: "타이머 1분 더하기"
                            onClicked: timerCard.timer.add(1)
                        }
                        TouchButton {
                            objectName: "timerCancel"
                            visible: timerCard.counting || timerCard.finished
                            theme: controls.theme
                            baseHeight: 48
                            curve: 24
                            symbol: "window-close"
                            text: timerCard.finished ? "확인" : "취소"
                            label: timerCard.finished ? "타이머 완료 확인" : "타이머 취소"
                            onClicked: timerCard.timer.cancel()
                        }
                    }
                }
            }

            Loader {
                id: sessionCard
                Layout.fillWidth: true
                active: !!controls.stateModel.sessionExtras
                visible: active
                property int handledRequest: 0
                function revealRequested() {
                    const request = Number(controls.stateModel.sessionExtrasRequest) || 0;
                    if (!item || !request || request === handledRequest) return;
                    handledRequest = request;
                    Qt.callLater(() => {
                        if (!sessionCard.item || !sessionCard.visible) return;
                        const y = sessionCard.mapToItem(contents, 0, 0).y;
                        scroller.contentY = Math.max(0, Math.min(y, scroller.contentHeight - scroller.height));
                    });
                }
                onLoaded: revealRequested()
                Connections {
                    target: controls.stateModel
                    ignoreUnknownSignals: true
                    function onSessionExtrasRequestChanged() { sessionCard.revealRequested(); }
                }
                sourceComponent: SessionExtrasCard {
                    theme: controls.theme
                    extras: controls.stateModel.sessionExtras
                    stateModel: controls.stateModel
                    artwork: controls.stateModel.shellMedia ? controls.stateModel.shellMedia.artworkUrl || "" : ""
                }
            }

            Loader {
                Layout.fillWidth: true
                active: !!controls.stateModel.trayParentWindow
                visible: active
                sourceComponent: TrayDrawer {
                    theme: controls.theme
                    panelWindow: controls.stateModel.trayParentWindow
                }
            }

            Group {
                theme: controls.theme
                visible: !!controls.device && Array.isArray(controls.device.powerProfiles) && controls.device.powerProfiles.length > 0
                Text { text: "전원 모드"; Layout.fillWidth: true; color: controls.theme.ink; font.family: controls.theme.fontFamily; font.pixelSize: controls.theme.typeScale.body }
                RowLayout {
                    Layout.fillWidth: true
                    Repeater {
                        model: controls.device && controls.device.powerProfiles ? controls.device.powerProfiles : []
                        TouchButton {
                            required property string modelData
                            theme: controls.theme
                            Layout.fillWidth: true
                            objectName: "powerProfile-" + modelData
                            text: (controls.device && controls.device.powerProfile === modelData ? "✓ " : "") + ({"power-saver":"절전","balanced":"균형","performance":"성능"})[modelData]
                            plain: true
                            onClicked: controls.stateModel.runAction("power-profile", modelData)
                        }
                    }
                }
            }
            Group {
                theme: controls.theme
                visible: controls.logoutConfirmation && controls.sessionActions.includes("logout")
                Text {
                    Layout.fillWidth: true
                    Layout.margins: 12
                    text: "로그아웃하면 이 실험 세션의 창이 종료됩니다. 저장하지 않은 작업을 먼저 저장하세요."
                    wrapMode: Text.WordWrap
                    color: controls.theme.ink
                    font.pixelSize: controls.theme.typeScale.body
                }
                RowLayout {
                    Layout.fillWidth: true
                    TouchButton { theme: controls.theme; Layout.fillWidth: true; text: "취소"; plain: true; onClicked: { controls.logoutConfirmation = false; logoutDeadline.stop(); } }
                    TouchButton {
                        objectName: "confirmStandaloneLogout"
                        theme: controls.theme
                        Layout.fillWidth: true
                        text: "로그아웃 확인"
                        plain: true
                        onClicked: {
                            controls.logoutConfirmation = false;
                            logoutDeadline.stop();
                            controls.stateModel.runAction("session", "logout");
                        }
                    }
                }
            }
            Group {
                theme: controls.theme
                visible: controls.suspendConfirmation && controls.sessionActions.includes("suspend")
                Text {
                    Layout.fillWidth: true
                    Layout.margins: 12
                    text: qsTr("화면을 잠근 뒤 컴퓨터 전체를 절전합니다. 다른 세션의 작업도 일시 중지됩니다.")
                    wrapMode: Text.WordWrap
                    color: controls.theme.ink
                    font.pixelSize: controls.theme.typeScale.body
                }
                RowLayout {
                    Layout.fillWidth: true
                    TouchButton { objectName:"cancelStandaloneSuspend"; theme:controls.theme; Layout.fillWidth:true; text:qsTr("취소"); plain:true; onClicked:{controls.suspendConfirmation=false; suspendDeadline.stop();} }
                    TouchButton {
                        objectName:"confirmStandaloneSuspend"
                        theme:controls.theme
                        Layout.fillWidth:true
                        text:qsTr("잠금 및 절전")
                        plain:true
                        enabled:controls.sessionActions.includes("suspend")
                        onClicked:{
                            controls.suspendConfirmation=false;
                            suspendDeadline.stop();
                            controls.stateModel.runAction("session","suspend");
                        }
                    }
                }
            }
            // Leaving the session. Log out, restart and shut down open KDE's own confirmation;
            // managed (standalone) sessions use an explicit shell confirmation above.
            RowLayout {
                Layout.fillWidth: true
                visible: controls.sessionActions.length > 0
                spacing: 0
                Repeater {
                    model: [["lock", "잠금", "lock"], ["logout", "로그아웃", "logout"], ["suspend", "절전", "power"],
                            ["reboot", "다시 시작", "restart"], ["shutdown", "종료", "power"]]
                    Item {
                        id: leave
                        required property var modelData
                        visible: controls.sessionActions.includes(modelData[0])
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: leaveColumn.implicitHeight
                        ColumnLayout {
                            id: leaveColumn
                            anchors.horizontalCenter: parent.horizontalCenter
                            spacing: 3
                            ActionButton {
                                objectName: "session_" + leave.modelData[0]
                                Layout.alignment: Qt.AlignHCenter
                                Layout.preferredWidth: 48
                                Layout.preferredHeight: 48
                                curve: 24
                                symbol: leave.modelData[2]
                                label: leave.modelData[1]
                                onClicked: {
                                    if (leave.modelData[0] === "logout" && controls.stateModel.standaloneMode === true) {
                                        controls.suspendConfirmation=false; suspendDeadline.stop();
                                        controls.logoutConfirmation = true;
                                        logoutDeadline.restart();
                                    } else if (leave.modelData[0] === "suspend" && controls.stateModel.standaloneMode === true) {
                                        controls.logoutConfirmation=false; logoutDeadline.stop();
                                        controls.suspendConfirmation=true; suspendDeadline.restart();
                                    } else controls.stateModel.runAction("session", leave.modelData[0]);
                                }
                            }
                            Text {
                                Layout.alignment: Qt.AlignHCenter
                                text: leave.modelData[1]
                                font.family: controls.theme.fontFamily
                                font.variableAxes: controls.theme.fontAxes(Font.Normal)
                                font.pixelSize: controls.theme.typeScale.caption
                                color: controls.theme.secondary
                                Accessible.ignored: true
                            }
                        }
                    }
                }
            }

            GridLayout {
                objectName: "shellPageShortcuts"
                Layout.fillWidth: true
                columns: width >= 240 ? 2 : 1
                columnSpacing: 6
                rowSpacing: 6
                ShortcutTile {
                    objectName: "notificationCenter"
                    text: "알림"
                    symbol: "notifications"
                    note: controls.stateModel.notify ? (controls.stateModel.notify.count > 0 ? controls.stateModel.notify.count + "개" : "없음") : ""
                    enabled: !!controls.stateModel.notify
                             || (typeof controls.stateModel.openNotifications === "function" && !controls.stateModel.notificationBusy)
                    onClicked: controls.stateModel.notify ? controls.stateModel.openPage("notifications")
                                                          : controls.stateModel.openNotifications()
                }
                ShortcutTile {
                    objectName: "openMemo"
                    text: "메모"
                    note: controls.theme.memo.trim().split("\n")[0].slice(0, 18)
                    symbol: "edit"
                    onClicked: controls.stateModel.openPage("memo")
                }
                ShortcutTile {
                    objectName: "openTasks"
                    text: "할 일"
                    readonly property int open: (controls.theme.tasks || []).filter(task => !task.done).length
                    note: open > 0 ? open + "개 남음" : ""
                    symbol: "list"
                    onClicked: controls.stateModel.openPage("tasks")
                }
                ShortcutTile {
                    objectName: "captureScreen"
                    visible: controls.stateModel.captureReady === true
                    text: "화면 캡처"
                    symbol: "camera"
                    onClicked: controls.stateModel.openPage("capture")
                }
                ShortcutTile {
                    objectName: "openTools"
                    text: "빠른 도구"
                    symbol: "grid"
                    onClicked: controls.stateModel.openPage("tools")
                }
                ShortcutTile {
                    objectName: "openRemote"
                    visible: !!controls.stateModel.remoteTool
                    text: "원격 데스크톱"
                    note: controls.stateModel.remoteTool && controls.stateModel.remoteTool.connected ? "연결됨"
                        : controls.stateModel.remoteTool && controls.stateModel.remoteTool.active ? "연결 중…" : "Windows RDP"
                    symbol: "display"
                    onClicked: controls.stateModel.openPage("remote")
                }
                ShortcutTile {
                    objectName: "settingsSearch"
                    visible: typeof controls.stateModel.openAppSearch === "function"
                    text: "설정 검색"
                    note: "이름으로 설정 찾기"
                    symbol: "configure"
                    onClicked: controls.stateModel.openAppSearch("설정:")
                }
                ShortcutTile {
                    objectName: "appearanceTab"
                    text: "모양과 움직임"
                    note: controls.theme.palette.name
                    symbol: "preferences-desktop-color"
                    onClicked: controls.stateModel.openPage("appearance")
                }
                ShortcutTile {
                    objectName: "openAppLab"
                    text: "앱 꾸미기 실험실"
                    symbol: "preferences-desktop-color"
                    onClicked: controls.stateModel.openPage("app-lab")
                }
                ShortcutTile {
                    objectName: "openWeather"
                    text: "날씨와 배경"
                    note: controls.theme.weatherLocationName || ""
                    symbol: "video-display-brightness"
                    onClicked: controls.stateModel.openPage("weather")
                }
                ShortcutTile {
                    objectName: "openPairing"
                    visible: controls.stateModel.pairingVerified === true
                    text: "두 창 나란히"
                    symbol: "columns"
                    onClicked: {
                        const model = controls.stateModel;
                        model.pairingRequested = true;
                        if (model.openPage("windows") === false) model.pairingRequested = false;
                    }
                }
                ShortcutTile {
                    objectName: "openTips"
                    text: "쓰는 법"
                    symbol: "help"
                    onClicked: controls.stateModel.openPage("tips")
                }
                ShortcutTile {
                    objectName: "openDock"
                    text: "앱 바 열기"
                    symbol: "view-grid"
                    enabled: typeof controls.stateModel.showDockFromControls === "function" && !controls.stateModel.notificationBusy
                    keyboardAction: () => controls.stateModel.showDockFromControls(true)
                    Keys.onSpacePressed: event => activateFromKey(event)
                    Accessible.onPressAction: controls.stateModel.showDockFromControls(true)
                    onClicked: controls.stateModel.showDockFromControls(false)
                }
            }

            Group {
                objectName: "standaloneDisplayGroup"
                theme: controls.theme
                visible: controls.stateModel.standaloneMode === true
                Item {
                    Layout.fillWidth: true
                    implicitHeight: displayHeading.implicitHeight + 24
                    Text {
                        id: displayHeading
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.margins: 14
                        text: controls.displayLayout.length || controls.displays.length
                            ? qsTr("연결된 디스플레이 · %1개").arg(controls.displayLayout.length || controls.displays.length)
                            : qsTr("디스플레이 정보 · 현재 컴포지터에서 세부 정보를 제공하지 않습니다.")
                        wrapMode: Text.Wrap
                        color: controls.theme.ink
                        font.family: controls.theme.fontFamily
                        font.pixelSize: controls.theme.typeScale.control
                        Accessible.role: Accessible.Heading
                    }
                }
                Item {
                    id: displayMap
                    objectName: "standaloneDisplayLayout"
                    Layout.fillWidth: true
                    visible: controls.displayLayout.length > 0
                    Layout.preferredHeight: visible ? 154 : 0
                    implicitHeight: visible ? 154 : 0
                    Accessible.role: Accessible.Graphic
                    Accessible.name: qsTr("디스플레이 논리적 배치")
                    readonly property var preview: Standalone.layoutPreview(controls.displayLayout,width,height,12)
                    Repeater {
                        model: displayMap.preview
                        Rectangle {
                            required property var modelData
                            objectName: "displayLayout-" + modelData.name
                            x: modelData.x; y: modelData.y
                            width: modelData.width; height: modelData.height
                            radius: Math.min(8,width/4,height/4)
                            color: modelData.name === controls.currentDisplay ? controls.theme.card : "transparent"
                            border.color: modelData.name === controls.currentDisplay ? controls.theme.ink : controls.theme.secondary
                            border.width: modelData.name === controls.currentDisplay ? 2 : 1
                            clip: true
                            Text {
                                anchors.centerIn: parent
                                width: Math.max(0,parent.width-8)
                                text: modelData.name
                                textFormat: Text.PlainText
                                horizontalAlignment: Text.AlignHCenter
                                elide: Text.ElideRight
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: 11
                                visible: parent.width>=24 && parent.height>=16
                            }
                        }
                    }
                }
                Repeater {
                    model: controls.displayLayout.filter(row=>!controls.displays.some(detail=>detail.name===row.name))
                    Item {
                        required property var modelData
                        objectName: "standaloneDisplayFallback-" + modelData.name
                        Layout.fillWidth: true
                        implicitHeight: fallbackInfo.implicitHeight + 20
                        Text {
                            id: fallbackInfo
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.margins: 14
                            text: modelData.name + (modelData.name===controls.currentDisplay ? qsTr(" · 이 화면") : "")
                                + "\n" + qsTr("논리 크기 %1 × %2 · 위치 (%3, %4)").arg(modelData.width).arg(modelData.height).arg(modelData.x).arg(modelData.y)
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            color: controls.theme.secondary
                            font.family: controls.theme.fontFamily
                            font.pixelSize: controls.theme.typeScale.caption
                        }
                    }
                }
                Repeater {
                    model: controls.displays
                    Item {
                        required property var modelData
                        objectName: "standaloneDisplay-" + modelData.name
                        Layout.fillWidth: true
                        implicitHeight: displayInfo.implicitHeight + 20
                        ColumnLayout {
                            id: displayInfo
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.margins: 14
                            spacing: 4
                            Text {
                                Layout.fillWidth: true
                                text: modelData.name + (controls.stateModel.targetScreen && controls.stateModel.targetScreen.name === modelData.name ? qsTr(" · 이 화면") : "")
                                textFormat: Text.PlainText
                                color: controls.theme.ink
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.control
                                elide: Text.ElideRight
                            }
                            Text {
                                objectName: "standaloneDisplayMode-" + modelData.name
                                Layout.fillWidth: true
                                text: qsTr("%1 × %2 · %3 Hz").arg(modelData.width).arg(modelData.height)
                                    .arg(Math.round(modelData.refreshHz * 100) / 100)
                                    + (modelData.scaleKind === "integer-buffer" ? qsTr(" · 버퍼 배율 %1×").arg(modelData.scale)
                                        : qsTr(" · %1%").arg(Math.round(modelData.scale * 100)))
                                    + (modelData.transform && modelData.transform !== "normal" ? qsTr(" · 변환 %1").arg(modelData.transform) : "")
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                wrapMode: Text.Wrap
                            }
                            Text {
                                readonly property var geometry: controls.displayGeometry(modelData.name)
                                visible: geometry !== null
                                Layout.fillWidth: true
                                text: geometry ? qsTr("논리 크기 %1 × %2 · 위치 (%3, %4)").arg(geometry.width).arg(geometry.height).arg(geometry.x).arg(geometry.y) : ""
                                color: controls.theme.secondary
                                font.family: controls.theme.fontFamily
                                font.pixelSize: controls.theme.typeScale.caption
                                wrapMode: Text.Wrap
                            }
                        }
                    }
                }
            }
            Group {
                objectName:"standaloneIdleGroup"
                theme:controls.theme
                visible:controls.idleInhibit !== null
                Text {
                    Layout.fillWidth:true
                    Layout.margins:12
                    text:qsTr("유휴 절전 및 화면 유지")
                    color:controls.theme.ink
                    font.family:controls.theme.fontFamily
                    font.pixelSize:controls.theme.typeScale.control
                    Accessible.role:Accessible.Heading
                }
                Text {
                    Layout.fillWidth:true
                    Layout.leftMargin:12
                    Layout.rightMargin:12
                    text:controls.idleInhibit && controls.idleInhibit.message ? controls.idleInhibit.message
                        : qsTr("시스템 유휴 절전과 컴포지터 화면 유휴 억제는 서로 별개입니다. 수동 잠금 및 절전은 막지 않습니다.")
                    wrapMode:Text.Wrap
                    color:controls.theme.secondary
                    font.family:controls.theme.fontFamily
                    font.pixelSize:controls.theme.typeScale.caption
                }
                RowLayout {
                    Layout.fillWidth:true
                    visible:controls.idleInhibit !== null && !controls.idleInhibit.busy
                    Repeater {
                        model:[15,30,60]
                        TouchButton {
                            required property int modelData
                            objectName:"idleInhibit-"+modelData
                            theme:controls.theme
                            Layout.fillWidth:true
                            plain:true
                            text:qsTr("시스템 %1분").arg(modelData)
                            onClicked:if (controls.idleInhibit) controls.idleInhibit.start(modelData)
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth:true
                    visible:controls.idleInhibit !== null && !controls.idleInhibit.busy && controls.stateModel.screenIdleReady === true
                    Repeater {
                        model:[15,30,60]
                        TouchButton {
                            required property int modelData
                            objectName:"screenIdle-"+modelData
                            theme:controls.theme
                            Layout.fillWidth:true
                            plain:true
                            text:qsTr("화면 %1분").arg(modelData)
                            onClicked:if (controls.idleInhibit && controls.stateModel.screenIdleReady === true) controls.idleInhibit.startScreen(modelData)
                        }
                    }
                }
                TouchButton {
                    objectName:"idleInhibitStop"
                    theme:controls.theme
                    Layout.fillWidth:true
                    visible:controls.idleInhibit !== null && controls.idleInhibit.busy
                    enabled:controls.idleInhibit !== null && controls.idleInhibit.phase!=="stopping"
                    plain:true
                    text:qsTr("해제")
                    onClicked:if (controls.idleInhibit) controls.idleInhibit.stop()
                }
            }
            Group {
                objectName:"standaloneDiagnosticsGroup"
                theme:controls.theme
                visible:controls.stateModel.standaloneMode === true
                ActionButton {
                    objectName:"standaloneDiagnosticsToggle"
                    Layout.fillWidth:true
                    text:controls.diagnosticsExpanded ? qsTr("세션 진단 닫기") : qsTr("세션 진단")
                    symbol:"help"
                    plain:true
                    onClicked:{
                        controls.diagnosticsExpanded=!controls.diagnosticsExpanded;
                        if (controls.diagnosticsExpanded) controls.refreshDiagnostics();
                        else { controls.diagnosticRows=[]; controls.diagnosticMessage=""; }
                    }
                }
                ColumnLayout {
                    Layout.fillWidth:true
                    Layout.margins:12
                    visible:controls.diagnosticsExpanded
                    Text {
                        objectName:"standaloneDiagnosticMessage"
                        Layout.fillWidth:true
                        text:controls.diagnosticMessage
                        wrapMode:Text.Wrap
                        font.family:controls.theme.fontFamily
                        font.pixelSize:controls.theme.typeScale.caption
                        color:controls.theme.secondary
                        Accessible.role:Accessible.StaticText
                    }
                    Repeater {
                        model:controls.diagnosticRows
                        RowLayout {
                            required property var modelData
                            Layout.fillWidth:true
                            Text {
                                Layout.fillWidth:true
                                text:modelData.label
                                textFormat:Text.PlainText
                                elide:Text.ElideRight
                                color:controls.theme.ink
                                font.family:controls.theme.fontFamily
                                font.pixelSize:controls.theme.typeScale.caption
                            }
                            Text {
                                text:modelData.value
                                textFormat:Text.PlainText
                                color:controls.theme.secondary
                                font.family:controls.theme.fontFamily
                                font.pixelSize:controls.theme.typeScale.caption
                            }
                        }
                    }
                    ActionButton {
                        objectName:"standaloneDiagnosticsRefresh"
                        Layout.fillWidth:true
                        text:qsTr("다시 확인")
                        plain:true
                        enabled:!diagnosticsRequest.running
                        onClicked:controls.refreshDiagnostics()
                    }
                }
            }
            Group {
                theme: controls.theme
                visible: controls.systemPages.some(page => controls.modules.includes(page[0]))
                // Keep the actual system settings route, with names people can read.
                Item {
                    id: shortcuts
                    Layout.fillWidth: true
                    implicitHeight: shortcutColumn.implicitHeight + 28
                    ColumnLayout {
                        id: shortcutColumn
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: "기기 설정"
                            color: controls.theme.ink
                            font.family: controls.theme.fontFamily
                            font.variableAxes: controls.theme.fontAxes(Font.Bold)
                            font.weight: Font.Bold
                            font.pixelSize: controls.theme.typeScale.control
                            Accessible.role: Accessible.Heading
                        }
                        GridLayout {
                            objectName: "systemSettingsShortcuts"
                            Layout.fillWidth: true
                            columns: width >= 260 ? 2 : 1
                            columnSpacing: 8
                            rowSpacing: 8
                            Repeater {
                                model: controls.systemPages
                                ActionButton {
                                    required property var modelData
                                    objectName: modelData[0]
                                    visible: controls.modules.includes(modelData[0])
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    filled: false
                                    text: modelData[1]
                                    symbol: modelData[2]
                                    label: modelData[1] + " 설정 열기"
                                    Accessible.description: "시스템 설정에서 자세한 내용을 조절합니다."
                                    onClicked: controls.openModule(modelData[0])
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
