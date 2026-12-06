pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import "design.js" as Design

ColumnLayout {
    id: panel
    property bool capability: false
    property string helperPath: Quickshell.shellPath("pairing/backend/pairctl.py")
    // The output this panel is shown on (Windows.qml passes its screen's name).
    // Touch input does not move KWin's pointer screen.
    property string outputName: ""
    property string flavour: "Strawberry"
    property var theme: stockThemes[flavour] || stockThemes.Strawberry
    property bool reducedMotion: theme.reducedMotion === true
    readonly property string textFamily: theme.fontFamily || Application.font.family
    // Stock flavours carry no type scale; the design defaults fill any gap.
    readonly property var typeScale: Object.assign({}, Design.typeScale, theme.typeScale || {})
    readonly property var controlTheme: ({
        card: theme.card, paper: theme.paper || theme.card, ink: theme.ink, berry: theme.berry,
        tint: theme.tint, hover: theme.hover || theme.tint,
        pressed: theme.pressed || Qt.darker(theme.tint, 1.06),
        pressedStrong: theme.pressedStrong || theme.berry, stroke: theme.stroke || theme.berry,
        pressRippleColor: theme.pressRippleColor, highContrast: theme.highContrast === true,
        radius: Design.radius, typeScale: panel.typeScale, secondary: theme.secondary,
        fontFamily: textFamily, isDark: theme.isDark === true,
        fontAxes: weight => typeof theme.fontAxes === "function" ? theme.fontAxes(weight) : ({}),
        motionEnabled: theme.motionEnabled !== false && theme.animationsEnabled !== false,
        reducedMotion: panel.reducedMotion, fades: theme.fades !== false,
        motionBase: theme.motionBase, motionDessert: theme.motionDessert,
        motionOverrides: theme.motionOverrides, speed: theme.speed,
        motionStrength: theme.motionStrength ?? 1,
        motionDistance: theme.motionDistance ?? theme.travel ?? Design.travel,
        travel: theme.travel ?? Design.travel,
        duration: ms => panel.motionTime(ms)
    })
    readonly property bool busy: session.pending !== "" || helper.running || session.refreshAfterAction
    // Key only semantic changes, not every title or helper output chunk.
    readonly property string presentationPhase: busy ? "busy"
        : session.canClear ? "clear" : session.canRestore ? "restore"
        : session.listed ? "choose" : "initial"
    onPresentationPhaseChanged: if (statusPose && statusPose.initialized) statusPose.replayContinuous()
    MotionStyle { id: statusMotion; theme: panel.controlTheme; channel: "controls" }
    MotionTransition {
        id: statusPose
        objectName: "pairStatusTransition"
        visible: false
        style: statusMotion
        animateOnCompleted: false
        entryX: 0
        entryY: statusMotion.spatial ? Math.min(8, statusMotion.travel) : 0
        entryScale: statusMotion.spatial ? 0.96 : 1
    }
    // The arrangement buttons replace one another; the keyboard follows to the
    // one now shown once the operation and its refresh are over.
    property bool followAction: false
    onBusyChanged: if (!busy && followAction) Qt.callLater(restoreActionFocus)
    function restoreActionFocus() {
        if (busy || !followAction) return;
        followAction = false;
        const next = [pairApply, pairRestore, pairClear].find(button => button.visible && button.enabled) || pairRefresh;
        next.forceActiveFocus(Qt.TabFocusReason);
    }
    function runAction(button, verb) {
        followAction = button.visualFocus;
        session.request(verb);
        if (!busy) followAction = false;
    }
    readonly property var stockThemes: ({
        Strawberry: { card: "#fff0f0", ink: "#493239", secondary: "#7b5d66", tint: "#f5d1d8", berry: "#934358" },
        Cream:      { card: "#fff7e8", ink: "#49372e", secondary: "#776456", tint: "#f5daad", berry: "#86522c" },
        Lavender:   { card: "#f5f0ff", ink: "#3f364c", secondary: "#70637d", tint: "#e1d7f3", berry: "#66518b" },
        Mint:       { card: "#eef8f1", ink: "#30473c", secondary: "#576f61", tint: "#cde8d8", berry: "#376d5a" }
    })
    visible: capability
    enabled: capability
    spacing: 8

    // The host can call this from its open-button handler when this page is already mounted.
    function refresh() { session.request("list", session.ratio === "1:1" ? undefined : session.ratio); }
    function motionTime(ms) {
        if (theme.animationsEnabled === false || theme.motionEnabled === false) return 0;
        return typeof theme.duration === "function" ? theme.duration(ms) : ms;
    }

    QtObject {
        id: session
        property var windows: []
        property var selected: []
        property bool listed: false
        property string listedOutput: ""
        property bool canRestore: false
        property bool canClear: false
        property bool layoutObserved: true
        property int activeWindowCount: 0
        readonly property bool canAdjust: canRestore && layoutObserved && activeWindowCount === 2
        property bool portrait: false
        property string ratio: "1:1"
        readonly property var ratios: ["1:1", "2:1", "1:2"]
        property string pending: ""
        property string message: ""
        property bool refreshAfterAction: false
        property string completionMessage: ""
        readonly property var uuid: /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/

        function windowById(id) { return windows.find(w => w.id === id); }

        function reason(window) {
            if (window.eligible !== true)
                return window.reason || "배치할 수 없는 창입니다.";
            const first = windowById(selected[0]);
            if (first && first.output !== window.output)
                return "먼저 고른 창과 화면이 다릅니다.";
            if (first && first.desktop !== window.desktop)
                return "먼저 고른 창과 작업 공간이 다릅니다.";
            const current = selected.indexOf(window.id);
            const slot = current >= 0 ? current : Math.min(selected.length, 1);
            if (window.fits && window.fits.length === 2 && !window.fits[slot]) {
                const side = portrait ? (slot ? "아래쪽" : "위쪽") : (slot ? "오른쪽" : "왼쪽");
                return "이 창의 크기 제한 때문에 " + side + " 칸에 놓을 수 없습니다.";
            }
            return "";
        }

        function keepChoices(ids) {
            selected = [];
            for (const id of ids) {
                const window = windowById(id);
                if (window && !reason(window)) selected = selected.concat([id]);
            }
        }

        function toggle(id) {
            if (panel.busy || !listed || canRestore) return;
            const window = windowById(id);
            if (!window || reason(window)) return;
            if (selected.includes(id)) keepChoices(selected.filter(value => value !== id));
            else if (selected.length < 2) selected = selected.concat([id]);
            message = "";
        }

        function request(verb, requestedRatio) {
            if (!panel.capability || !panel.visible || panel.busy) return;
            if (!panel.helperPath.startsWith("/")) {
                message = "창을 나란히 놓는 기능을 시작하지 못했습니다. 다시 시도하세요.";
                return;
            }
            const args = ["python3", panel.helperPath];
            const output = panel.outputName || (verb === "list" ? "" : listedOutput);
            if (/^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$/.test(output)) args.push("--output", output);
            args.push(verb);
            if (verb === "pair") {
                if (!listed || canRestore || selected.length !== 2 || selected[0] === selected[1]) return;
                for (const id of selected) {
                    const window = windowById(id);
                    if (!window || !uuid.test(id) || reason(window)) return;
                    args.push(id);
                }
                if (ratio !== "1:1") args.push(ratio);
            } else if (verb === "restore" || verb === "swap" || verb === "ratio") {
                if (!canRestore) return;
                if (verb === "ratio") {
                    if (!ratios.includes(requestedRatio) || requestedRatio === ratio) return;
                    args.push(requestedRatio);
                }
            } else if (verb === "list") {
                if (requestedRatio !== undefined) {
                    if (!ratios.includes(requestedRatio)) return;
                    args.push(requestedRatio);
                }
            } else {
                return;
            }
            pending = verb;
            message = "";
            helper.exitedOk = null;
            helper.command = args;
            helper.running = true;
            helperDeadline.restart();
        }

        function complete(text) {
            try { JSON.parse(text); return true; } catch (_) { return false; }
        }
        function finish(text, success) {
            const verb = pending;
            if (!verb) return;
            pending = "";
            helperDeadline.stop();
            outputDrain.stop();
            helper.exitedOk = null;
            let reply;
            try { reply = JSON.parse(text); } catch (_) { reply = null; }
            if (reply && Array.isArray(reply.liveIds))
                activeWindowCount = reply.liveIds.filter(id => typeof id === "string" && uuid.test(id)).length;
            if (!success || !reply || reply.ok !== true
                    || (verb === "list" && (reply.capability !== true || !Array.isArray(reply.windows)))) {
                if (reply && typeof reply.canRestore === "boolean") canRestore = reply.canRestore;
                if (!canRestore) {
                    activeWindowCount = 0;
                    canClear = false;
                    windows = [];
                    selected = [];
                    listed = false;
                }
                if (reply && ratios.includes(reply.ratio)) ratio = reply.ratio;
                message = (reply && typeof reply.message === "string" && reply.message)
                        || "창 배치 도구의 응답을 확인할 수 없습니다.";
                completionMessage = "";
                return;
            }
            if (ratios.includes(reply.ratio)) ratio = reply.ratio;
            if (reply.orientation === "landscape" || reply.orientation === "portrait")
                portrait = reply.orientation === "portrait";
            if (verb === "list") {
                const replyOutput = typeof reply.output === "string" ? reply.output : "";
                const previous = canRestore || listedOutput !== replyOutput ? [] : selected;
                listedOutput = replyOutput;
                windows = reply.windows.filter(w => w && typeof w.id === "string" && uuid.test(w.id)
                                                && (!listedOutput || w.output === listedOutput));
                listed = true;
                canRestore = reply.canRestore === true;
                canClear = canRestore && reply.canClear === true;
                layoutObserved = reply.canAdjust !== false;
                message = (typeof reply.message === "string" && reply.message) || completionMessage;
                completionMessage = "";
                if (canRestore) {
                    selected = !canClear && Array.isArray(reply.activeIds) && reply.activeIds.length === 2
                            && reply.activeIds.every(id => typeof id === "string" && uuid.test(id)) ? reply.activeIds.slice() : [];
                } else {
                    activeWindowCount = 0;
                    keepChoices(previous);
                    if (!message && selected.length !== previous.length)
                        message = "현재 칸에 놓을 수 없는 창의 선택을 해제했습니다.";
                }
            } else if (verb === "restore") {
                selected = [];
                windows = [];
                listed = false;
                ratio = "1:1";
                canRestore = false;
                canClear = false;
                activeWindowCount = 0;
                message = reply.message || "두 창을 원래 위치와 크기로 복원했습니다.";
            } else {
                canRestore = true;
                canClear = false;
                layoutObserved = true;
                activeWindowCount = 2;
                if (verb === "swap") {
                    selected = selected.slice().reverse();
                    message = "두 창의 자리를 바꿨습니다.";
                } else if (verb === "ratio") {
                    message = "두 칸의 비율을 " + ratio + "로 바꿨습니다.";
                } else {
                    message = portrait ? "두 창을 위아래로 배치했습니다." : "두 창을 좌우로 배치했습니다.";
                }
            }
            if (verb !== "list") {
                // Every completed arrangement can change per-slot size eligibility.
                // Re-read it before enabling another selection or ratio operation.
                completionMessage = message;
                refreshAfterAction = true;
                refreshTimer.restart();
            }
        }
    }

    Process {
        id: helper
        stdout: StdioCollector { id: output; waitForEnd: false }
        // The last output chunk can arrive after the exit: a reply that does
        // not parse yet is given a moment (outputDrain) before it counts as bad.
        property var exitedOk: null
        onExited: (exitCode, exitStatus) => {
            exitedOk = exitCode === 0 && exitStatus === 0;
            if (session.complete(output.text)) session.finish(output.text, exitedOk);
            else outputDrain.restart();
        }
        // A process that fails to start can stop without emitting exited.
        onRunningChanged: if (!running) {
            if (session.pending) Qt.callLater(function() {
                // Only when no exit arrived; an exited helper may still be draining output.
                if (!helper.running && session.pending && helper.exitedOk === null) session.finish("", false);
            });
            if (session.refreshAfterAction) refreshTimer.restart();
        }
    }

    Connections {
        target: output
        function onTextChanged() {
            if (helper.exitedOk !== null && session.pending && session.complete(output.text))
                session.finish(output.text, helper.exitedOk);
        }
    }
    Timer {
        id: outputDrain
        interval: 1000
        onTriggered: if (helper.exitedOk !== null && session.pending) session.finish(output.text, helper.exitedOk)
    }
    // A helper stuck on KWin (D-Bus call that never returns) must not keep the
    // panel busy forever: stop it and say so after 15 seconds.
    Timer {
        id: helperDeadline
        objectName: "pairingDeadline"
        interval: 15000
        onTriggered: {
            if (!session.pending) return;
            if (helper.running && typeof helper.signal === "function") helper.signal(15);
            session.finish("", false);
            session.message = "창 배치 도구가 응답하지 않아 중단했습니다. 잠시 후 다시 시도해 주세요.";
        }
    }
    Timer {
        id: refreshTimer
        interval: 0
        onTriggered: {
            if (helper.running || !session.refreshAfterAction) return;
            session.refreshAfterAction = false;
            session.request("list", session.ratio);
        }
    }

    component PadButton: TouchButton {
        id: control
        property bool marked: false
        property bool primary: false
        readonly property real corner: Math.min(Design.radius, width / 2, height / 2)
        readonly property PressSurface face: background as PressSurface
        readonly property real pressDepth: face ? face.contentOffset : 0
        theme: panel.controlTheme
        curve: Design.radius
        accent: marked || primary
    }

    // What the arrangement will look like, before anything moves.
    component Pane: Rectangle {
        id: pane
        required property int slot
        readonly property var chosen: session.windowById(session.selected[slot])
        radius: 9
        color: panel.controlTheme.paper
        Column {
            anchors.centerIn: parent
            width: Math.max(0, parent.width - 12)
            spacing: 4
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: session.portrait ? (pane.slot ? "아래쪽" : "위쪽") : (pane.slot ? "오른쪽" : "왼쪽")
                color: panel.theme.secondary
                font.family: panel.textFamily
                font.pixelSize: panel.typeScale.caption
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: pane.chosen ? (pane.chosen.title || "제목 없는 창") : "고르지 않음"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 2
                wrapMode: Text.Wrap
                color: pane.chosen ? panel.theme.ink : panel.theme.secondary
                font.family: panel.textFamily
                font.pixelSize: panel.typeScale.caption + 1
                font.weight: pane.chosen ? Font.Bold : Font.Normal
            }
        }
    }

    GridLayout {
        Layout.fillWidth: true
        Layout.fillHeight: true
        columns: panel.width >= 600 ? 2 : 1
        columnSpacing: 20
        rowSpacing: 12

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.preferredWidth: 3
            spacing: 8
            Text {
                objectName: "pairStatusMessage"
                Layout.fillWidth: true
                color: panel.theme.secondary
                font.family: panel.textFamily
                font.pixelSize: panel.typeScale.control
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                // Status paint may settle; input and window layout never move with it.
                transformOrigin: Item.Top
                scale: statusMotion.spatial ? statusPose.poseScale : 1
                transform: Translate { y: statusMotion.spatial ? statusPose.poseY : 0 }
                Accessible.role: Accessible.StaticText
                text: {
                    if (panel.busy) return session.pending === "list" ? "열린 창을 확인하고 있습니다…"
                                        : session.pending === "restore" && session.canClear ? "배치 기록을 지우고 있습니다…"
                                        : session.pending === "restore" ? "원래 배치로 복원하고 있습니다…" : "창 배치를 적용하고 있습니다…";
                    if (session.message) return session.message;
                    if (session.canRestore) return session.canAdjust ? "두 창을 나란히 놓았습니다."
                                                                     : "이전 창 배치 기록이 있습니다.";
                    if (!session.listed) return "같은 화면과 작업 공간에서 배치할 창 두 개를 고르세요.";
                    if (!session.windows.length) return "현재 선택할 창이 없습니다. 앱 창을 연 뒤 새로고침하세요.";
                    if (session.selected.length === 2) return "두 창을 골랐습니다. 나란히 배치를 누르세요.";
                    if (session.portrait) return session.selected.length ? "아래쪽에 놓을 창을 고르세요." : "위쪽에 놓을 창부터 고르세요.";
                    return session.selected.length ? "오른쪽에 놓을 창을 고르세요." : "왼쪽에 놓을 창부터 고르세요.";
                }
            }
            ListView {
                id: choices
                objectName: "pairChoices"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredHeight: 190
                clip: true
                spacing: 8
                bottomMargin: 4
                boundsBehavior: Flickable.StopAtBounds
                flickDeceleration: panel.reducedMotion ? 10000 : 2500
                model: session.windows
                ScrollIndicator.vertical: ScrollIndicator {}
                delegate: PadButton {
                    id: row
                    required property int index
                    required property var modelData
                    readonly property int slot: session.selected.indexOf(modelData.id)
                    readonly property string unavailable: session.reason(session.windowById(modelData.id) || modelData)
                    readonly property string detail: unavailable ||
                        (!session.canRestore && modelData.maximized === true ? "배치하면 최대화가 해제됩니다." : "")
                    readonly property string position: slot === 0 ? (session.portrait ? "위쪽" : "왼쪽")
                                                     : slot === 1 ? (session.portrait ? "아래쪽" : "오른쪽") : ""
                    width: choices.width
                    height: Math.max(56, implicitContentHeight + topPadding + bottomPadding)
                    leftPadding: 16
                    rightPadding: 12
                    topPadding: 8
                    bottomPadding: 8
                    opacity: 1
                    marked: slot >= 0
                    enabled: !panel.busy && !session.canRestore && !unavailable && (marked || session.selected.length < 2)
                    text: modelData.title || "제목 없는 창"
                    Accessible.role: Accessible.CheckBox
                    Accessible.checkable: true
                    Accessible.checked: marked
                    Accessible.description: [detail, position].filter(Boolean).join(" · ")
                    Accessible.onToggleAction: if (enabled) session.toggle(modelData.id)
                    onClicked: session.toggle(modelData.id)
                    onActiveFocusChanged: if (activeFocus) choices.positionViewAtIndex(index, ListView.Contain)
                    contentItem: Item {
                        implicitHeight: rowContent.implicitHeight
                        transform: Translate { y: row.pressDepth }
                        RowLayout {
                            id: rowContent
                            anchors.fill: parent
                            spacing: 10
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    Layout.fillWidth: true
                                    text: row.text
                                    textFormat: Text.PlainText
                                    color: row.unavailable ? panel.theme.secondary : panel.theme.ink
                                    font.family: panel.textFamily
                                    font.pixelSize: panel.typeScale.body
                                    maximumLineCount: 2
                                    elide: Text.ElideRight
                                    wrapMode: Text.WrapAnywhere
                                }
                                Text {
                                    Layout.fillWidth: true
                                    visible: row.detail !== ""
                                    text: row.detail
                                    textFormat: Text.PlainText
                                    color: panel.theme.secondary
                                    font.family: panel.textFamily
                                    font.pixelSize: panel.typeScale.caption
                                    wrapMode: Text.Wrap
                                }
                            }
                            // The chosen side is a filled badge. An open slot is not marked at all.
                            Rectangle {
                                id: sideBadge
                                visible: row.marked
                                Layout.preferredHeight: 26
                                Layout.preferredWidth: badge.implicitWidth + 20
                                radius: 13
                                color: panel.theme.berry
                                onVisibleChanged: {
                                    if (!badgeIn) return;
                                    badgeIn.stop();
                                    scale = 1;
                                    if (visible && statusMotion.spatial) badgeIn.start();
                                }
                                Connections {
                                    target: statusMotion
                                    function onSignatureChanged() {
                                        badgeIn.stop();
                                        sideBadge.scale = 1;
                                    }
                                }
                                NumberAnimation {
                                    id: badgeIn
                                    target: sideBadge; property: "scale"
                                    from: 0.8; to: 1
                                    duration: statusMotion.duration("enter")
                                    easing.bezierCurve: statusMotion.bezierCurve("enter")
                                }
                                Text {
                                    id: badge
                                    anchors.centerIn: parent
                                    text: row.position
                                    color: panel.controlTheme.paper
                                    font.family: panel.textFamily
                                    font.pixelSize: panel.typeScale.caption
                                    font.weight: Font.Bold
                                }
                            }
                        }
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: panel.width >= 600
            Layout.preferredWidth: 2
            Layout.alignment: Qt.AlignTop
            implicitHeight: side.implicitHeight + 32
            radius: 20
            color: panel.theme.card
            ColumnLayout {
                id: side
                anchors.fill: parent
                anchors.margins: 16
                spacing: 12
                Rectangle {
                    visible: !session.canClear
                    Layout.fillWidth: true
                    Layout.preferredHeight: panel.width >= 600 ? 150 : 96
                    radius: 14
                    color: panel.theme.tint
                    GridLayout {
                        anchors.fill: parent
                        anchors.margins: 8
                        columns: session.portrait ? 1 : 2
                        columnSpacing: 6
                        rowSpacing: 6
                        readonly property var parts: session.ratio.split(":").map(Number)
                        Pane {
                            slot: 0
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: session.portrait ? 1 : parent.parts[0]
                            Layout.preferredHeight: session.portrait ? parent.parts[0] : 1
                        }
                        Pane {
                            slot: 1
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.preferredWidth: session.portrait ? 1 : parent.parts[1]
                            Layout.preferredHeight: session.portrait ? parent.parts[1] : 1
                        }
                    }
                }
                Text {
                    visible: !session.canClear
                    text: session.portrait ? "위 : 아래" : "왼쪽 : 오른쪽"
                    color: panel.theme.secondary
                    font.family: panel.textFamily
                    font.pixelSize: panel.typeScale.caption
                }
                Segmented {
                    objectName: "pairRatio"
                    visible: !session.canClear
                    theme: panel.controlTheme
                    Layout.fillWidth: true
                    color: panel.controlTheme.paper
                    enabled: !panel.busy && (session.canRestore ? session.canAdjust : session.listed)
                    opacity: enabled ? 1 : 0.48
                    label: session.portrait ? "위쪽과 아래쪽 비율" : "왼쪽과 오른쪽 비율"
                    options: [["1:1", "1:1"], ["2:1", "2:1"], ["1:2", "1:2"]]
                    current: session.ratio
                    onChosen: value => session.request(session.canRestore ? "ratio" : "list", value)
                }
                Item { Layout.fillHeight: true; visible: panel.width >= 600 }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    PadButton {
                        id: pairRefresh
                        objectName: "pairRefresh"
                        Layout.fillWidth: true
                        filled: false
                        text: session.listed ? "새로고침" : "창 목록 열기"
                        enabled: !panel.busy
                        onClicked: panel.refresh()
                    }
                    PadButton {
                        objectName: "pairSwap"
                        Layout.fillWidth: true
                        filled: false
                        visible: session.canRestore && !session.canClear
                        enabled: !panel.busy && session.canAdjust
                        text: "자리 바꾸기"
                        symbol: "swap"
                        onClicked: session.request("swap")
                    }
                }
                // A stable primary-action slot prevents the controls below
                // from jumping when apply, restore and clear replace each other.
                Item {
                    objectName: "pairActionSlot"
                    Layout.fillWidth: true
                    Layout.preferredHeight: 56
                    Layout.minimumHeight: 56
                    PadButton {
                        id: pairApply
                        objectName: "pairApply"
                        visible: !session.canRestore
                        anchors.fill: parent
                        implicitHeight: 56
                        curve: 28
                        strong: true
                        enabled: visible && !panel.busy && session.selected.length === 2
                        text: "나란히 배치"
                        symbol: "columns"
                        onClicked: panel.runAction(pairApply, "pair")
                    }
                    PadButton {
                        id: pairRestore
                        objectName: "pairRestore"
                        visible: session.canRestore && !session.canClear
                        anchors.fill: parent
                        implicitHeight: 56
                        curve: 28
                        filled: false
                        enabled: visible && !panel.busy
                        text: "원래 배치로 복원"
                        symbol: "restore"
                        onClicked: panel.runAction(pairRestore, "restore")
                    }
                    // Only forgets the record; no window moves, so it stays quiet.
                    PadButton {
                        id: pairClear
                        objectName: "pairClear"
                        visible: session.canClear
                        anchors.centerIn: parent
                        height: 56
                        plain: true
                        enabled: visible && !panel.busy
                        text: "배치 기록 지우기"
                        onClicked: panel.runAction(pairClear, "restore")
                    }
                }
            }
        }
    }
}
