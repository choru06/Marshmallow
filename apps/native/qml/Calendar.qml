import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 캘린더")
    width: 1020
    height: 760
    minimumHeight: 560
    property string today: host.localToday()
    property string selectedDay: today
    property bool weekly: false
    property var snapshot: ({days: [], events: [], label: ""})
    property string statusText: ""
    readonly property bool wide: width >= 800
    function refresh() {
        const result = host.calendarView(selectedDay, weekly)
        snapshot = result.ok ? result.value : {days: [], events: [], label: selectedDay}
        statusText = result.ok ? "" : result.error
    }
    function select(day) {
        selectedDay = day
        refresh()
    }
    function changeView(value) {
        weekly = value
        refresh()
    }
    Component.onCompleted: refresh()
    onActiveChanged: if (active) { today = host.localToday(); refresh() }
    Timer {
        interval: 60000
        running: root.visible
        repeat: true
        onTriggered: root.today = root.host.localToday()
    }
    CalendarEditor {
        id: editor
        parent: Overlay.overlay
        theme: root.theme
        host: root.host
        onSaved: day => root.select(day)
        onRemoved: root.refresh()
    }
    MallowConfirmDialog {
        id: jumpDialog
        parent: Overlay.overlay
        theme: root.theme
        width: Math.min(380, parent.width - 24)
        title: qsTr("날짜로 이동")
        confirmationText: qsTr("이동")
        contentItem: ColumnLayout {
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: qsTr("날짜를 YYYY-MM-DD 형식으로 입력하세요.")
            }
            MallowField {
                id: jumpField
                objectName: "calendarJumpDate"
                theme: root.theme
                Layout.fillWidth: true
                maximumLength: 10
                Accessible.name: qsTr("이동할 날짜")
            }
        }
        onAccepted: {
            const target = jumpField.text.trim()
            if (root.host.validCalendarDay(target)) root.select(target)
            else root.statusText = qsTr("올바른 날짜를 입력하세요 (1900~2100년).")
        }
    }
    Shortcut {
        sequence: StandardKey.New
        enabled: !editor.visible && root.host.calendarAvailable
        onActivated: editor.edit(null, root.selectedDay)
    }
    Shortcut {
        sequence: "F5"
        enabled: !editor.visible
        onActivated: root.refresh()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("캘린더")
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                elide: Text.ElideRight
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarToday"
                text: qsTr("오늘")
                onClicked: { root.today = root.host.localToday(); root.select(root.today) }
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarNew"
                primary: true
                text: qsTr("새 일정")
                enabled: root.host.calendarAvailable
                onClicked: editor.edit(null, root.selectedDay)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "calendarPrevious"
                text: "‹"
                Accessible.name: root.weekly ? qsTr("이전 주") : qsTr("이전 달")
                onClicked: root.select(root.host.stepCalendar(root.selectedDay, -1, root.weekly))
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarPeriod"
                Layout.fillWidth: true
                text: root.weekly && !root.wide ? root.selectedDay : root.snapshot.label
                Accessible.name: qsTr("현재 %1 · 날짜로 이동").arg(root.snapshot.label)
                onClicked: {
                    jumpField.text = root.selectedDay
                    jumpDialog.open()
                }
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarNext"
                text: "›"
                Accessible.name: root.weekly ? qsTr("다음 주") : qsTr("다음 달")
                onClicked: root.select(root.host.stepCalendar(root.selectedDay, 1, root.weekly))
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: root.theme
                objectName: "calendarMonth"
                text: qsTr("월간")
                primary: !root.weekly
                Layout.fillWidth: true
                onClicked: root.changeView(false)
            }
            MallowButton {
                theme: root.theme
                objectName: "calendarWeek"
                text: qsTr("주간")
                primary: root.weekly
                Layout.fillWidth: true
                onClicked: root.changeView(true)
            }
            MallowButton {
                theme: root.theme
                text: "↻"
                Accessible.name: qsTr("일정 새로고침")
                onClicked: root.refresh()
            }
        }
        GridLayout {
            columns: root.wide ? 2 : 1
            columnSpacing: 10
            rowSpacing: 6
            Layout.fillWidth: true
            Layout.fillHeight: true
            ScrollView {
                id: calendarScroll
                objectName: "calendarGrid"
                Layout.fillWidth: true
                Layout.fillHeight: root.wide
                Layout.preferredWidth: root.wide ? 540 : -1
                Layout.preferredHeight: root.wide ? -1 : Math.min(calendarGrid.implicitHeight + 10, root.height * 0.47)
                Layout.minimumHeight: root.weekly ? 90 : 120
                clip: true
                contentWidth: Math.max(availableWidth, 7 * root.theme.target + 12)
                contentHeight: calendarGrid.implicitHeight
                ScrollBar.horizontal.policy: ScrollBar.AsNeeded
                ScrollBar.vertical.policy: ScrollBar.AsNeeded
                GridLayout {
                    id: calendarGrid
                    width: calendarScroll.contentWidth
                    columns: 7
                    columnSpacing: 2
                    rowSpacing: 2
                    Repeater {
                        model: [qsTr("월"), qsTr("화"), qsTr("수"), qsTr("목"), qsTr("금"), qsTr("토"), qsTr("일")]
                        MallowLabel {
                            required property string modelData
                            theme: root.theme
                            text: modelData
                            Layout.fillWidth: true
                            horizontalAlignment: Text.AlignHCenter
                        }
                    }
                    Repeater {
                        model: root.snapshot.days
                        MallowButton {
                            id: dayButton
                            required property var modelData
                            theme: root.theme
                            objectName: "calendarDay" + modelData.iso
                            Layout.fillWidth: true
                            Layout.preferredWidth: root.theme.target
                            Layout.preferredHeight: root.wide ? 64 : root.theme.target
                            enabled: modelData.allowed
                            padding: 4
                            primary: modelData.iso === root.selectedDay
                            text: modelData.number + (modelData.iso === root.today ? " ·" : "")
                            Accessible.name: modelData.iso + qsTr(" · 일정 %1개").arg(modelData.count)
                            contentItem: ColumnLayout {
                                spacing: 0
                                Text {
                                    Layout.fillWidth: true
                                    text: dayButton.text
                                    horizontalAlignment: Text.AlignHCenter
                                    color: dayButton.modelData.inMonth || root.weekly ? dayButton.contentInk : dayButton.secondaryContentInk
                                    font.pixelSize: root.theme.body
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: dayButton.modelData.count > 0 ? qsTr("%1개").arg(dayButton.modelData.count) : ""
                                    horizontalAlignment: Text.AlignHCenter
                                    color: dayButton.secondaryContentInk
                                    font.pixelSize: root.theme.caption
                                    elide: Text.ElideRight
                                }
                            }
                            onClicked: root.select(modelData.iso)
                        }
                    }
                }
            }
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 340 : -1
                Layout.minimumHeight: 90
                MallowLabel {
                    theme: root.theme
                    heading: true
                    text: root.weekly ? qsTr("선택한 주 일정") : root.selectedDay + qsTr(" 일정")
                    Layout.fillWidth: true
                }
                MallowLabel {
                    theme: root.theme
                    text: root.statusText || (root.snapshot.events.length ? qsTr("%1개 일정").arg(root.snapshot.events.length) + (root.snapshot.limited ? qsTr(" · 일부만 표시") : "") : qsTr("일정이 없습니다."))
                    textFormat: Text.PlainText
                    Layout.fillWidth: true
                }
                ListView {
                    id: events
                    objectName: "calendarAgenda"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: root.snapshot.events
                    ScrollBar.vertical: ScrollBar {}
                    delegate: MallowButton {
                        id: entry
                        required property var modelData
                        required property int index
                        theme: root.theme
                        objectName: "calendarEvent" + index
                        width: events.width
                        height: Math.max(root.theme.target, 64)
                        text: modelData.title
                        Accessible.name: modelData.occurrenceDay + " · " + modelData.title + " · " + (modelData.allDay ? qsTr("종일") : modelData.start + "–" + modelData.end)
                        contentItem: ColumnLayout {
                            spacing: 2
                            Text {
                                text: entry.text
                                textFormat: Text.PlainText
                                font.bold: true
                                font.pixelSize: root.theme.body
                                color: entry.contentInk
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: (root.weekly ? entry.modelData.occurrenceDay + " · " : "")
                                      + (entry.modelData.allDay ? qsTr("종일") : entry.modelData.start + "–" + entry.modelData.end)
                                      + (entry.modelData.repeat !== "none" ? qsTr(" · 반복") : entry.modelData.endDay !== entry.modelData.day ? qsTr(" · 여러 날") : "")
                                color: entry.secondaryContentInk
                                font.pixelSize: root.theme.caption
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                        }
                        onClicked: editor.edit(modelData, root.selectedDay)
                    }
                }
            }
        }
    }
}
