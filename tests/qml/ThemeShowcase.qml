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
        spacing: 14
        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    text: "MARSHMALLOW  /  THEME ATELIER"
                    color: config.berry
                    font.family: config.fontFamily
                    font.pixelSize: showcase.width < 500 ? 11 : 13
                    font.letterSpacing: 1.3
                }
                Text {
                    Layout.fillWidth: true
                    text: showcase.mode === "gallery" ? (showcase.night ? "밤에도 사랑스럽게" : "오늘은 어떤 촉감일까요?")
                        : showcase.mode === "colors" ? "내 색을 낮과 밤에 미리 봐요" : "나만의 테마를 섞어요"
                    color: config.ink
                    font.family: config.fontFamily
                    font.variableAxes: config.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: showcase.width < 500 ? 25 : 35
                    wrapMode: Text.Wrap
                }
                Text {
                    Layout.fillWidth: true
                    text: showcase.mode === "gallery" ? Catalog.recipes.length + "가지 테마 · " + Catalog.materials.length + "가지 재질 · " + Catalog.effects.length + "가지 효과를 내 마음대로"
                        : showcase.mode === "colors" ? "기본색 · 강조색만 · 강조+바탕 / 적용하기 전에 밝음·어두움 비교"
                        : "색상 + 재질 + 토핑 + 효과 두 겹 + 부분마다 다른 촉감"
                    color: config.secondary
                    font.family: config.fontFamily
                    font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }
            Shell.Mascot {
                visible: showcase.width > 500
                theme: config
                mood: "happy"
                Layout.alignment: Qt.AlignVCenter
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
        Shell.MaterialSurface {
            visible: showcase.mode !== "gallery"
            Layout.fillWidth: true
            Layout.fillHeight: true
            theme: config
            color: config.surfaceColor(false)
            Shell.FocusScrollView {
                id: viewport
                anchors.fill: parent
                anchors.margins: showcase.width < 500 ? 12 : 20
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
