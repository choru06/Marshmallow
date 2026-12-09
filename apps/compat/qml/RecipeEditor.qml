import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: editor
    required property var host
    required property var theme
    readonly property var record: host.recipeEditor
    readonly property bool loaded: !!record.id
    readonly property int fpsValue: /^[0-9]{1,3}$/.test(fps.text) ? Number(fps.text) : -1
    readonly property bool validFps: !fps.inputMethodComposing && (fpsValue === 0 || (fpsValue >= 15 && fpsValue <= 240))
    readonly property bool dirty: loaded && (
        graphics.currentValue !== record.recipe.graphics
        || debug.currentValue !== record.recipe.debug
        || hud.currentValue !== record.recipe.hud
        || fpsValue !== record.recipe.dxvk_fps)
    spacing: 8

    function resetControls() {
        const current = host.recipeEditor
        const recipe = current.id ? current.recipe : {"graphics":"default", "debug":"default", "hud":"default", "dxvk_fps":0}
        graphics.currentIndex = graphics.indexOfValue(recipe.graphics)
        debug.currentIndex = debug.indexOfValue(recipe.debug)
        hud.currentIndex = hud.indexOfValue(recipe.hud)
        fps.text = String(recipe.dxvk_fps)
    }

    Connections {
        target: editor.host
        function onRecipeChanged() { editor.resetControls() }
    }
    Component.onCompleted: resetControls()

    MallowLabel {
        theme: editor.theme
        Layout.fillWidth: true
        text: qsTr("Wine 앱을 선택해 저장된 호환 설정을 조회하세요. 앱 실행이나 DLL 설치는 하지 않습니다.")
    }
    ListView {
        id: appList
        objectName: "compatRecipeAppList"
        Layout.fillWidth: true
        Layout.fillHeight: !editor.loaded
        Layout.preferredHeight: editor.loaded ? 100 : 160
        clip: true
        spacing: 6
        model: editor.host.wineApps
        reuseItems: true
        ScrollBar.vertical: ScrollBar {}
        delegate: MallowButton {
            required property var modelData
            theme: editor.theme
            width: appList.width - 12
            text: modelData.display_name
            primary: editor.record.id === modelData.id
            enabled: !editor.host.busy && !editor.dirty
            Accessible.name: text
            onClicked: editor.host.loadRecipe(modelData.id)
        }
        MallowLabel {
            anchors.centerIn: parent
            width: Math.max(0, parent.width - 16)
            theme: editor.theme
            visible: appList.count === 0
            text: qsTr("등록된 Wine 앱이 없습니다.")
            horizontalAlignment: Text.AlignHCenter
        }
    }
    ScrollView {
        Layout.fillWidth: true
        Layout.fillHeight: true
        visible: editor.loaded
        clip: true
        contentWidth: availableWidth
        ColumnLayout {
            width: parent.width
            spacing: 8
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                heading: true
                text: editor.record.name || ""
            }
            MallowLabel {
                theme: editor.theme
                text: qsTr("Direct3D 9~11 DLL 우선순위")
                Layout.fillWidth: true
            }
            ComboBox {
                id: graphics
                objectName: "compatRecipeGraphics"
                Layout.fillWidth: true
                enabled: editor.loaded && !editor.host.busy
                textRole: "label"
                valueRole: "value"
                model: [
                    {"label": qsTr("기본 (추가 override 없음)"), "value": "default"},
                    {"label": qsTr("Wine 내장 DLL만"), "value": "builtin"},
                    {"label": qsTr("외부 DLL 우선, 내장 대체"), "value": "native-first"}
                ]
                Accessible.name: qsTr("그래픽 DLL 우선순위")
            }
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                text: qsTr("Wine 디버그 출력")
            }
            ComboBox {
                id: debug
                objectName: "compatRecipeDebug"
                Layout.fillWidth: true
                enabled: editor.loaded && !editor.host.busy
                textRole: "label"
                valueRole: "value"
                model: [
                    {"label": qsTr("기본"), "value": "default"},
                    {"label": qsTr("디버그 출력 줄이기"), "value": "quiet"},
                    {"label": qsTr("DLL 로드 추적"), "value": "dll-load"}
                ]
                Accessible.name: qsTr("Wine 디버그 출력")
            }
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                text: qsTr("DXVK HUD")
            }
            ComboBox {
                id: hud
                objectName: "compatRecipeHud"
                Layout.fillWidth: true
                enabled: editor.loaded && !editor.host.busy
                textRole: "label"
                valueRole: "value"
                model: [
                    {"label": qsTr("기본"), "value": "default"},
                    {"label": qsTr("FPS"), "value": "fps"},
                    {"label": qsTr("GPU 정보와 FPS"), "value": "device-fps"}
                ]
                Accessible.name: qsTr("DXVK HUD")
            }
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                text: qsTr("DXVK FPS 제한 (0: 추가 제한 없음, 15~240)")
            }
            MallowField {
                id: fps
                objectName: "compatRecipeFps"
                theme: editor.theme
                Layout.fillWidth: true
                maximumLength: 3
                inputMethodHints: Qt.ImhDigitsOnly
                enabled: editor.loaded && !editor.host.busy
                Accessible.name: qsTr("DXVK FPS 제한")
            }
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                visible: !editor.validFps
                text: qsTr("0 또는 15~240을 입력하세요.")
            }
            MallowLabel {
                theme: editor.theme
                Layout.fillWidth: true
                text: qsTr("기본은 상속된 환경 값을 지우지 않습니다. 명시적 그래픽 override/FPS는 해당 환경 변수 전체를 교체합니다. DXVK 설치·실제 FPS 적용·배터리 절약은 확인하지 않습니다.")
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= Math.max(470, editor.theme.body * 28) ? 3 : 1
                MallowButton {
                    theme: editor.theme
                    Layout.fillWidth: true
                    text: qsTr("기본값 선택")
                    enabled: editor.loaded && !editor.host.busy
                    onClicked: {
                        graphics.currentIndex = 0
                        debug.currentIndex = 0
                        hud.currentIndex = 0
                        fps.text = "0"
                    }
                }
                MallowButton {
                    theme: editor.theme
                    Layout.fillWidth: true
                    text: qsTr("편집 취소")
                    enabled: editor.dirty && !editor.host.busy
                    onClicked: editor.resetControls()
                }
                MallowButton {
                    objectName: "compatRecipeSave"
                    theme: editor.theme
                    Layout.fillWidth: true
                    primary: true
                    text: qsTr("설정 저장 (실행 안 함)")
                    enabled: editor.dirty && editor.validFps && !editor.host.busy
                    onClicked: editor.host.saveRecipe(editor.record.id, editor.record.revision,
                        graphics.currentValue, debug.currentValue, hud.currentValue, editor.fpsValue)
                }
            }
        }
    }
}
