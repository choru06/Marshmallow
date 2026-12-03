pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "NotificationPolicy.js" as Policy
import "ListSync.js" as ListSync

// Everything that has arrived and was not dismissed, newest first.
Item {
    id: page
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property var center: stateModel.notify
    readonly property var notes: center ? center.list : []
    // Rows are keyed by notification, so an arrival or a dismissal only adds or
    // removes its own card. The others keep their delegate, swipe and scroll position.
    readonly property var noteByKey: ({})
    function noteFor(key) { return noteByKey[key] || null; }
    function syncRows() {
        const keys = [];
        for (const note of notes) {
            const key = Policy.noteKey(note);
            if (!key || keys.includes(key)) continue;
            noteByKey[key] = note;
            keys.push(key);
        }
        ListSync.syncKeyed(rows, "noteKey", keys);
        for (const key of Object.keys(noteByKey)) if (!keys.includes(key)) delete noteByKey[key];
    }
    onNotesChanged: syncRows()
    Component.onCompleted: syncRows()
    ListModel { id: rows }
    implicitHeight: Math.max(190, Math.min(520, list.contentHeight + 60))

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        ListView {
            id: list
            objectName: "notificationHistory"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            // Layout remains at its final coordinates. ToastCard animates only its
            // painted surface when a sibling moves, so input never follows a tween.
            model: rows
            ScrollIndicator.vertical: ScrollIndicator {}
            delegate: ToastCard {
                id: historyCard
                required property string noteKey
                width: list.width
                theme: page.theme
                center: page.center
                note: page.noteFor(noteKey)
                when: page.center.age(note, page.stateModel.clock.date)
                onCloseRequested: historyCard.note.dismiss()
                onSwiped: historyCard.note.dismiss()
                // The sheet closes only when the tap opened something in the app.
                onActivated: if (historyCard.hasDefaultAction) page.stateModel.page = ""
            }
            Mascot {
                id: resting
                visible: list.count === 0
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.max(0, parent.height / 2 - height - 8)
                theme: page.theme
                mood: "sleep"
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.top: resting.bottom
                anchors.topMargin: 12
                visible: list.count === 0
                text: "새 알림이 없습니다."
                color: page.theme.secondary
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Normal)
                font.pixelSize: page.theme.typeScale.body
            }
        }
        // Clearing cannot be undone, so the first tap only asks.
        TouchButton {
            id: clearButton
            objectName: "notificationClearAll"
            property bool armed: false
            theme: page.theme
            Layout.fillWidth: true
            visible: list.count > 0
            strong: armed
            text: armed ? list.count + "개 모두 지우기" : "모두 지우기"
            label: armed ? text + ", 한 번 더 누르면 지웁니다" : text
            onVisibleChanged: armed = false
            onClicked: {
                if (!armed) { armed = true; disarm.restart(); return; }
                armed = false;
                page.center.clearAll();
            }
            Timer { id: disarm; interval: 4000; onTriggered: clearButton.armed = false }
        }
    }
}
