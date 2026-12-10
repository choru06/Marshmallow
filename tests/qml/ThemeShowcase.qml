pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "../../companion-shell" as Shell
import "../../companion-shell/ThemeCatalog.js" as Catalog

// Real shell components with sample content, not a captured Plasma session.
Rectangle {
    id: showcase
    property bool night: false
    property string mode: "gallery"
    width: 1080
    height: 2250
    color: config.paper
    Shell.Config {
        id: config
        Component.onCompleted: {
            const seed = showcase.mode === "gallery" ? {} : Catalog.recipe("soda-glass");
            applyOptions(normalized(Object.assign({}, seed, {
                appearanceMode: showcase.night ? "dark" : "light", animationsEnabled: false,
                reducedMotion: true, fontChoice: "rounded"
            })));
        }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: showcase.width < 500 ? 16 : 32
        spacing: 12
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: showcase.mode === "colors" ? qsTr("색상") : qsTr("테마")
                color: config.ink
                font.family: config.fontFamily
                font.variableAxes: config.fontAxes(Font.DemiBold)
                font.weight: Font.DemiBold
                font.pixelSize: showcase.width < 500 ? 24 : 28
                Accessible.role: Accessible.Heading
            }
            Text {
                text: showcase.night ? qsTr("어두운 화면") : qsTr("밝은 화면")
                color: config.secondary
                font.family: config.fontFamily
                font.pixelSize: 13
            }
        }
        GridLayout {
            visible: showcase.mode === "gallery"
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: 3
            columnSpacing: 16
            rowSpacing: 14
            Repeater {
                model: Catalog.recipes
                ColumnLayout {
                    id: tile
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.preferredWidth: 1
                    spacing: 8
                    Shell.ThemePreview {
                        theme: config
                        values: Object.assign({}, config.editingOptions, tile.modelData.settings)
                        Layout.fillWidth: true
                        Layout.preferredHeight: 172
                    }
                    Text {
                        Layout.fillWidth: true
                        text: tile.modelData.name
                        color: config.ink
                        font.family: config.fontFamily
                        font.variableAxes: config.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: 18
                    }
                    Text {
                        Layout.fillWidth: true
                        text: tile.modelData.note
                        color: config.secondary
                        font.family: config.fontFamily
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
        Item {
            visible: showcase.mode !== "gallery"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Shell.FocusScrollView {
                id: viewport
                anchors.fill: parent
                Shell.ThemeStudio {
                    theme: config
                    width: viewport.availableWidth
                    mode: "mix"
                    colorComparisonOpen: showcase.mode === "colors"
                    blurAvailable: false
                }
            }
        }
        Text {
            Layout.fillWidth: true
            text: "Qt Quick 실제 컴포넌트 · 예시 데이터 · " + (showcase.night ? "밤 모드" : "밝은 모드") + " · 배경 흐림 없는 렌더링"
            color: config.secondary
            font.family: config.fontFamily
            font.pixelSize: showcase.width < 500 ? 10 : 12
            wrapMode: Text.Wrap
        }
    }
}
