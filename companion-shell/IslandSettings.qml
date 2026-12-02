pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts

ColumnLayout {
    id: settings
    required property var theme
    readonly property var options: theme.editingOptions
    spacing: 16
    Group {
        theme: settings.theme
        ListRow {
            objectName: "islandEnabledToggle"
            theme: settings.theme
            text: "다이나믹 아일랜드"
            note: "타이머·음악·기기 상태를 위쪽 가운데에 모읍니다"
            toggle: true
            current: settings.options.islandEnabled
            divider: false
            onClicked: settings.theme.toggleOption("islandEnabled")
        }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 620 ? 2 : 1
        columnSpacing: 28
        rowSpacing: 16
        enabled: settings.options.islandEnabled
        Group {
            theme: settings.theme
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            Repeater {
                model: [
                    {key: "islandShowTimer", name: "타이머와 집중"},
                    {key: "islandShowMedia", name: "음악 재생"},
                    {key: "islandShowVolume", name: "음량 변경"},
                    {key: "islandShowNotices", name: "충전과 상태 안내"}
                ]
                ListRow {
                    required property var modelData
                    required property int index
                    objectName: modelData.key + "Toggle"
                    theme: settings.theme
                    text: modelData.name
                    toggle: true
                    current: settings.options[modelData.key]
                    divider: index < 3
                    onClicked: settings.theme.toggleOption(modelData.key)
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 10
            Group {
                theme: settings.theme
                AdjustRow {
                    theme: settings.theme
                    title: "펼친 너비"
                    keyName: "islandWidth"
                    value: settings.options.islandWidth
                    minimum: 280
                    maximum: 480
                    increment: 20
                    unit: "px"
                    onSettled: amount => settings.theme.setOption("islandWidth", amount)
                }
                AdjustRow {
                    theme: settings.theme
                    title: "자동 접기"
                    keyName: "islandAutoCollapseSeconds"
                    value: settings.options.islandAutoCollapseSeconds
                    minimum: 0
                    maximum: 30
                    increment: 1
                    unit: "초"
                    divider: false
                    onSettled: amount => settings.theme.setOption("islandAutoCollapseSeconds", amount)
                }
            }
            Text {
                Layout.fillWidth: true
                text: settings.options.islandAutoCollapseSeconds === 0
                    ? "직접 접을 때까지 열린 상태를 유지합니다."
                    : "아무 조작이 없으면 " + settings.options.islandAutoCollapseSeconds + "초 뒤 접힙니다. 고정하면 계속 열어 둡니다."
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.caption + 1
                color: settings.theme.secondary
            }
            Text {
                Layout.fillWidth: true
                text: "아일랜드를 숨겨도 음악과 타이머는 계속 동작합니다."
                wrapMode: Text.Wrap
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.caption + 1
                color: settings.theme.secondary
            }
        }
    }
}
