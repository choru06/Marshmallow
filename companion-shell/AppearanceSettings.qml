pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: settings
    required property var theme
    property bool blurAvailable: false
    spacing: 8

    component Heading: Text {
        Layout.fillWidth: true
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.DemiBold)
        font.pixelSize: settings.theme.typeScale.body
        font.weight: Font.DemiBold
        color: settings.theme.ink
        Accessible.role: Accessible.Heading
    }
    component SettingToggle: Button {
        id: toggle
        required property bool current
        Layout.fillWidth: true
        implicitHeight: Math.max(52, contentItem.implicitHeight + 16)
        leftPadding: 10
        rightPadding: 10
        focusPolicy: Qt.StrongFocus
        opacity: enabled ? 1 : 0.48
        Accessible.name: text
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: current
        Accessible.onToggleAction: toggle.click()
        background: PressSurface {
            id: toggleSurface
            theme: settings.theme
            pressed: toggle.down
            hovered: toggle.hovered
            keyboardFocus: toggle.visualFocus
        }
        contentItem: Item {
            implicitHeight: toggleContents.implicitHeight
            transform: Translate { x: toggleSurface.contentOffsetX; y: toggleSurface.contentOffset }
            RowLayout {
                id: toggleContents
                anchors.fill: parent
                spacing: 10
                Text {
                    Layout.fillWidth: true
                    text: toggle.text
                    font.family: settings.theme.fontFamily
                    font.variableAxes: settings.theme.fontAxes(Font.Normal)
                    font.pixelSize: settings.theme.typeScale.body
                    color: settings.theme.ink
                    wrapMode: Text.Wrap
                }
                Rectangle {
                    objectName: toggle.objectName + "Track"
                    Layout.preferredWidth: 52
                    Layout.preferredHeight: 32
                    radius: Math.min(settings.theme.radius, height / 3)
                    color: toggle.current ? settings.theme.berry : settings.theme.secondary
                    Rectangle {
                        objectName: toggle.objectName + "Knob"
                        y: (parent.height - height) / 2
                        x: toggle.current ? parent.width - width - y : y
                        width: 22
                        height: width
                        radius: width / 2
                        color: settings.theme.isDark ? settings.theme.paper : "white"
                        Behavior on x {
                            enabled: settings.theme.motionEnabled
                            NumberAnimation { duration: settings.theme.duration(120); easing.type: Easing.OutCubic }
                        }
                    }
                }
            }
        }
    }
    component Adjustment: RowLayout {
        id: adjustment
        required property string title
        required property string keyName
        required property real value
        required property real minimum
        required property real maximum
        required property real increment
        required property string unit
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: adjustment.title
            color: settings.theme.ink
            font.family: settings.theme.fontFamily
            font.variableAxes: settings.theme.fontAxes(Font.Normal)
            font.pixelSize: settings.theme.typeScale.body
            wrapMode: Text.Wrap
        }
        Text {
            text: Number(adjustment.value.toFixed(2)) + adjustment.unit
            color: settings.theme.secondary
            font.family: settings.theme.fontFamily
            font.variableAxes: settings.theme.fontAxes(Font.Normal)
            font.pixelSize: settings.theme.typeScale.control
        }
        TouchButton {
            objectName: adjustment.keyName + "Less"
            theme: settings.theme
            text: "−"
            label: adjustment.title + " 낮추기"
            enabled: adjustment.value > adjustment.minimum
            onClicked: settings.theme.setOption(adjustment.keyName, Math.max(adjustment.minimum, adjustment.value - adjustment.increment))
        }
        TouchButton {
            objectName: adjustment.keyName + "More"
            theme: settings.theme
            text: "+"
            label: adjustment.title + " 높이기"
            enabled: adjustment.value < adjustment.maximum
            onClicked: settings.theme.setOption(adjustment.keyName, Math.min(adjustment.maximum, adjustment.value + adjustment.increment))
        }
    }

    Heading { text: "화면 모드" }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Repeater {
            model: [["system", "시스템"], ["light", "밝게"], ["dark", "어둡게"]]
            TouchButton {
                required property var modelData
                readonly property bool chosen: settings.theme.appearanceMode === modelData[0]
                objectName: "appearance_" + modelData[0]
                theme: settings.theme
                text: (chosen ? "✓ " : "") + modelData[1]
                label: modelData[1]
                accent: chosen
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: chosen
                onClicked: settings.theme.setOption("appearanceMode", modelData[0])
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: settings.theme.requestedDark && !settings.theme.isDark
        text: "어두운 색상 파일을 읽을 수 없어 밝은 색상을 사용합니다."
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Normal)
        font.pixelSize: settings.theme.typeScale.control
        color: settings.theme.secondary
        wrapMode: Text.Wrap
    }
    Heading { text: "색상"; Layout.topMargin: 8 }
    GridLayout {
        id: swatches
        Layout.fillWidth: true
        columns: width >= 348 ? 4 : 2
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: settings.theme.flavours
            Button {
                id: swatch
                required property string modelData
                readonly property var sample: settings.theme.palettes[modelData]
                readonly property bool chosen: settings.theme.flavour === modelData
                objectName: "colour" + modelData
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 52
                focusPolicy: Qt.StrongFocus
                Accessible.name: sample.name
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: chosen
                background: PressSurface {
                    id: swatchSurface
                    theme: settings.theme
                    pressed: swatch.down
                    hovered: swatch.hovered
                    selected: swatch.chosen
                    keyboardFocus: swatch.visualFocus
                    baseColor: swatch.sample.card
                }
                contentItem: Item {
                    implicitHeight: swatchContents.implicitHeight
                    transform: Translate { x: swatchSurface.contentOffsetX; y: swatchSurface.contentOffset }
                    RowLayout {
                        id: swatchContents
                        anchors.fill: parent
                        spacing: 4
                        Item { Layout.fillWidth: true }
                        Rectangle {
                            objectName: "dot" + swatch.modelData
                            Layout.preferredWidth: 15
                            Layout.preferredHeight: 15
                            radius: width / 2
                            color: swatch.chosen ? swatch.sample.berry : swatch.sample.tint
                            Text {
                                anchors.centerIn: parent
                                visible: swatch.chosen
                                text: "✓"
                                color: settings.theme.isDark ? settings.theme.paper : "white"
                                font.family: settings.theme.fontFamily
                                font.variableAxes: settings.theme.fontAxes(Font.Bold)
                                font.pixelSize: 12
                                font.weight: Font.Bold
                            }
                        }
                        Text {
                            text: swatch.sample.name
                            color: swatch.sample.ink
                            font.family: settings.theme.fontFamily
                            font.variableAxes: settings.theme.fontAxes(swatch.chosen ? Font.Bold : Font.Normal)
                            font.pixelSize: settings.theme.typeScale.control
                            font.weight: swatch.chosen ? Font.Bold : Font.Normal
                        }
                        Item { Layout.fillWidth: true }
                    }
                }
                onClicked: settings.theme.setOption("flavour", modelData)
            }
        }
    }
    SettingToggle {
        objectName: "styleAppsToggle"
        text: "지원 앱에도 테마 사용"
        current: settings.theme.styleApps
        onClicked: settings.theme.setOption("styleApps", !current)
    }

    Heading { text: "표면 재질"; Layout.topMargin: 8 }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Repeater {
            model: [["milk", "우유빛"], ["wallpaper", "배경빛"], ["translucent", "반투명"]]
            TouchButton {
                required property var modelData
                readonly property bool chosen: settings.theme.material === modelData[0]
                objectName: "material_" + modelData[0]
                theme: settings.theme
                text: (chosen ? "✓ " : "") + modelData[1]
                label: modelData[1]
                accent: chosen
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: chosen
                onClicked: settings.theme.setOption("material", modelData[0])
            }
        }
    }
    Adjustment {
        visible: settings.theme.material === "translucent"
        title: "불투명도"
        keyName: "opacityPercent"
        value: settings.theme.opacityPercent
        minimum: 82
        maximum: 96
        increment: 2
        unit: "%"
    }
    Text {
        Layout.fillWidth: true
        visible: settings.theme.material === "translucent" && !settings.blurAvailable
        text: "이 화면에서는 배경빛으로 표시합니다."
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Normal)
        font.pixelSize: settings.theme.typeScale.control
        color: settings.theme.secondary
        wrapMode: Text.Wrap
    }
    Heading { text: "움직임"; Layout.topMargin: 10 }
    SettingToggle {
        objectName: "animationsToggle"
        text: "애니메이션"
        current: settings.theme.animationsEnabled
        onClicked: settings.theme.setOption("animationsEnabled", !current)
    }
    SettingToggle {
        objectName: "reducedMotionToggle"
        text: "움직임 줄이기"
        enabled: settings.theme.animationsEnabled
        current: settings.theme.reducedMotion
        onClicked: settings.theme.setOption("reducedMotion", !current)
    }
    Adjustment { enabled: settings.theme.animationsEnabled; title: "속도"; keyName: "speed"; value: settings.theme.speed; minimum: 0.5; maximum: 2; increment: 0.25; unit: "배" }
    Adjustment { enabled: settings.theme.animationsEnabled && !settings.theme.reducedMotion; title: "눌림 강도"; keyName: "motionStrength"; value: settings.theme.motionStrength; minimum: 0; maximum: 2; increment: 0.25; unit: "배" }
    Adjustment { enabled: settings.theme.animationsEnabled && !settings.theme.reducedMotion; title: "이동 거리"; keyName: "motionDistance"; value: settings.theme.motionDistance; minimum: 0; maximum: 24; increment: 4; unit: " px" }
    Heading { text: "독"; Layout.topMargin: 10 }
    SettingToggle {
        objectName: "dockAutoHideToggle"
        text: "독 자동 숨기기"
        current: settings.theme.dockAutoHide
        onClicked: settings.theme.setOption("dockAutoHide", !current)
    }
    Heading { text: "화면 모서리"; Layout.topMargin: 10 }
    SettingToggle {
        objectName: "roundedEdgesToggle"
        text: "화면 모서리 둥글게"
        current: settings.theme.roundedEdges
        onClicked: settings.theme.setOption("roundedEdges", !current)
    }
    Adjustment { enabled: settings.theme.roundedEdges; title: "모서리 반경"; keyName: "edgeRadius"; value: settings.theme.edgeRadius; minimum: 0; maximum: 48; increment: 4; unit: " px" }

    Heading { text: "글꼴"; Layout.topMargin: 10 }
    GridLayout {
        id: fonts
        Layout.fillWidth: true
        columns: width >= 390 ? 3 : 1
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: [["rounded", "나눔스퀘어라운드"], ["suit", "SUIT"], ["system", "시스템 글꼴"]]
            TouchButton {
                required property var modelData
                readonly property bool chosen: settings.theme.fontChoice === modelData[0]
                objectName: modelData[0] + "Font"
                theme: settings.theme
                text: modelData[1]
                accent: chosen
                Layout.fillWidth: true
                Layout.preferredWidth: modelData[0] === "rounded" ? 156 : modelData[0] === "suit" ? 80 : 120
                Layout.minimumWidth: settings.theme.touchTarget
                Accessible.role: Accessible.RadioButton
                Accessible.checkable: true
                Accessible.checked: chosen
                onClicked: settings.theme.setOption("fontChoice", modelData[0])
            }
        }
    }
}
