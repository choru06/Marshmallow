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
    property bool choosingPair: false
    readonly property bool operationBusy: !!(choosingPair && pairPanel.item && pairPanel.item.busy)
    readonly property real slideDistance: Math.min(width / 5, theme.travel * 4 * theme.motionStrength)
    property real slide: choosingPair ? 1 : 0
    clip: true
    // Tall enough for the open windows, and a fixed working height while pairing.
    implicitHeight: choosingPair || slide > 0 ? 500
                  : Math.max(168, Math.min(420, list.contentHeight)) + actions.implicitHeight + 10
    Behavior on slide {
        enabled: page.slideDistance > 0
        NumberAnimation {
            duration: page.theme.duration(page.choosingPair ? page.theme.openMs : page.theme.closeMs)
            easing.type: page.choosingPair ? Easing.OutBack : Easing.OutCubic
            easing.overshoot: page.theme.overshoot * page.theme.motionStrength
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
            capability: true
        });
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        visible: !page.choosingPair || page.slide < 1
        enabled: !page.choosingPair
        opacity: Math.max(0, Math.min(1, 1 - page.slide))
        transform: Translate { x: -page.slideDistance * page.slide }
        // Windows are cards in a grid: an icon to recognise the app and room for a long title.
        GridView {
            id: list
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
            readonly property bool moving: page.theme.motionEnabled && page.theme.travel > 0
            add: Transition {
                enabled: page.theme.motionEnabled
                NumberAnimation { property: "opacity"; from: 0; to: 1; duration: page.theme.duration(180) }
                NumberAnimation { property: "scale"; from: list.moving ? 0.92 : 1; to: 1; duration: page.theme.duration(220); easing.type: Easing.OutBack }
            }
            remove: Transition {
                enabled: page.theme.motionEnabled
                NumberAnimation { property: "opacity"; to: 0; duration: page.theme.duration(140) }
                NumberAnimation { property: "scale"; to: list.moving ? 0.92 : 1; duration: page.theme.duration(140); easing.type: Easing.OutCubic }
            }
            displaced: Transition {
                enabled: list.moving
                NumberAnimation { properties: "x,y"; duration: page.theme.duration(240); easing.type: Easing.OutCubic }
            }
            delegate: Item {
                id: card
                required property int index
                required property string windowId
                required property string caption
                required property string iconName
                required property string appId
                width: list.cellWidth
                height: list.cellHeight
                Button {
                    id: row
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
                    background: PressSurface {
                        id: rowFace
                        theme: page.theme
                        pressed: row.down
                        hovered: row.hovered
                        keyboardFocus: row.visualFocus
                        curve: 20
                    }
                    contentItem: RowLayout {
                        spacing: 14
                        transform: Translate { x: rowFace.contentOffsetX; y: rowFace.contentOffset }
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
                        TouchButton {
                            theme: page.theme
                            Layout.preferredWidth: 48
                            Layout.rightMargin: -8
                            curve: 24
                            plain: true
                            iconSize: 18
                            symbol: "window-close"
                            label: qsTr("%1 닫기").arg(row.windowTitle)
                            onClicked: page.stateModel.runAction("close", card.windowId)
                        }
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
                text: qsTr("두 창 나란히")
                symbol: "columns"
                strong: true
                visible: page.stateModel.pairingVerified === true
                onClicked: page.openPairing()
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 10
        visible: page.choosingPair || page.slide > 0
        enabled: page.choosingPair
        opacity: Math.max(0, Math.min(1, page.slide))
        transform: Translate { x: page.slideDistance * (1 - page.slide) }
        TouchButton {
            id: back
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
            Connections {
                target: page
                function onSlideChanged() {
                    if (!page.choosingPair && page.slide === 0) pairPanel.source = "";
                }
            }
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
