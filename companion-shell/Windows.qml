pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "app-icons" as Artwork

Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    property bool snappingMotion: false
    property bool motionReady: false
    signal settleCards()
    MotionStyle {
        id: motion
        theme: page.theme
        channel: "sheet"
        onSignatureChanged: if (page.motionReady) page.finishMotion()
    }
    property bool choosingPair: false
    readonly property bool operationBusy: !!(choosingPair && pairPanel.item && pairPanel.item.busy)
    readonly property real slideDistance: motion.spatial ? Math.min(width / 5, motion.travel * 4) : 0
    property real slide: choosingPair ? 1 : 0
    property real pairFade: choosingPair ? 1 : 0
    readonly property real boundedPairFade: Math.max(0, Math.min(1, pairFade))
    function finishMotion() {
        snappingMotion = true;
        slide = Qt.binding(() => page.choosingPair ? 1 : 0);
        pairFade = Qt.binding(() => page.choosingPair ? 1 : 0);
        snappingMotion = false;
        settleCards();
    }
    function releasePairPanel() {
        if (!choosingPair && slide === 0 && pairFade === 0 && pairPanel)
            pairPanel.source = "";
    }
    onSlideChanged: releasePairPanel()
    onPairFadeChanged: releasePairPanel()
    onVisibleChanged: if (motionReady && !visible) finishMotion()
    onWidthChanged: if (motionReady) finishMotion()
    onChoosingPairChanged: {
        settleCards();
        Qt.callLater(releasePairPanel);
    }
    clip: true
    // Tall enough for the open windows, and a fixed working height while pairing.
    implicitHeight: choosingPair || slide !== 0 || pairFade !== 0 ? 500
                  : Math.max(168, Math.min(420, list.contentHeight)) + actions.implicitHeight + 10
    Behavior on slide {
        id: pairSlideBehavior
        enabled: page.slideDistance > 0 && !page.snappingMotion
        NumberAnimation {
            id: pairSlideMotion
            duration: motion.duration(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.type: motion.easing(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.bezierCurve: motion.bezierCurve(pairSlideBehavior.targetValue > 0 ? "enter" : "exit")
            easing.overshoot: motion.overshoot
        }
    }
    Behavior on pairFade {
        enabled: motion.fade && !page.snappingMotion
        NumberAnimation {
            duration: motion.duration("fade")
            easing.type: motion.easing("fade")
            easing.bezierCurve: motion.bezierCurve("fade")
        }
    }

    // Update rows in place. Replacing the whole model would reset scrolling and focus
    // whenever one caption changes.
    ListModel { id: windowModel }
    function syncWindows() {
        const rows = stateModel.windows || [];
        for (let i = windowModel.count - 1; i >= 0; --i) {
            const id = windowModel.get(i).windowId;
            if (!rows.some(row => row.id === id)) windowModel.remove(i);
        }
        for (let i = 0; i < rows.length; ++i) {
            const row = {windowId: String(rows[i].id), caption: String(rows[i].title || ""),
                         iconName: String(rows[i].icon || ""), appId: String(rows[i].appId || "")};
            let at = -1;
            for (let j = i; j < windowModel.count && at < 0; ++j)
                if (windowModel.get(j).windowId === row.windowId) at = j;
            if (at < 0) {
                windowModel.insert(i, row);
            } else {
                if (at !== i) windowModel.move(at, i, 1);
                windowModel.set(i, row);
            }
        }
    }
    Connections {
        target: page.stateModel
        function onWindowsChanged() { page.syncWindows(); }
    }
    Component.onCompleted: {
        motionReady = true;
        syncWindows();
        if (stateModel.pairingRequested === true) {
            stateModel.pairingRequested = false;
            openPairing();
        }
    }

    function openPairing() {
        if (stateModel.pairingVerified !== true || choosingPair) return;
        choosingPair = true;
        if (pairPanel.item) {
            pairPanel.item.refresh();
            back.forceActiveFocus(Qt.TabFocusReason);
            return;
        }
        pairPanel.setSource(Qt.resolvedUrl("PairingPanel.qml"), {
            theme: theme,
            capability: true,
            // The panel lists the windows of the screen it is shown on.
            outputName: page.stateModel.targetScreen ? String(page.stateModel.targetScreen.name) : ""
        });
    }

    ColumnLayout {
        objectName: "windowListScene"
        anchors.fill: parent
        spacing: 10
        // With fades disabled, show only the incoming scene. Two opaque
        // layouts must not overlap while their spatial movement completes.
        visible: !page.choosingPair || (motion.fade && page.pairFade < 1)
        enabled: !page.choosingPair
        opacity: motion.fade ? 1 - page.boundedPairFade * (1 - motion.exitOpacity) : 1
        transform: Translate { x: -page.slideDistance * page.slide }
        // Windows are cards in a grid: an icon to recognise the app and room for a long title.
        GridView {
            id: list
            objectName: "windowGrid"
            readonly property int columns: width >= 520 ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: -4
            Layout.rightMargin: -4
            clip: true
            cellWidth: Math.floor(width / columns)
            cellHeight: 84
            boundsBehavior: Flickable.StopAtBounds
            model: windowModel
            ScrollBar.vertical: ScrollBar {}
            delegate: Item {
                id: card
                required property int index
                required property string windowId
                required property string caption
                required property string iconName
                required property string appId
                objectName: "windowCard-" + windowId
                width: list.cellWidth
                height: list.cellHeight
                property bool motionReady: false
                property bool layoutReady: false
                property bool entrancePending: false
                property real layoutX: 0
                property real layoutY: 0
                property real offsetX: 0
                property real offsetY: 0
                property real entranceProgress: 1
                property real entranceOpacity: 1
                readonly property bool animating: arrivalMove.running || arrivalFade.running || reflow.running
                readonly property bool interacting: contact.active || row.down || closeButton.down || row.activeFocus || closeButton.activeFocus
                readonly property real visualX: offsetX + motion.entryX * (1 - entranceProgress)
                readonly property real visualY: offsetY + motion.entryY * (1 - entranceProgress)
                readonly property real visualScale: motion.spatial ? 1 + (motion.entryScale - 1) * (1 - entranceProgress) : 1
                function finishMotion() {
                    entrancePending = false;
                    arrivalMove.stop();
                    arrivalFade.stop();
                    reflow.stop();
                    entranceProgress = 1;
                    entranceOpacity = 1;
                    offsetX = 0;
                    offsetY = 0;
                }
                function startEntrance() {
                    finishMotion();
                    if (!visible || interacting || page.choosingPair) return;
                    if (motion.spatial && (motion.entryX !== 0 || motion.entryY !== 0 || motion.entryScale !== 1)) {
                        entranceProgress = 0;
                        arrivalMove.restart();
                    }
                    if (motion.fade) {
                        entranceOpacity = motion.entryOpacity;
                        arrivalFade.restart();
                    }
                }
                function followLayout() {
                    if (motionReady && layoutReady) {
                        reflow.stop();
                        if (motion.spatial && visible && !interacting && !page.choosingPair && !list.moving) {
                            const limit = Math.min(32, motion.travel * 2);
                            offsetX = Math.max(-limit, Math.min(limit, offsetX + layoutX - x));
                            offsetY = Math.max(-limit, Math.min(limit, offsetY + layoutY - y));
                            if (offsetX !== 0 || offsetY !== 0) reflow.restart();
                        } else { offsetX = 0; offsetY = 0; }
                    }
                    layoutX = x;
                    layoutY = y;
                }
                onXChanged: followLayout()
                onYChanged: followLayout()
                onWidthChanged: if (motionReady) {
                    finishMotion();
                    layoutReady = false;
                    Qt.callLater(() => { layoutX = x; layoutY = y; layoutReady = true; });
                }
                onVisibleChanged: if (motionReady && !visible) finishMotion()
                onInteractingChanged: if (motionReady && interacting) finishMotion()
                Component.onCompleted: {
                    motionReady = true;
                    entrancePending = true;
                    Qt.callLater(() => {
                        layoutX = x;
                        layoutY = y;
                        layoutReady = true;
                        if (entrancePending) startEntrance();
                    });
                }
                Connections { target: page; function onSettleCards() { if (card.motionReady) card.finishMotion(); } }
                PointHandler { id: contact; target: null; acceptedButtons: Qt.LeftButton }
                NumberAnimation {
                    id: arrivalMove
                    target: card
                    property: "entranceProgress"
                    to: 1
                    duration: motion.duration("enter")
                    easing.type: motion.easing("enter")
                    easing.bezierCurve: motion.bezierCurve("enter")
                }
                NumberAnimation {
                    id: arrivalFade
                    target: card
                    property: "entranceOpacity"
                    to: 1
                    duration: motion.duration("fade")
                    easing.type: motion.easing("fade")
                    easing.bezierCurve: motion.bezierCurve("fade")
                }
                ParallelAnimation {
                    id: reflow
                    NumberAnimation { target: card; property: "offsetX"; to: 0; duration: motion.duration("settle"); easing.type: motion.easing("settle"); easing.bezierCurve: motion.bezierCurve("settle") }
                    NumberAnimation { target: card; property: "offsetY"; to: 0; duration: motion.duration("settle"); easing.type: motion.easing("settle"); easing.bezierCurve: motion.bezierCurve("settle") }
                }
                Button {
                    id: row
                    objectName: "windowActivate-" + card.windowId
                    anchors.fill: parent
                    anchors.margins: 4
                    leftPadding: 16
                    rightPadding: 16
                    property string windowTitle: card.caption || qsTr("제목 없는 창")
                    focusPolicy: Qt.StrongFocus
                    Accessible.name: windowTitle
                    Accessible.description: qsTr("이 창으로 전환")
                    onClicked: page.stateModel.runAction("activate", card.windowId)
                    onActiveFocusChanged: if (activeFocus) list.positionViewAtIndex(card.index, GridView.Contain)
                    background: Item {
                        opacity: card.entranceOpacity
                        transform: Translate { x: card.visualX; y: card.visualY }
                        scale: card.visualScale
                        PressSurface {
                            id: rowFace
                            anchors.fill: parent
                            theme: page.theme
                            pressed: row.down
                            hovered: row.hovered
                            keyboardFocus: row.visualFocus
                            curve: 20
                        }
                    }
                    contentItem: RowLayout {
                        spacing: 14
                        opacity: card.entranceOpacity
                        // Text moves without stretching; the buttons keep their
                        // final grid positions throughout the visual transition.
                        transform: Translate { x: card.visualX + rowFace.contentOffsetX; y: card.visualY + rowFace.contentOffset }
                        Image {
                            source: Artwork.AppIcons.windowSource({icon: card.iconName, appId: card.appId})
                            sourceSize: Qt.size(48, 48)
                            Layout.preferredWidth: 40
                            Layout.preferredHeight: 40
                            fillMode: Image.PreserveAspectFit
                        }
                        Text {
                            Layout.fillWidth: true
                            text: row.windowTitle
                            textFormat: Text.PlainText
                            font.family: page.theme.fontFamily
                            font.variableAxes: page.theme.fontAxes(Font.Normal)
                            font.pixelSize: 16
                            color: rowFace.foreground
                            maximumLineCount: 2
                            wrapMode: Text.Wrap
                            elide: Text.ElideRight
                        }
                        Item { Layout.preferredWidth: 40 }
                    }
                    TouchButton {
                        id: closeButton
                        objectName: "windowClose-" + card.windowId
                        theme: page.theme
                        anchors.right: parent.right
                        anchors.rightMargin: 8
                        anchors.verticalCenter: parent.verticalCenter
                        width: 48
                        height: 50
                        opacity: card.entranceOpacity
                        curve: 24
                        plain: true
                        iconSize: 18
                        symbol: "window-close"
                        label: qsTr("%1 닫기").arg(row.windowTitle)
                        onClicked: page.stateModel.runAction("close", card.windowId)
                    }
                }
            }
            Mascot {
                visible: list.count === 0 && page.stateModel.windowMessage !== ""
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.max(0, parent.height / 2 - height - 22)
                theme: page.theme
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height / 2 + 2
                width: Math.max(0, parent.width - 20)
                horizontalAlignment: Text.AlignHCenter
                visible: list.count === 0
                text: page.stateModel.windowMessage || qsTr("창 목록을 읽는 중…")
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: 16
                wrapMode: Text.Wrap
            }
        }

        GridLayout {
            id: actions
            Layout.fillWidth: true
            readonly property int count: page.stateModel.pairingVerified === true ? 4 : 3
            columns: width >= count * 138 + (count - 1) * 8 ? count : width >= 288 ? 2 : 1
            uniformCellWidths: true
            rowSpacing: 8
            columnSpacing: 8
            Repeater {
                model: [["Overview", qsTr("한눈에 보기"), "windows"], ["Grid View", qsTr("데스크톱 격자"), "grid"], ["Edit Tiles", qsTr("창 배치 편집"), "columns"]]
                TouchButton {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    theme: page.theme
                    enabled: page.stateModel.shortcuts.includes(modelData[0])
                    text: modelData[1]
                    symbol: modelData[2]
                    Accessible.description: enabled ? "" : qsTr("현재 KWin 세션에서 사용할 수 없습니다.")
                    plain: true
                    onClicked: page.stateModel.runAction("shortcut", modelData[0])
                }
            }
            TouchButton {
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                theme: page.theme
                id: pairEntry
                objectName: "windowPairEntry"
                text: qsTr("두 창 나란히")
                symbol: "columns"
                strong: true
                visible: page.stateModel.pairingVerified === true
                onClicked: page.openPairing()
            }
        }
    }

    ColumnLayout {
        objectName: "windowPairScene"
        anchors.fill: parent
        spacing: 10
        visible: page.choosingPair || (motion.fade && page.pairFade > 0)
        enabled: page.choosingPair
        opacity: motion.fade ? motion.entryOpacity + page.boundedPairFade * (1 - motion.entryOpacity) : 1
        transform: Translate { x: page.slideDistance * (1 - page.slide) }
        TouchButton {
            id: back
            objectName: "windowPairBack"
            enabled: !page.operationBusy
            theme: page.theme
            text: qsTr("열린 창 목록으로")
            symbol: "go-previous"
            onClicked: {
                page.choosingPair = false;
                pairEntry.forceActiveFocus(Qt.BacktabFocusReason);
            }
        }
        Loader {
            id: pairPanel
            objectName: "windowPairPanel"
            Layout.fillWidth: true
            Layout.fillHeight: true
            onLoaded: {
                back.forceActiveFocus(Qt.TabFocusReason);
                item.refresh();
            }
            onStatusChanged: {
                if (status === Loader.Error) {
                    page.choosingPair = false;
                    page.stateModel.actionMessage = qsTr("두 창 나란히를 열 수 없습니다. 창 목록에서 다시 시도하세요.");
                }
            }
        }
    }
}
