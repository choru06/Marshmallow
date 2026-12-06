pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "SettingsSchema.js" as SettingsSchema

ColumnLayout {
    id: settings
    required property var theme
    readonly property var options: theme.editingOptions
    // What this page sets, at the values a fresh settings file starts with.
    readonly property var islandKeys: ["islandEnabled", "islandSize", "islandTopMargin", "islandShowTimer",
        "islandShowMedia", "islandShowVolume", "islandShowNotices", "islandWidth", "islandAutoCollapseSeconds",
        "mediaArtworkMode", "mediaSeekStep"]
    readonly property var islandDefaults: {
        const fresh = SettingsSchema.normalize({});
        const values = {};
        islandKeys.forEach(key => values[key] = fresh[key]);
        return values;
    }
    readonly property bool atDefaults: islandKeys.every(key => SettingsSchema.sameValue(options[key], islandDefaults[key]))
    // There is no undo here, so the reset asks for a second tap. Any other
    // change or leaving the page withdraws the question.
    property bool confirmReset: false
    onOptionsChanged: confirmReset = false
    onVisibleChanged: confirmReset = false
    function resetIsland() {
        if (atDefaults) return false;
        if (!confirmReset) {
            confirmReset = true;
            return false;
        }
        confirmReset = false;
        return theme.setOptions(islandDefaults);
    }
    spacing: 16
    Group {
        theme: settings.theme
        ListRow {
            objectName: "islandEnabledToggle"
            theme: settings.theme
            text: "진행 중인 일"
            note: "위쪽 가운데에 표시"
            Accessible.description: "타이머·음악·기기 상태를 위쪽 가운데에 모읍니다"
            toggle: true
            current: settings.options.islandEnabled
            divider: false
            onClicked: settings.theme.toggleOption("islandEnabled")
        }
    }
    Repeater {
        model: [
            { key: "islandSize", title: "크기", choices: [["compact", "작게"], ["standard", "보통"], ["large", "크게"]] },
            { key: "islandTopMargin", title: "상단 여백", choices: [["tight", "바짝"], ["standard", "보통"], ["relaxed", "여유"]] }
        ]
        // Narrow or portrait, the label sits above its choices so neither is squeezed.
        GridLayout {
            required property var modelData
            id: settingRow
            objectName: modelData.key + "Row"
            Layout.fillWidth: true
            columns: width < 360 ? 1 : 2
            columnSpacing: 8
            rowSpacing: 6
            enabled: settings.options.islandEnabled
            Text {
                objectName: settingRow.modelData.key + "Label"
                Layout.preferredWidth: settingRow.columns > 1 ? 80 : -1
                Layout.fillWidth: settingRow.columns === 1
                text: settingRow.modelData.title
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: settings.theme.ink
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.control
            }
            Segmented {
                objectName: settingRow.modelData.key + "Choice"
                Layout.fillWidth: true
                theme: settings.theme
                label: settingRow.modelData.title
                current: settings.options[settingRow.modelData.key] || "standard"
                options: settingRow.modelData.choices
                onChosen: value => settings.theme.setOption(settingRow.modelData.key, value)
            }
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
                visible: settings.options.islandAutoCollapseSeconds === 0
                text: "0초 = 직접 접기"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.caption + 1
                color: settings.theme.secondary
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 10
        Text {
            text: "음악"
            font.family: settings.theme.fontFamily
            font.variableAxes: settings.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: settings.theme.typeScale.control
            color: settings.theme.ink
        }
        Segmented {
            objectName: "mediaArtworkModeChoice"
            Layout.fillWidth: true
            theme: settings.theme
            label: "앨범 표지 표시"
            current: settings.options.mediaArtworkMode
            options: [["off", "표지 끄기"], ["local", "기기 표지만"], ["all", "온라인 포함"]]
            onChosen: value => settings.theme.setOption("mediaArtworkMode", value)
        }
        Text {
            Layout.fillWidth: true
            objectName: "mediaArtworkNote"
            visible: settings.options.mediaArtworkMode === "all"
            text: "표지를 온라인에서 받아옵니다"
            wrapMode: Text.Wrap
            font.family: settings.theme.fontFamily
            font.variableAxes: settings.theme.fontAxes(Font.Normal)
            font.pixelSize: settings.theme.typeScale.caption + 1
            color: settings.theme.secondary
        }
        Group {
            theme: settings.theme
            AdjustRow {
                theme: settings.theme
                title: "건너뛰기"
                keyName: "mediaSeekStep"
                value: settings.options.mediaSeekStep
                minimum: 5
                maximum: 60
                increment: 5
                unit: "초"
                divider: false
                onSettled: amount => settings.theme.setOption("mediaSeekStep", amount)
            }
        }
    }
    TouchButton {
        objectName: "resetIslandSettings"
        theme: settings.theme
        Layout.fillWidth: true
        plain: !settings.confirmReset
        strong: settings.confirmReset
        text: settings.confirmReset ? "기본값으로 되돌리기 확인" : "기본값으로 되돌리기"
        label: settings.confirmReset ? "진행 중인 일과 음악 설정을 기본값으로 되돌리기 확인"
            : "진행 중인 일과 음악 설정을 기본값으로 되돌리기"
        Accessible.description: "크기, 여백, 표시할 항목, 너비, 자동 접기와 음악 표지·건너뛰기를 처음 값으로 바꿉니다."
        enabled: !settings.atDefaults
        onClicked: settings.resetIsland()
    }
}
