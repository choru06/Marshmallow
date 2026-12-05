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
    property string selectedApp: ""
    readonly property var history: {
        const byKey = Object.create(null);
        const apps = Object.create(null);
        const entries = [];
        for (const note of notes) {
            const key = Policy.noteKey(note);
            if (!key || byKey[key]) continue;
            const app = (note.appName || "").replace(/\s+/g, " ").trim()
                || Policy.cleanText(note.summary).replace(/\s+/g, " ").trim() || "이름 없는 앱";
            byKey[key] = note;
            apps[app] = (apps[app] || 0) + 1;
            entries.push({key: key, app: app, note: note});
        }
        return {byKey: byKey, apps: apps, entries: entries};
    }
    // Rows are keyed by notification, so an arrival or a dismissal only adds or
    // removes its own card. The others keep their delegate, swipe and scroll position.
    readonly property var noteByKey: Object.create(null)
    function noteFor(key) { return noteByKey[key] || null; }
    function syncHistory() {
        const apps = Object.keys(history.apps).sort((a, b) => a.localeCompare(b));
        const values = Object.create(null);
        values[""] = {caption: "전체 (" + history.entries.length + ")"};
        for (const app of apps) values[app] = {caption: app + " (" + history.apps[app] + ")"};
        ListSync.syncKeyed(filters, "app", [""].concat(apps), values);

        // Keep removed notes available until their rows have been removed.
        Object.assign(noteByKey, history.byKey);
        if (selectedApp && !history.apps[selectedApp]) selectedApp = "";
        else syncRows();
        for (const key of Object.keys(noteByKey)) if (!history.byKey[key]) delete noteByKey[key];
    }
    function syncRows() {
        const entries = selectedApp ? history.entries.filter(entry => entry.app === selectedApp) : history.entries;
        ListSync.syncKeyed(rows, "noteKey", entries.map(entry => entry.key));
    }
    readonly property var clearTargets: Policy.clearTargets(history.entries, selectedApp,
        center ? center.arrivalOrder : null)
    function clearSelection(targets) {
        // Only dismiss the confirmed history rows, not hidden transient popups
        // or a replacement that arrives while a preceding dismissal is handled.
        for (const target of targets) {
            const current = clearTargets.find(entry => entry.key === target.key);
            if (Policy.sameClearTarget(target, current) && current.note) current.note.dismiss();
        }
    }
    onClearTargetsChanged: {
        if (clearButton && clearButton.armed && !Policy.sameClearTargets(clearButton.confirmedTargets, clearTargets))
            clearButton.resetConfirmation();
    }
    onHistoryChanged: syncHistory()
    onSelectedAppChanged: {
        clearButton.resetConfirmation();
        syncRows();
    }
    Keys.onEscapePressed: event => {
        if (!clearButton.armed) { event.accepted = false; return; }
        clearButton.resetConfirmation();
        event.accepted = true;
    }
    Component.onCompleted: syncHistory()
    ListModel { id: rows }
    ListModel { id: filters }
    implicitHeight: Math.max(190, Math.min(520, list.contentHeight + 60 + (filterBar.visible ? filterBar.height + 12 : 0)))

    ColumnLayout {
        anchors.fill: parent
        spacing: 12
        Flickable {
            id: filterBar
            objectName: "notificationFilters"
            readonly property int focusMargin: 3
            Layout.fillWidth: true
            Layout.preferredHeight: 48 + 2 * focusMargin
            visible: filters.count > 2 || page.selectedApp !== ""
            contentWidth: chips.width + 2 * focusMargin
            contentHeight: height
            flickableDirection: Flickable.HorizontalFlick
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            ScrollIndicator.horizontal: ScrollIndicator {}

            function revealChip(chip) {
                const end = chip.x + chip.width + 2 * focusMargin;
                if (chip.x < contentX) contentX = chip.x;
                else if (end > contentX + width) contentX = end - width;
            }
            WheelHandler {
                target: null
                acceptedDevices: PointerDevice.Mouse
                onWheel: event => {
                    const delta = event.pixelDelta.x || event.pixelDelta.y || (event.angleDelta.x || event.angleDelta.y) / 2;
                    const next = Math.max(0, Math.min(filterBar.contentWidth - filterBar.width, filterBar.contentX - delta));
                    event.accepted = next !== filterBar.contentX;
                    if (event.accepted) filterBar.contentX = next;
                }
            }
            Row {
                id: chips
                x: filterBar.focusMargin
                y: filterBar.focusMargin
                spacing: 6
                Repeater {
                    model: filters
                    TouchButton {
                        id: chip
                        required property string app
                        required property string caption
                        objectName: app ? "notificationFilter_" + app : "notificationFilterAll"
                        theme: page.theme
                        baseHeight: 48
                        curve: 24
                        width: Math.min(implicitWidth, Math.max(48, filterBar.width - 2 * filterBar.focusMargin))
                        text: caption
                        accent: page.selectedApp === app
                        Accessible.role: Accessible.RadioButton
                        Accessible.checkable: true
                        Accessible.checked: accent
                        Accessible.onToggleAction: page.selectedApp = app
                        onClicked: page.selectedApp = app
                        onActiveFocusChanged: if (activeFocus) filterBar.revealChip(chip)
                        onWidthChanged: if (activeFocus) filterBar.revealChip(chip)
                        function activateFromKey(event) {
                            event.accepted = true;
                            if (!event.isAutoRepeat) click();
                        }
                        Keys.onReturnPressed: event => activateFromKey(event)
                        Keys.onEnterPressed: event => activateFromKey(event)
                    }
                }
            }
        }
        ListView {
            id: list
            objectName: "notificationHistory"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 8
            // Filtering and clearing can remove rows before offscreen cards finish incubating.
            cacheBuffer: 0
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
            property var confirmedTargets: []
            readonly property string confirmText: page.selectedApp ? "이 앱 " + page.clearTargets.length + "개 지우기"
                                                                 : page.clearTargets.length + "개 모두 지우기"
            function resetConfirmation() {
                armed = false;
                confirmedTargets = [];
                disarm.stop();
            }
            theme: page.theme
            Layout.fillWidth: true
            visible: rows.count > 0
            strong: armed
            text: page.selectedApp ? confirmText + (armed ? " · 한 번 더" : "")
                                   : armed ? confirmText : "모두 지우기"
            label: armed ? confirmText + ", 한 번 더 누르면 지웁니다" : text
            onVisibleChanged: if (!visible) { armed = false; confirmedTargets = []; }
            onClicked: {
                const current = page.clearTargets;
                if (!current.length) { resetConfirmation(); return; }
                if (!armed || !Policy.sameClearTargets(confirmedTargets, current)) {
                    confirmedTargets = current;
                    armed = true;
                    disarm.restart();
                    return;
                }
                const targets = confirmedTargets;
                resetConfirmation();
                page.clearSelection(targets);
            }
            Timer { id: disarm; interval: 4000; onTriggered: clearButton.resetConfirmation() }
        }
    }
}
