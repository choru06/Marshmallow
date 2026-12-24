pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Templates as T
import Marshmallow.Kit 1.0

ScrollView {
    id: tools
    objectName: "photoTools"
    required property var theme
    required property var host
    required property bool compare
    required property bool cropMode
    signal cropRequested()
    signal compareRequested()
    signal editingRequested()
    signal saveRequested()
    clip: true
    contentWidth: availableWidth

    // Only follow the focused tool. A manual scroll owns the viewport
    // until focus moves again; never move a control under a pointer press.
    readonly property T.Control focusedTool: {
        const item = tools.Window.window?.activeFocusItem as T.Control
        for (let parentItem = item?.parent; parentItem; parentItem = parentItem.parent)
            if (parentItem === body) return item
        return null
    }
    property bool followFocus: false
    onFocusedToolChanged: {
        followFocus = !!focusedTool
        if (followFocus) Qt.callLater(revealFocus)
    }
    onAvailableWidthChanged: Qt.callLater(revealFocus)
    onAvailableHeightChanged: Qt.callLater(revealFocus)
    onContentHeightChanged: Qt.callLater(revealFocus)
    onVisibleChanged: if (visible) Qt.callLater(revealFocus)
    ScrollBar.vertical: ScrollBar {
        id: scrollBar
        onPressedChanged: if (pressed) tools.followFocus = false
    }
    Connections {
        target: tools.contentItem
        function onMovementStarted() { tools.followFocus = false }
    }

    function revealFocus() {
        const item = focusedTool
        const view = contentItem as Flickable
        if (!visible || !followFocus || !item || !item.visible || !item.enabled
                || !item.activeFocus || item.focusReason === Qt.MouseFocusReason
                || !view || view.dragging || scrollBar.pressed || view.height <= 0) return
        const top = item.mapToItem(view.contentItem, 0, 0).y
        const bottom = top + item.height
        // Keep the brightness readout with the slider when it fits.
        const caption = item === brightness ? brightnessLabel.mapToItem(view.contentItem, 0, 0).y : top
        const start = bottom - caption <= view.height ? caption : top
        const inset = Math.min(theme.spacing[0], Math.max(0, (view.height - (bottom - start)) / 2))
        const target = Math.min(start - inset, Math.max(view.contentY, bottom + inset - view.height))
        view.cancelFlick()
        view.contentY = Math.max(view.originY, Math.min(target, view.originY + view.contentHeight - view.height))
    }

    ColumnLayout {
        id: body
        width: Math.max(0, tools.availableWidth - scrollBar.implicitWidth)
        spacing: tools.theme.spacing[1]
        MallowLabel {
            theme: tools.theme
            heading: true
            text: qsTr("사진 편집")
            Layout.fillWidth: true
        }
        MallowButton {
            theme: tools.theme
            text: tools.compare ? qsTr("편집 보기") : qsTr("원본 보기")
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: tools.compareRequested()
        }
        RowLayout {
            Layout.fillWidth: true
            MallowButton {
                theme: tools.theme
                objectName: "photoUndo"
                text: qsTr("실행 취소")
                Layout.fillWidth: true
                enabled: tools.host.canUndo
                onClicked: { tools.editingRequested(); tools.host.undo() }
            }
            MallowButton {
                theme: tools.theme
                objectName: "photoRedo"
                text: qsTr("다시 실행")
                Layout.fillWidth: true
                enabled: tools.host.canRedo
                onClicked: { tools.editingRequested(); tools.host.redo() }
            }
        }
        MallowButton {
            theme: tools.theme
            objectName: "photoRotate"
            text: qsTr("90° 회전")
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: { tools.editingRequested(); tools.host.rotate() }
        }
        MallowButton {
            theme: tools.theme
            objectName: "photoFreeCrop"
            text: tools.cropMode ? qsTr("자르기 취소") : qsTr("자유 자르기")
            checkable: true
            checked: tools.cropMode
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: tools.cropRequested()
        }
        MallowLabel {
            theme: tools.theme
            text: qsTr("사진에서 남길 영역을 드래그하세요. Esc로 취소.")
            Layout.fillWidth: true
            visible: tools.cropMode
        }
        MallowLabel {
            theme: tools.theme
            text: qsTr("가운데 자르기")
            Layout.fillWidth: true
        }
        GridLayout {
            columns: 2
            Layout.fillWidth: true
            Repeater {
                model: [
                    { "label": qsTr("원본 비율"), "value": "original" },
                    { "label": "1:1", "value": "square" },
                    { "label": "4:3", "value": "4:3" },
                    { "label": "16:9", "value": "16:9" }
                ]
                delegate: MallowButton {
                    required property var modelData
                    theme: tools.theme
                    text: modelData.label
                    Layout.fillWidth: true
                    checked: tools.host.ratio === modelData.value
                    enabled: tools.host.ready && !tools.host.busy
                    onClicked: { tools.editingRequested(); tools.host.setRatio(modelData.value) }
                }
            }
        }
        MallowLabel {
            theme: tools.theme
            text: qsTr("자유 비율 · 회전해도 자른 영역은 유지됩니다.")
            Layout.fillWidth: true
            visible: tools.host.ready && tools.host.ratio === "custom"
            wrapMode: Text.Wrap
        }
        MallowLabel {
            id: brightnessLabel
            theme: tools.theme
            text: qsTr("밝기") + "  " + tools.host.brightness
            Layout.fillWidth: true
        }
        Slider {
            id: brightness
            Layout.fillWidth: true
            Layout.minimumHeight: tools.theme.target
            objectName: "photoBrightness"
            from: -100
            to: 100
            stepSize: 5
            value: tools.host.brightness
            enabled: tools.host.ready && !tools.host.busy
            Accessible.name: qsTr("밝기")
            onPressedChanged: {
                if (pressed) tools.host.beginBrightness()
                else tools.host.endBrightness()
            }
            onMoved: {
                tools.editingRequested()
                if (pressed) tools.host.previewBrightness(Math.round(value))
                else tools.host.setBrightness(Math.round(value))
            }
        }
        MallowButton {
            theme: tools.theme
            text: qsTr("원본으로 초기화")
            enabled: tools.host.ready && !tools.host.busy
            Layout.fillWidth: true
            onClicked: { tools.editingRequested(); tools.host.reset() }
        }
        MallowButton {
            theme: tools.theme
            objectName: "photoSaveCopy"
            text: qsTr("복사본 저장")
            primary: true
            Layout.fillWidth: true
            enabled: tools.host.ready && !tools.host.busy
            onClicked: tools.saveRequested()
        }
    }
}
