import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 사진")
    width: 1080
    height: 760
    property bool showTools: false
    property bool compare: false
    property bool cropMode: false
    property real zoom: 1.0
    property var pendingAction: null
    readonly property bool modalActive: folderDialog.visible || openDialog.visible
        || saveDialog.visible || discardDialog.visible
    readonly property bool shortcutReady: !host.busy && !modalActive
    readonly property var entries: host.photos
    readonly property bool browsing: entries.length > 1
    readonly property bool loading: host.busy
    property Item lastPhotoControl: null
    minimumHeight: 600

    function focusWithin(container) {
        for (let item = activeFocusItem; item; item = item.parent)
            if (item === container) return true
        return false
    }

    // Busy disables the current button before its replacement is known.
    // Keep a stable list reference, never a delegate from the old collection.
    onActiveFocusItemChanged: {
        if (!modalActive && !loading && activeFocusItem && activeFocusItem.activeFocusOnTab)
            lastPhotoControl = focusWithin(strip) ? strip : activeFocusItem
    }
    onLoadingChanged: if (!loading) Qt.callLater(settlePhotoFocus)
    function settlePhotoFocus() {
        if (modalActive || loading || !active || !lastPhotoControl) return
        if (activeFocusItem && activeFocusItem.activeFocusOnTab
                && activeFocusItem.enabled && activeFocusItem.visible) return
        const target = lastPhotoControl.visible && lastPhotoControl.enabled ? lastPhotoControl
            : host.ready ? fitButton : host.canRetry ? retryButton : openButton
        target.forceActiveFocus(Qt.TabFocusReason)
    }

    // The anchor is a point in viewport coordinates, not image pixels.
    // With PreserveAspectFit, the entire painted image scales uniformly.
    function zoomOffset(offset, extent, oldZoom, nextZoom, point) {
        if (![offset, extent, oldZoom, nextZoom].every(Number.isFinite)
                || extent <= 0 || oldZoom <= 0 || nextZoom < 1) return 0
        const at = Number.isFinite(point) ? Math.max(0, Math.min(extent, point)) : extent/2
        const anchor = (offset + at)/oldZoom
        return Math.max(0, Math.min(extent*(nextZoom-1), anchor*nextZoom-at))
    }
    function setInspectionZoom(value, pointX = NaN, pointY = NaN) {
        if (!host.ready || host.busy || cropMode || !Number.isFinite(value)) return false
        const next = Math.max(1, Math.min(3, value))
        if (next === zoom || photoCanvas.width <= 0 || photoCanvas.height <= 0) return false
        photoCanvas.cancelFlick()
        const x = zoomOffset(photoCanvas.contentX, photoCanvas.width, zoom, next, pointX)
        const y = zoomOffset(photoCanvas.contentY, photoCanvas.height, zoom, next, pointY)
        zoom = next
        photoCanvas.contentX = x
        photoCanvas.contentY = y
        return true
    }
    function wheelInspectionZoom(angle, pixels, x, y) {
        // Prefer a real pixel delta, never sum it with the angle delta.
        // 120 angle units = one notch; pixel input remains fractional.
        const steps = Number.isFinite(pixels) && pixels !== 0 ? pixels/120 : angle/120
        if (!Number.isFinite(steps) || steps === 0 || !Number.isFinite(x) || !Number.isFinite(y))
            return false
        return setInspectionZoom(zoom * Math.pow(1.25, Math.max(-8, Math.min(8, steps))), x, y)
    }
    function navigate(action) {
        if (host.busy || discardDialog.visible) return
        host.endBrightness()
        if (host.busy || discardDialog.visible) return
        if (!host.dirty) { cropMode = false; action(); return }
        // Do not exit the editing tool until navigation is confirmed.
        pendingAction = { action: action, original: host.originalUrl, preview: host.previewUrl }
        discardDialog.open()
    }
    function navigateToIndex(target) {
        navigate(() => host.select(target))
    }
    function navigationCurrent(pending = pendingAction) {
        return !!pending && !host.busy && host.dirty
            && pending.original === host.originalUrl && pending.preview === host.previewUrl
    }
    function confirmNavigation() {
        const pending = pendingAction
        pendingAction = null
        if (!navigationCurrent(pending)) return
        cropMode = false
        host.discardEdits()
        // Discard emits synchronous signals; do not run the old intent if
        // a different photo or another edit took ownership in the meantime.
        if (!host.busy && !host.dirty && pending.original === host.originalUrl)
            pending.action()
    }
    Connections {
        target: root.host
        function onSelectionChanged() { root.compare = false; root.cropMode = false; root.zoom = 1.0 }
    }
    readonly property bool wide: width >= 780
    onShowToolsChanged: if (!showTools) {
        cropMode = false
        if (focusWithin(tools) && !modalActive && editButton.visible)
            editButton.forceActiveFocus(Qt.TabFocusReason)
    }

    FolderDialog {
        id: folderDialog
        title: qsTr("사진 폴더 열기")
        onAccepted: {
            const folder = selectedFolder
            root.navigate(() => root.host.openFolder(folder))
        }
    }
    FileDialog {
        id: openDialog
        title: qsTr("사진 열기")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("사진 (*.png *.jpg *.jpeg *.webp *.bmp)")]
        onAccepted: {
            const file = selectedFile
            root.navigate(() => root.host.openFile(file))
        }
    }
    FileDialog {
        id: saveDialog
        title: qsTr("복사본 저장")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("PNG 이미지 (*.png)")]
        defaultSuffix: "png"
        onAccepted: { root.compare = false; root.host.saveCopy(selectedFile) }
    }
    MallowConfirmDialog {
        id: discardDialog
        objectName: "photoDiscardDialog"
        theme: root.theme
        width: Math.min(root.width - 24, 440)
        title: qsTr("미저장 편집")
        message: root.pendingAction && !root.navigationCurrent()
            ? qsTr("사진 또는 편집이 변경되었습니다. 취소하고 다시 선택하세요.")
            : qsTr("저장하지 않은 편집을 취소하고 이동할까요?")
        confirmationText: qsTr("편집 취소")
        cancelText: qsTr("계속 편집")
        confirmationEnabled: root.navigationCurrent()
        onAccepted: root.confirmNavigation()
        onRejected: root.pendingAction = null
    }
    onClosing: event => {
        if (host.busy || host.dirty) {
            event.accepted = false
            if (!root.modalActive && !host.busy)
                root.navigate(function() { root.close() })
        }
    }

    Shortcut {
        sequences: [StandardKey.Open]
        enabled: root.shortcutReady
        onActivated: openDialog.open()
    }
    Shortcut {
        sequence: "Ctrl+Shift+O"
        enabled: root.shortcutReady
        onActivated: folderDialog.open()
    }
    Shortcut {
        sequences: [StandardKey.Undo]
        enabled: root.shortcutReady && root.host.canUndo
        onActivated: { root.compare = false; root.cropMode = false; root.host.undo() }
    }
    Shortcut {
        sequences: [StandardKey.Redo]
        enabled: root.shortcutReady && root.host.canRedo
        onActivated: { root.compare = false; root.cropMode = false; root.host.redo() }
    }
    Shortcut {
        sequences: [StandardKey.SaveAs]
        enabled: root.shortcutReady && root.host.ready
        onActivated: saveDialog.open()
    }
    Shortcut {
        sequence: "Left"
        enabled: root.shortcutReady && root.browsing && root.host.index > 0 && !tools.visible
        onActivated: root.navigateToIndex(root.host.index - 1)
    }
    Shortcut {
        sequence: "Right"
        enabled: root.shortcutReady && root.browsing && root.host.index + 1 < root.entries.length && !tools.visible
        onActivated: root.navigateToIndex(root.host.index + 1)
    }

    Shortcut {
        sequence: "Ctrl++"
        enabled: root.shortcutReady && root.host.ready && !root.cropMode
        onActivated: root.setInspectionZoom(root.zoom + 0.5)
    }
    Shortcut {
        sequence: "Ctrl+-"
        enabled: root.shortcutReady && root.host.ready && !root.cropMode
        onActivated: root.setInspectionZoom(root.zoom - 0.5)
    }
    Shortcut {
        sequence: "Ctrl+0"
        enabled: root.shortcutReady && root.host.ready && !root.cropMode
        onActivated: root.setInspectionZoom(1)
    }

    Shortcut {
        sequence: "Escape"
        enabled: !root.modalActive && (root.cropMode || root.compare)
        onActivated: {
            root.cropMode = false
            root.compare = false
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: root.theme.spacing[2]
        spacing: root.theme.spacing[1]

        RowLayout {
            Layout.fillWidth: true
            spacing: root.theme.spacing[0]
            MallowButton {
                id: openButton
                objectName: "photoOpenFile"
                horizontalPadding: root.theme.spacing[1]
                primary: !root.host.ready && !root.host.canRetry
                theme: root.theme
                text: qsTr("사진 열기")
                enabled: !root.host.busy
                onClicked: openDialog.open()
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "photoOpenFolder"
                theme: root.theme
                horizontalPadding: root.theme.spacing[1]
                Layout.fillWidth: !root.host.ready
                text: qsTr("폴더 열기")
                enabled: !root.host.busy
                onClicked: folderDialog.open()
            }
            MallowButton {
                id: editButton
                objectName: "photoEdit"
                theme: root.theme
                horizontalPadding: root.theme.spacing[1]
                visible: root.host.ready
                text: qsTr("편집")
                checkable: true
                checked: root.showTools
                enabled: root.host.ready
                onClicked: { root.showTools = checked; if (!checked) root.compare = false }
            }
        }

        GridLayout {
            columns: root.wide ? 2 : 1
            Layout.fillWidth: true
            Layout.fillHeight: true
            rowSpacing: root.theme.spacing[1]
            columnSpacing: root.theme.spacing[2]

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: root.theme.spacing[1]
                Rectangle {
                    objectName: "photoFrame"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: emptyState.visible
                        ? emptyState.implicitHeight + 2 * root.theme.spacing[2]
                        : 2 * (root.theme.target + root.theme.spacing[1])
                    color: root.theme.view
                    radius: root.theme.radius
                    clip: true

                    Flickable {
                        id: photoCanvas
                        objectName: "photoInspectionViewport"
                        anchors.fill: parent
                        anchors.margins: root.theme.spacing[1]
                        clip: true
                        visible: root.host.ready
                        contentWidth: width * root.zoom
                        contentHeight: height * root.zoom
                        interactive: root.zoom > 1 && !root.cropMode && !root.modalActive
                        boundsBehavior: Flickable.StopAtBounds
                        onContentWidthChanged: contentX = Math.max(0, (contentWidth - width) / 2)
                        onContentHeightChanged: contentY = Math.max(0, (contentHeight - height) / 2)

                        Image {
                            id: displayedPhoto
                            objectName: "photoCanvasImage"
                            width: photoCanvas.contentWidth
                            height: photoCanvas.contentHeight
                            source: root.compare ? root.host.originalUrl : root.host.previewUrl
                            fillMode: Image.PreserveAspectFit
                            cache: false
                            Accessible.name: root.host.filename
                            Accessible.role: Accessible.Graphic
                            MouseArea {
                                id: cropInput
                                objectName: "photoCropInput"
                                anchors.centerIn: parent
                                width: displayedPhoto.paintedWidth
                                height: displayedPhoto.paintedHeight
                                enabled: root.cropMode && root.host.ready && root.shortcutReady
                                visible: enabled
                                preventStealing: true
                                cursorShape: Qt.CrossCursor
                                property real startX: 0
                                property real startY: 0
                                property real endX: 0
                                property real endY: 0
                                property var contact: null

                                // The press belongs to one painted image and one
                                // scene-space coordinate system. Never reinterpret
                                // its pixel coordinates after reflow or replacement.
                                function ownsCrop() {
                                    if (!contact || !enabled || width !== contact.width
                                            || height !== contact.height || String(displayedPhoto.source) !== contact.source)
                                        return false
                                    const origin = mapToItem(null, 0, 0)
                                    return origin.x === contact.x && origin.y === contact.y
                                }
                                onPressed: mouse => {
                                    contact = null
                                    if (!enabled || width <= 0 || height <= 0
                                            || !Number.isFinite(mouse.x) || !Number.isFinite(mouse.y)) return
                                    const origin = mapToItem(null, 0, 0)
                                    contact = {width: width, height: height, x: origin.x, y: origin.y,
                                               source: String(displayedPhoto.source)}
                                    startX = endX = Math.max(0, Math.min(width, mouse.x))
                                    startY = endY = Math.max(0, Math.min(height, mouse.y))
                                }
                                onPositionChanged: mouse => {
                                    if (!ownsCrop()) { contact = null; return }
                                    endX = Math.max(0, Math.min(width, mouse.x))
                                    endY = Math.max(0, Math.min(height, mouse.y))
                                }
                                onReleased: mouse => {
                                    if (!ownsCrop() || !Number.isFinite(mouse.x) || !Number.isFinite(mouse.y)) {
                                        contact = null
                                        return
                                    }
                                    endX = Math.max(0, Math.min(width, mouse.x))
                                    endY = Math.max(0, Math.min(height, mouse.y))
                                    const left = Math.min(startX, endX) / width
                                    const top = Math.min(startY, endY) / height
                                    const w = Math.abs(endX - startX)
                                    const h = Math.abs(endY - startY)
                                    contact = null
                                    // Match both the existing eight-pixel gesture
                                    // threshold and the backend's 1% crop minimum.
                                    if (w >= 8 && h >= 8 && w / width >= .01 && h / height >= .01) {
                                        root.host.crop(left, top, w / width, h / height)
                                        root.cropMode = false
                                    }
                                }
                                onCanceled: contact = null
                                onWidthChanged: contact = null
                                onHeightChanged: contact = null
                                onXChanged: contact = null
                                onYChanged: contact = null
                                onEnabledChanged: if (!enabled) contact = null
                                Connections {
                                    target: displayedPhoto
                                    function onSourceChanged() { cropInput.contact = null }
                                }
                                Connections {
                                    target: root
                                    function onWidthChanged() { cropInput.contact = null }
                                    function onHeightChanged() { cropInput.contact = null }
                                }
                                Rectangle {
                                    id: selection
                                    visible: cropInput.pressed && !!cropInput.contact
                                    x: Math.min(cropInput.startX, cropInput.endX)
                                    y: Math.min(cropInput.startY, cropInput.endY)
                                    width: Math.abs(cropInput.endX - cropInput.startX)
                                    height: Math.abs(cropInput.endY - cropInput.startY)
                                    color: "#33FFFFFF"
                                    border.color: "white"
                                    border.width: 2
                                }
                            }
                        }
                    }
                    // A sibling overlay keeps wheel coordinates in the viewport
                    // rather than the translated Flickable content item.
                    Item {
                        anchors.fill: photoCanvas
                        visible: photoCanvas.visible
                        WheelHandler {
                            id: inspectionWheel
                            target: null
                            acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                            acceptedModifiers: Qt.ControlModifier
                            enabled: root.shortcutReady && root.host.ready && !root.cropMode
                            onWheel: event => {
                                root.wheelInspectionZoom(event.angleDelta.y, event.pixelDelta.y,
                                                         point.position.x, point.position.y)
                                // Ctrl+wheel belongs to zoom, including at the limits.
                                event.accepted = true
                            }
                        }
                    }
                    ColumnLayout {
                        id: emptyState
                        anchors.centerIn: parent
                        width: Math.max(0, parent.width - 2 * root.theme.spacing[2])
                        spacing: root.theme.spacing[1]
                        visible: !root.host.ready
                        MallowLabel {
                            objectName: "photoEmptyStatus"
                            theme: root.theme
                            Layout.fillWidth: true
                            horizontalAlignment: Text.AlignHCenter
                            text: root.host.status
                        }
                        MallowButton {
                            id: retryButton
                            objectName: "photoRetry"
                            theme: root.theme
                            primary: true
                            Layout.alignment: Qt.AlignHCenter
                            Layout.maximumWidth: emptyState.width
                            text: qsTr("다시 열기")
                            Accessible.description: root.host.status
                            visible: root.host.canRetry
                            enabled: root.shortcutReady && visible
                            onClicked: root.host.retryOpen()
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: root.browsing
                    MallowButton {
                        theme: root.theme
                        text: qsTr("이전")
                        objectName: "photoPrevious"
                        enabled: !root.host.busy && root.host.index > 0
                        onClicked: root.navigateToIndex(root.host.index - 1)
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        text: root.host.index < 0 ? "—" : (root.host.index + 1) + " / " + root.entries.length
                        horizontalAlignment: Text.AlignHCenter
                    }
                    MallowButton {
                        theme: root.theme
                        text: qsTr("다음")
                        objectName: "photoNext"
                        enabled: !root.host.busy && root.host.index + 1 < root.entries.length
                        onClicked: root.navigateToIndex(root.host.index + 1)
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: root.host.ready
                    MallowButton {
                        theme: root.theme
                        text: "−"
                        Accessible.name: qsTr("축소 (Ctrl+-)")
                        enabled: root.host.ready && !root.host.busy && root.zoom > 1 && !root.cropMode
                        objectName: "photoZoomOut"
                        onClicked: root.setInspectionZoom(root.zoom - 0.5)
                    }
                    MallowButton {
                        id: fitButton
                        theme: root.theme
                        text: root.zoom === 1 ? qsTr("화면 맞춤") : Math.round(root.zoom * 100) + "%"
                        Layout.fillWidth: true
                        Accessible.name: qsTr("화면 맞춤 (Ctrl+0)")
                        Accessible.description: qsTr("Ctrl+휠로 포인터 위치를 중심으로 확대 축소")
                        enabled: root.host.ready && !root.host.busy && !root.cropMode
                        objectName: "photoZoomFit"
                        onClicked: root.setInspectionZoom(1)
                    }
                    MallowButton {
                        theme: root.theme
                        text: "+"
                        Accessible.name: qsTr("확대 (Ctrl++)")
                        enabled: root.host.ready && !root.host.busy && root.zoom < 3 && !root.cropMode
                        objectName: "photoZoomIn"
                        onClicked: root.setInspectionZoom(root.zoom + 0.5)
                    }
                }

                FontMetrics {
                    id: captionMetrics
                    font.family: root.theme.fontFamily
                    font.pixelSize: root.theme.caption
                }
                ListView {
                    id: strip
                    objectName: "photoStrip"
                    visible: root.browsing
                    Layout.fillWidth: true
                    // Reserve a full thumbnail target, measured caption and
                    // the delegate's padding. Do not decode a lone thumbnail.
                    Layout.preferredHeight: root.theme.target + Math.ceil(captionMetrics.height)
                        + 3 * root.theme.spacing[0]
                    orientation: ListView.Horizontal
                    spacing: root.theme.spacing[1]
                    clip: true
                    model: root.browsing ? root.entries : null
                    currentIndex: root.host.index
                    onCurrentIndexChanged: if (currentIndex >= 0 && currentIndex < count) positionViewAtIndex(currentIndex, ListView.Contain)
                    onCountChanged: if (root.host.index >= 0 && root.host.index < count) positionViewAtIndex(root.host.index, ListView.Contain)
                    delegate: MallowButton {
                        id: thumbnail
                        required property int index
                        required property var modelData
                        theme: root.theme
                        width: 2 * (root.theme.target + root.theme.spacing[1])
                        height: strip.height
                        padding: root.theme.spacing[0]
                        text: modelData.name
                        Accessible.name: modelData.name
                        checked: index === root.host.index
                        enabled: !root.host.busy
                        contentItem: ColumnLayout {
                            spacing: root.theme.spacing[0]
                            Image {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                source: modelData.thumb
                                asynchronous: true
                                fillMode: Image.PreserveAspectFit
                            }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.name
                                textFormat: Text.PlainText
                                font.pixelSize: root.theme.caption
                                color: thumbnail.contentInk
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                            }
                        }
                        onClicked: {
                            if (index !== root.host.index || !root.host.ready) {
                                const target = index
                                root.navigate(function() { root.host.select(target) })
                            }
                        }
                    }
                }
            }

            PhotosTools {
                id: tools
                theme: root.theme
                host: root.host
                compare: root.compare
                cropMode: root.cropMode
                onCropRequested: {
                    root.compare = false
                    root.zoom = 1
                    root.cropMode = !root.cropMode
                }
                onCompareRequested: { root.cropMode = false; root.compare = !root.compare }
                onEditingRequested: { root.cropMode = false; root.compare = false }
                onSaveRequested: { root.compare = false; saveDialog.open() }
                visible: root.showTools && root.host.ready
                Layout.fillWidth: !root.wide
                Layout.preferredWidth: root.wide ? 268 : -1
                readonly property real compactHeight: 3 * editButton.implicitHeight + 2 * root.theme.spacing[1]
                Layout.fillHeight: true
                Layout.minimumHeight: editButton.implicitHeight
                Layout.preferredHeight: root.wide ? -1 : compactHeight
                Layout.maximumHeight: root.wide ? Infinity : compactHeight
            }
        }

        MallowLabel {
            objectName: "photoMetadata"
            theme: root.theme
            visible: text.length > 0
            Layout.fillWidth: true
            maximumLineCount: 1
            elide: Text.ElideMiddle
            text: root.host.ready ? root.host.filename + " · " + root.host.dimensions
                : root.host.filename || root.host.folder
        }
        MallowLabel {
            objectName: "photoStatus"
            theme: root.theme
            visible: root.host.ready
            Layout.fillWidth: true
            maximumLineCount: 2
            elide: Text.ElideRight
            text: root.host.dirty && !root.host.busy ? qsTr("미저장 편집.") + " " + root.host.status : root.host.status
        }
    }
}
