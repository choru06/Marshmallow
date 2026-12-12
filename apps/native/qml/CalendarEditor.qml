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
    readonly property var repeatKeys: ["none", "daily", "weekly", "monthly"]
    readonly property var repeatLabels: [qsTr("없음"), qsTr("매일"), qsTr("매주"), qsTr("매월")]
    property int repeatIndex: 0
    property bool editingSeries: false
    readonly property bool composing: titleField.inputMethodComposing || dayField.inputMethodComposing
        || startField.inputMethodComposing || endField.inputMethodComposing || detailsField.inputMethodComposing
        || endDayField.inputMethodComposing || untilField.inputMethodComposing
    readonly property string draftError: !visible || composing || deleteArmed ? ""
        : host.validateEventDraft(dayField.text.trim(), titleField.text, allDay.checked,
            startField.text.trim(), endField.text.trim(), detailsField.text,
            allDay.checked && repeatIndex === 0 ? endDayField.text.trim() : "",
            repeatKeys[repeatIndex], repeatIndex ? untilField.text.trim() : "")
    readonly property bool canSave: visible && !composing && !deleteArmed && !draftError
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

    // Distinguish a newly opened edit session even if all fields match.
    property int draftGeneration: 0
    property string initialDraft: ""
    readonly property string currentDraft: JSON.stringify([eventId, titleField.text,
        dayField.text, allDay.checked, startField.text, endField.text, detailsField.text,
        repeatIndex, endDayField.text, untilField.text])
    readonly property bool dirty: visible && (currentDraft !== initialDraft
        || (!eventId && !!titleField.text.trim()))
    function focusEditor() { titleField.forceActiveFocus() }

    function edit(event, day) {
        draftGeneration += 1
        eventId = event ? event.id : ""
        revision = event ? event.revision : 0
        titleField.text = event ? event.title : ""
        dayField.text = event ? event.day : day
        allDay.checked = event ? event.allDay : true
        startField.text = event && !event.allDay ? event.start : "09:00"
        endField.text = event && !event.allDay ? event.end : "10:00"
        detailsField.text = event ? event.details : ""
        repeatIndex = event ? Math.max(0, repeatKeys.indexOf(event.repeat)) : 0
        endDayField.text = event && event.endDay !== event.day ? event.endDay : ""
        untilField.text = event ? event.repeatUntil || "" : ""
        editingSeries = !!event && (event.repeat !== "none" || event.endDay !== event.day)
        statusText = ""
        deleteArmed = false
        initialDraft = currentDraft
        open()
    }
    function createFromDraft(draft) {
        const row = Object.assign({id:"", revision:0}, draft)
        edit(row, draft.day)
        editingSeries = false
    }
    function save() {
        if (!canSave) return
        const result = host.saveEventSeries(eventId, revision, dayField.text.trim(), titleField.text,
                                      allDay.checked, startField.text.trim(), endField.text.trim(), detailsField.text,
                                      allDay.checked && repeatIndex === 0 ? endDayField.text.trim() : "",
                                      repeatKeys[repeatIndex], repeatIndex ? untilField.text.trim() : "")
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
    onDraftErrorChanged: if (draftError) statusText = ""
    onClosed: {
        initialDraft = ""
        statusText = ""
        deleteArmed = false
        titleField.text = ""
        detailsField.text = ""
        endDayField.text = ""
        untilField.text = ""
        repeatIndex = 0
        editingSeries = false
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
                visible: panel.editingSeries
                Layout.fillWidth: true
                text: qsTr("원본 일정을 편집합니다. 저장·삭제는 모든 해당 날짜에 적용됩니다.")
            }
            MallowButton {
                theme: panel.theme
                objectName: "calendarRepeat"
                Layout.fillWidth: true
                text: qsTr("반복: %1").arg(panel.repeatLabels[panel.repeatIndex])
                Accessible.name: qsTr("반복 주기 변경: %1").arg(panel.repeatLabels[panel.repeatIndex])
                enabled: !panel.composing && !panel.deleteArmed
                onClicked: panel.repeatIndex = (panel.repeatIndex + 1) % panel.repeatKeys.length
            }
            MallowLabel {
                theme: panel.theme
                visible: allDay.checked && panel.repeatIndex === 0
                Layout.fillWidth: true
                text: qsTr("종료 날짜 · 비우면 당일 (YYYY-MM-DD)")
            }
            MallowField {
                id: endDayField
                theme: panel.theme
                objectName: "calendarEndDay"
                visible: allDay.checked && panel.repeatIndex === 0
                Accessible.name: qsTr("종일 일정 종료 날짜")
                maximumLength: 10
                Layout.fillWidth: true
            }
            MallowLabel {
                theme: panel.theme
                visible: panel.repeatIndex > 0
                Layout.fillWidth: true
                text: qsTr("반복 종료일 (포함, YYYY-MM-DD)")
            }
            MallowField {
                id: untilField
                theme: panel.theme
                objectName: "calendarRepeatUntil"
                visible: panel.repeatIndex > 0
                Accessible.name: qsTr("반복 종료일")
                maximumLength: 10
                Layout.fillWidth: true
            }
            MallowLabel {
                theme: panel.theme
                visible: panel.repeatIndex > 0 && endDayField.text.trim().length > 0
                Layout.fillWidth: true
                text: qsTr("반복 일정은 하루씩 발생합니다. 여러 날 일정의 종료 날짜는 적용하지 않습니다.")
            }
            MallowLabel {
                theme: panel.theme
                visible: panel.repeatIndex === 3
                Layout.fillWidth: true
                text: qsTr("해당 날짜가 없는 달은 건너뜁니다.")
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
        }
    }
    footer: ColumnLayout {
        spacing: 6
        MallowLabel {
            theme: panel.theme
            objectName: "calendarEditStatus"
            Layout.fillWidth: true
            visible: text.length > 0
            textFormat: Text.PlainText
            text: panel.deleteArmed ? (panel.editingSeries ? qsTr("모든 날짜의 일정을 영구 삭제합니다. 복원할 수 없습니다.") : qsTr("영구 삭제하시겠습니까? 복원할 수 없습니다."))
                : panel.draftError || panel.statusText
            Accessible.role: Accessible.AlertMessage
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: panel.theme
                text: panel.deleteArmed ? qsTr("유지") : qsTr("취소")
                objectName: "calendarCancel"
                enabled: !panel.composing
                Layout.fillWidth: true
                onClicked: {
                    if (panel.deleteArmed) panel.deleteArmed = false
                    else panel.close()
                }
            }
            MallowButton {
                theme: panel.theme
                objectName: panel.deleteArmed ? "calendarConfirmDelete" : "calendarAskDelete"
                text: panel.deleteArmed ? qsTr("삭제 확인") : qsTr("삭제…")
                visible: !!panel.eventId
                enabled: !panel.composing
                Layout.fillWidth: true
                onClicked: {
                    if (panel.deleteArmed) panel.remove()
                    else {
                        panel.statusText = ""
                        panel.deleteArmed = true
                    }
                }
            }
            MallowButton {
                theme: panel.theme
                text: qsTr("복제")
                visible: !!panel.eventId && !panel.deleteArmed
                enabled: !panel.composing
                Layout.fillWidth: true
                onClicked: { panel.eventId = ""; panel.revision = 0; panel.editingSeries = false; panel.statusText = qsTr("새 일정으로 저장합니다. 날짜를 확인하세요.") }
            }
            MallowButton {
                theme: panel.theme
                text: qsTr("저장")
                objectName: "calendarSave"
                primary: true
                visible: !panel.deleteArmed
                enabled: panel.canSave
                Layout.fillWidth: true
                onClicked: panel.save()
            }
        }
    }
}
