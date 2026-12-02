pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "../../companion-shell" as Shell
import "../../companion-shell/ThemeCatalog.js" as Catalog

// Actual shell renderers, using example content without compositor blur.
Rectangle {
    id: showcase
    property bool night: false
    property string mode: "effects"
    width: 1080
    height: 1020
    color: config.paper
    readonly property var inheritRoles: ({panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"})
    Shell.Config {
        id: config
        Component.onCompleted: applyOptions(normalized(Object.assign({}, Catalog.recipe("moon-pearl"), {
            appearanceMode: showcase.night ? "dark" : "light", animationsEnabled: false,
            reducedMotion: true, fontChoice: "rounded"
        })))
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 32
        spacing: 16
        Text {
            text: "MARSHMALLOW  /  LITTLE JOYS LAB"
            color: config.berry
            font.family: config.fontFamily
            font.pixelSize: 13
            font.letterSpacing: 1.3
        }
        Text {
            text: "반짝임도, 촉감도, 내 마음대로"
            color: config.ink
            font.family: config.fontFamily
            font.variableAxes: config.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 34
        }
        Text {
            text: "좋아하는 재질 위에 효과를 두 겹까지. 빛과 무늬는 가장자리에 살짝 얹어요."
            color: config.secondary
            font.family: config.fontFamily
            font.pixelSize: 15
        }
        GridLayout {
            Layout.fillWidth: true
            columns: 3
            columnSpacing: 18
            rowSpacing: 20
            Repeater {
                model: Catalog.effects
                ColumnLayout {
                    id: effectTile
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    spacing: 8
                    Shell.ThemePreview {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 176
                        theme: config
                        values: Object.assign({}, config.editingOptions, {
                            material: "milk", surfaceMaterials: showcase.inheritRoles,
                            decoration: "none", effectLayers: [effectTile.modelData.id], effectStrength: 100
                        })
                    }
                    Text {
                        text: effectTile.modelData.name
                        color: config.ink
                        font.family: config.fontFamily
                        font.variableAxes: config.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: 18
                    }
                    Text {
                        Layout.fillWidth: true
                        text: effectTile.modelData.note
                        color: config.secondary
                        font.family: config.fontFamily
                        font.pixelSize: 13
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
        Text {
            Layout.topMargin: 10
            text: "한 화면, 네 가지 촉감"
            color: config.ink
            font.family: config.fontFamily
            font.variableAxes: config.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 25
        }
        Text {
            text: "패널은 푸딩 · 독은 유리 · 위젯은 뜨개 · 버튼은 젤리  +  프리즘과 금박"
            color: config.secondary
            font.family: config.fontFamily
            font.pixelSize: 15
        }
        Shell.ThemePreview {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 220
            theme: config
            values: Object.assign({}, config.editingOptions, {
                surfaceMaterials: {panel: "pudding", dock: "glass", widget: "knit", control: "jelly"},
                decoration: "bows", effectLayers: ["prism", "foil"], effectStrength: 80
            })
        }
        Text {
            text: "Qt Quick 실제 컴포넌트 · 예시 데이터 · " + (showcase.night ? "밤 모드" : "밝은 모드") + " · 배경 흐림 없는 렌더링"
            color: config.secondary
            font.family: config.fontFamily
            font.pixelSize: 12
        }
    }
}
