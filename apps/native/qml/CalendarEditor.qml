import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

Dialog {
    id: panel
    required property var theme
    required property var host
    property string eventId: ""
    property double revision: 0
    property string statusText: ""
    property bool deleteArmed: false
    readonly property bool composing: titleField.inputMethodComposing || dayField.inputMethodComposing
        || startField.inputMethodComposing || endField.inputMethodComposing || detailsField.inputMethodComposing
    signal saved(string day)
    signal removed()
    objectName: "calendarEditor"
    title: eventId ? qsTr("일정 수정") : qsTr("새 일정")
    modal: true
    focus: true
    closePolicy: Popup.NoAutoClose
    anchors.centerIn: parent
    width: Math.min(540, parent.width - 16)
    height: Math.min(610, parent.height - 16)
    padding: 12

    function edit(event, day) {
        eventId = event ? event.id : ""
        revision = event ? event.revision : 0
        titleField.text = event ? event.title : ""
        dayField.text = event ? event.day : day
        allDay.checked = event ? event.allDay : true
        startField.text = event && !event.allDay ? event.start : "09:00"
        endField.text = event && !event.allDay ? event.end : "10:00"
        detailsField.text = event ? event.details : ""
        statusText = ""
        deleteArmed = false
        open()
    }
    function save() {
        if (composing || deleteArmed) return
        const result = host.saveEvent(eventId, revision, dayField.text.trim(), titleField.text,
                                      allDay.checked, startField.text.trim(), endField.text.trim(), detailsField.text)
        if (!result.ok) {
            statusText = result.error
            return
        }
        saved(dayField.text.trim())
        close()
    }
    function remove() {
        if (!eventId || composing || !deleteArmed) return
        const result = host.removeEvent(eventId, revision)
        if (!result.ok) {
            statusText = result.error
            deleteArmed = false
            return
        }
        removed()
        close()
    }
    onOpened: titleField.forceActiveFocus()
    onClosed: {
        statusText = ""
        deleteArmed = false
        titleField.text = ""
        detailsField.text = ""
    }

    background: Rectangle {
        color: panel.theme.window
        radius: panel.theme.radius
        border.color: panel.theme.tint
    }
    header: MallowLabel {
        theme: panel.theme
        heading: true
        padding: 12
        text: panel.title
    }
    contentItem: ScrollView {
        id: scroll
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            width: scroll.availableWidth
            spacing: 6
            MallowLabel {
                theme: panel.theme
                text: qsTr("제목")
                Layout.fillWidth: true
            }
            MallowField {
                id: titleField
                theme: panel.theme
                objectName: "calendarTitle"
                Accessible.name: qsTr("일정 제목")
                maximumLength: 120
                Layout.fillWidth: true
            }
            MallowLabel {
                theme: panel.theme
                text: qsTr("날짜 (YYYY-MM-DD)")
                Layout.fillWidth: true
            }
            MallowField {
                id: dayField
                theme: panel.theme
                objectName: "calendarDate"
                Accessible.name: qsTr("일정 날짜")
                maximumLength: 10
                Layout.fillWidth: true
            }
            MallowSwitch {
                id: allDay
                theme: panel.theme
                objectName: "calendarAllDay"
                text: qsTr("종일 일정")
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                visible: !allDay.checked
                ColumnLayout {
                    Layout.fillWidth: true
                    MallowLabel { theme: panel.theme; text: qsTr("시작 (HH:MM)") }
                    MallowField {
                        id: startField
                        theme: panel.theme
                        objectName: "calendarStart"
                        Accessible.name: qsTr("시작 시각")
                        maximumLength: 5
                        Layout.fillWidth: true
                    }
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    MallowLabel { theme: panel.theme; text: qsTr("종료 (HH:MM)") }
                    MallowField {
                        id: endField
                        theme: panel.theme
                        objectName: "calendarEnd"
                        Accessible.name: qsTr("종료 시각")
                        maximumLength: 5
                        Layout.fillWidth: true
                    }
                }
            }
            MallowLabel {
                theme: panel.theme
                text: qsTr("설명 (최대 2000자)")
                Layout.fillWidth: true
            }
            MallowTextArea {
                id: detailsField
                theme: panel.theme
                objectName: "calendarDetails"
                Accessible.name: qsTr("일정 설명")
                Layout.fillWidth: true
                Layout.preferredHeight: 100
            }
            MallowLabel {
                theme: panel.theme
                objectName: "calendarEditStatus"
                Layout.fillWidth: true
                visible: text.length > 0
                textFormat: Text.PlainText
                text: panel.statusText
            }
            MallowButton {
                theme: panel.theme
                objectName: "calendarAskDelete"
                text: qsTr("일정 삭제…")
                visible: !!panel.eventId && !panel.deleteArmed
                enabled: !panel.composing
                Layout.fillWidth: true
                onClicked: panel.deleteArmed = true
            }
            MallowLabel {
                theme: panel.theme
                Layout.fillWidth: true
                visible: panel.deleteArmed
                text: qsTr("이 일정을 영구 삭제하시겠습니까? 복원할 수 없습니다.")
            }
            RowLayout {
                visible: panel.deleteArmed
                Layout.fillWidth: true
                MallowButton {
                    theme: panel.theme
                    text: qsTr("유지")
                    Layout.fillWidth: true
                    onClicked: panel.deleteArmed = false
                }
                MallowButton {
                    theme: panel.theme
                    objectName: "calendarConfirmDelete"
                    text: qsTr("삭제 확인")
                    enabled: !panel.composing
                    Layout.fillWidth: true
                    onClicked: panel.remove()
                }
            }
        }
    }
    footer: RowLayout {
        MallowButton {
            theme: panel.theme
            text: qsTr("취소")
            objectName: "calendarCancel"
            enabled: !panel.composing
            Layout.fillWidth: true
            onClicked: panel.close()
        }
        MallowButton {
            theme: panel.theme
            text: qsTr("저장")
            objectName: "calendarSave"
            primary: true
            enabled: !panel.composing && !panel.deleteArmed
            Layout.fillWidth: true
            onClicked: panel.save()
        }
    }
}
