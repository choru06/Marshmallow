import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

ColumnLayout {
    id: editor
    required property var theme
    required property var host
    required property var recipeInfo
    readonly property var recipe: (recipeInfo || ({})).recipe || ({})
    readonly property var graphicsValues: ["default", "builtin", "native-first"]
    readonly property var debugValues: ["default", "quiet", "dll-load"]
    readonly property var hudValues: ["default", "fps", "device-fps"]
    function reset() {
        if (!graphics || !debug || !hud || !fps)
            return
        const values = (recipeInfo || ({})).recipe || ({})
        graphics.currentIndex = Math.max(0, graphicsValues.indexOf(values.graphics || "default"))
        debug.currentIndex = Math.max(0, debugValues.indexOf(values.debug || "default"))
        hud.currentIndex = Math.max(0, hudValues.indexOf(values.hud || "default"))
        fps.value = values.dxvk_fps || 0
    }
    onRecipeInfoChanged: reset()
    Component.onCompleted: reset()
    MallowLabel {
        theme: editor.theme
        Layout.fillWidth: true
        heading: true
        text: qsTr("Wine 앱별 실행 설정")
    }
    MallowLabel {
        theme: editor.theme
        Layout.fillWidth: true
        text: qsTr("DLL 우선순위와 DXVK 표시 설정만 저장합니다. DXVK/VKD3D 또는 의존성 설치는 별도입니다.")
        wrapMode: Text.Wrap
    }
    MallowLabel {
        theme: editor.theme
        text: qsTr("그래픽 DLL 우선순위")
    }
    ComboBox {
        id: graphics
        objectName: "compatRecipeGraphics"
        Layout.fillWidth: true
        Layout.minimumHeight: editor.theme.target
        enabled: !editor.host.busy && !editor.host.running
        Accessible.name: qsTr("그래픽 DLL 우선순위")
        model: [qsTr("기본"), qsTr("Wine 내장 우선"), qsTr("네이티브 우선 (별도 DLL 필요)")]
    }
    MallowLabel {
        theme: editor.theme
        text: qsTr("Wine 디버그")
    }
    ComboBox {
        id: debug
        Layout.fillWidth: true
        Layout.minimumHeight: editor.theme.target
        enabled: !editor.host.busy && !editor.host.running
        Accessible.name: qsTr("Wine 디버그")
        model: [qsTr("기본"), qsTr("출력 최소화"), qsTr("DLL 로드 진단")]
    }
    MallowLabel {
        theme: editor.theme
        text: qsTr("DXVK HUD")
    }
    ComboBox {
        id: hud
        Layout.fillWidth: true
        Layout.minimumHeight: editor.theme.target
        enabled: !editor.host.busy && !editor.host.running
        Accessible.name: qsTr("DXVK HUD")
        model: [qsTr("기본"), qsTr("FPS"), qsTr("장치 및 FPS")]
    }
    MallowLabel {
        theme: editor.theme
        Layout.fillWidth: true
        text: qsTr("DXVK FPS 제한 (0 또는 15–240)")
        wrapMode: Text.Wrap
    }
    SpinBox {
        id: fps
        Layout.fillWidth: true
        Layout.minimumHeight: editor.theme.target
        enabled: !editor.host.busy && !editor.host.running
        from: 0
        to: 240
        editable: true
        Accessible.name: qsTr("DXVK FPS 제한")
    }
    RowLayout {
        Layout.fillWidth: true
        MallowButton {
            theme: editor.theme
            Layout.fillWidth: true
            enabled: !editor.host.busy && !editor.host.running
            text: qsTr("되돌리기")
            onClicked: editor.reset()
        }
        MallowButton {
            objectName: "compatRecipeSave"
            theme: editor.theme
            Layout.fillWidth: true
            enabled: !editor.host.busy && !editor.host.running && !!editor.recipeInfo.revision
                && !fps.inputMethodComposing && (fps.value === 0 || fps.value >= 15)
            text: qsTr("설정 저장")
            onClicked: editor.host.saveWineRecipe(editor.recipeInfo.id, editor.recipeInfo.revision,
                editor.graphicsValues[graphics.currentIndex], editor.debugValues[debug.currentIndex],
                editor.hudValues[hud.currentIndex], fps.value)
        }
    }
}
