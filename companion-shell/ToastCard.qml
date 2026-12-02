pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell.Services.Notifications
import "icons/Fluent.js" as Fluent

// The hit area stays still while the painted card follows the finger.
FocusScope {
    id: card
    required property var theme
    required property var center
    required property var note
    property bool floating: false
    // Shown after the app name in the list, such as "3분 전".
    property string when: ""
    signal closeRequested()
    signal activated()
    // The owner decides whether to hide a popup or dismiss a history entry.
    signal swiped()
    signal expired()

    readonly property string icon: center.iconFor(note)
    readonly property bool critical: note.urgency === NotificationUrgency.Critical
    readonly property bool moving: theme.motionEnabled && theme.reducedMotion !== true && theme.travel > 0
    readonly property bool interacting: contact.active || swipe.pressed || swipe.active || hover.hovered || card.activeFocus
    readonly property real dragOffset: visual.x
    readonly property real swipeProgress: Math.min(1, Math.abs(dragOffset) / swipe.commitDistance)
    property real restingOffset: 0
    property real gestureStartOffset: 0
    property real dismissalOpacity: 1
    property bool dismissing: false
    property bool activationBlocked: false
    implicitHeight: content.implicitHeight + 28

    function activate() {
        if (activationBlocked || dismissing || swipe.active) return;
        const main = note.actions.find(action => action.identifier === "default");
        if (main) main.invoke();
        activated();
    }
    function returnToRest() {
        if (dismissing) return;
        rebound.stop();
        if (!moving) restingOffset = 0;
        else rebound.restart();
    }
    function dismissWithSwipe(direction) {
        if (dismissing) return;
        activationBlocked = true;
        dismissing = true;
        rebound.stop();
        departureX.to = moving ? direction * (width + 24) : restingOffset;
        departure.restart();
    }

    // Expose the meaning of the gesture before it commits. Popups stay in history.
    Rectangle {
        anchors.fill: parent
        radius: 20
        color: card.theme.tint
        opacity: Math.min(1, Math.abs(card.dragOffset) / 64) * card.dismissalOpacity
        visible: opacity > 0
        Row {
            anchors.verticalCenter: parent.verticalCenter
            x: card.dragOffset >= 0 ? 18 : parent.width - width - 18
            spacing: 8
            ShellGlyph {
                anchors.verticalCenter: parent.verticalCenter
                width: 20
                height: 20
                theme: card.theme
                tone: card.theme.berry
                source: Fluent.urlFor(card.floating ? "notifications" : "window-close")
            }
            Text {
                text: card.floating ? "보관" : "지우기"
                color: card.theme.berry
                font.family: card.theme.fontFamily
                font.variableAxes: card.theme.fontAxes(Font.DemiBold)
                font.pixelSize: card.theme.typeScale.caption
            }
        }
    }

    Rectangle {
        id: visual
        objectName: "notificationSurface"
        x: card.moving ? (swipe.active ? card.gestureStartOffset + swipe.translation : card.restingOffset) : 0
        width: card.width
        height: card.height
        radius: 20
        color: card.floating ? card.theme.paper : card.theme.card
        border.width: swipe.active && !card.moving ? 2 : 0
        border.color: swipe.progress >= 1 ? card.theme.berry : card.theme.secondary
        opacity: card.dismissalOpacity * (1 - Math.min(0.32, Math.abs(x) / Math.max(1, width) * 0.4))
        activeFocusOnTab: true
        Accessible.role: Accessible.Button
        Accessible.name: [card.note.appName || "", card.center.clean(card.note.summary), card.center.clean(card.note.body)].filter(Boolean).join(". ")
        Accessible.description: card.floating ? "옆으로 밀어 보관하거나 닫기 버튼으로 지울 수 있습니다." : "옆으로 밀거나 닫기 버튼으로 지울 수 있습니다."
        Accessible.onPressAction: card.activate()
        Keys.onReturnPressed: card.activate()
        Keys.onEnterPressed: card.activate()
        Keys.onSpacePressed: card.activate()

        Loader {
            anchors.fill: parent
            active: card.floating
            z: -1
            sourceComponent: SurfaceShadow { dark: card.theme.isDark === true; cornerRadius: visual.radius }
        }
        Rectangle {
            visible: visual.activeFocus
            anchors.fill: parent
            radius: parent.radius
            color: "transparent"
            border.width: 2
            border.color: card.theme.berry
        }
        // A critical notification carries the accent on its edge instead of a louder surface.
        Rectangle {
            visible: card.critical
            x: 0
            anchors.verticalCenter: parent.verticalCenter
            width: 4
            height: parent.height - 2 * visual.radius
            radius: 2
            color: card.theme.berry
        }
        MouseArea {
            anchors.fill: parent
            property point pressPosition: Qt.point(0, 0)
            property bool moved: false
            onPressed: mouse => { pressPosition = Qt.point(mouse.x, mouse.y); moved = false; }
            onPositionChanged: mouse => {
                if (pressed && Math.hypot(mouse.x - pressPosition.x, mouse.y - pressPosition.y) > 12)
                    moved = true;
            }
            onCanceled: moved = true
            onClicked: if (!moved) card.activate()
        }
        ColumnLayout {
            id: content
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 14
            anchors.leftMargin: 16
            anchors.rightMargin: 8
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 12
                Rectangle {
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 40
                    Layout.preferredHeight: 40
                    radius: 12
                    color: card.theme.tint
                    Image {
                        id: picture
                        anchors.fill: parent
                        anchors.margins: card.note.image ? 0 : 6
                        visible: status === Image.Ready
                        source: card.icon
                        sourceSize: Qt.size(64, 64)
                        fillMode: Image.PreserveAspectCrop
                    }
                    ShellGlyph {
                        anchors.centerIn: parent
                        width: 20
                        height: 20
                        visible: !picture.visible
                        theme: card.theme
                        tone: card.theme.berry
                        source: Fluent.urlFor("notifications")
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: [card.note.appName || "", card.when].filter(Boolean).join(" · ")
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Normal)
                        font.pixelSize: card.theme.typeScale.caption
                        color: card.theme.secondary
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: card.center.clean(card.note.summary)
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: card.theme.typeScale.control
                        color: card.theme.ink
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: text !== ""
                        text: card.center.clean(card.note.body)
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: card.floating ? 3 : 6
                        elide: Text.ElideRight
                        font.family: card.theme.fontFamily
                        font.variableAxes: card.theme.fontAxes(Font.Normal)
                        font.pixelSize: card.theme.typeScale.caption + 1
                        color: card.theme.ink
                    }
                }
                TouchButton {
                    objectName: "notificationClose"
                    theme: card.theme
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    Layout.topMargin: -6
                    curve: 24
                    plain: true
                    iconSize: 16
                    symbol: "window-close"
                    label: "알림 지우기"
                    onClicked: if (!card.activationBlocked && !card.dismissing) card.closeRequested()
                }
            }
            Flow {
                id: actionFlow
                objectName: "notificationActions"
                Layout.fillWidth: true
                Layout.rightMargin: 8
                visible: actions.count > 0
                spacing: 8
                Repeater {
                    id: actions
                    model: card.note.actions.filter(action => action.identifier !== "default" && action.text)
                    TouchButton {
                        required property var modelData
                        objectName: "notificationAction"
                        theme: card.theme
                        width: Math.max(48, (actionFlow.width - (actions.count > 1 ? actionFlow.spacing : 0)) / Math.min(2, actions.count))
                        filled: card.floating
                        baseHeight: 48
                        text: modelData.text
                        onClicked: {
                            if (card.activationBlocked || card.dismissing) return;
                            modelData.invoke();
                            card.activated();
                        }
                    }
                }
            }
        }
    }
    HoverHandler { id: hover }
    // A vertical scroll or canceled drag must never turn into a notification action.
    PointHandler {
        id: contact
        target: null
        acceptedButtons: Qt.LeftButton
        onActiveChanged: {
            if (active) card.activationBlocked = false;
            else Qt.callLater(() => {
                if (!contact.active && !swipe.pressed) card.activationBlocked = false;
            });
        }
        onPointChanged: {
            if (active && Math.hypot(point.scenePosition.x - point.scenePressPosition.x,
                                     point.scenePosition.y - point.scenePressPosition.y) > 12)
                card.activationBlocked = true;
        }
    }
    SwipeGesture {
        id: swipe
        objectName: "notificationSwipe"
        anchors.fill: parent
        z: 1
        enabled: !card.dismissing && card.theme.touchGesturesEnabled !== false
        axis: Qt.Horizontal
        commitDistance: Math.min(120, card.width * 0.34)
        minimumFlickDistance: 48
        flickVelocity: 800
        onPressedChanged: {
            if (pressed) {
                rebound.stop();
                card.gestureStartOffset = card.restingOffset;
                card.activationBlocked = false;
            } else if (!active && !card.dismissing) {
                Qt.callLater(() => { if (!swipe.pressed && !swipe.active) card.returnToRest(); });
            }
        }
        onActiveChanged: {
            if (active) card.activationBlocked = true;
            else card.restingOffset = card.gestureStartOffset + translation;
        }
        onCanceled: card.returnToRest()
        onCommitted: direction => card.dismissWithSwipe(direction)
    }
    NumberAnimation {
        id: rebound
        target: card
        property: "restingOffset"
        to: 0
        duration: card.moving ? card.theme.duration(220) : 0
        easing.type: Easing.OutCubic
    }
    SequentialAnimation {
        id: departure
        ParallelAnimation {
            NumberAnimation {
                id: departureX
                target: card
                property: "restingOffset"
                duration: card.moving ? card.theme.duration(180) : 0
                easing.type: Easing.OutCubic
            }
            NumberAnimation {
                target: card
                property: "dismissalOpacity"
                to: 0
                duration: card.theme.fades && card.theme.motionEnabled ? card.theme.duration(140) : 0
            }
        }
        ScriptAction { script: card.swiped() }
    }
    // Give a fresh reading window after a touch, keyboard focus, or pointer hover.
    Timer {
        objectName: "notificationExpiry"
        interval: card.note.expireTimeout > 0 ? Math.max(2000, card.note.expireTimeout * 1000) : 5000
        running: card.floating && !card.critical && !card.interacting && !card.dismissing
        onTriggered: card.expired()
    }
}
