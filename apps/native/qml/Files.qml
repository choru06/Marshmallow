import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 파일")
    width: 840
    height: 620
    readonly property bool gridMode: host.gridMode
    property bool restoringTab: false
    readonly property bool canChangeTabs: !host.busy && !host.previewBusy && !previewDialog.visible
        && !pathField.inputMethodComposing && !searchField.inputMethodComposing
    function revealTab(index) {
        const tab = tabRepeater.itemAt(index)
        if (!tab) return
        if (tab.x < tabsFlick.contentX)
            tabsFlick.contentX = tab.x
        else if (tab.x + tab.width > tabsFlick.contentX + tabsFlick.width)
            tabsFlick.contentX = Math.max(0, tab.x + tab.width - tabsFlick.width)
    }
    function cycleTab(step) {
        const count = host.tabs.length
        if (canChangeTabs && count > 1)
            host.selectTab((host.activeTab + step + count) % count)
    }
    readonly property bool widePlaces: width >= 800
    property bool placesOpen: false
    readonly property bool showingCompactPlaces: !widePlaces && placesOpen
    function togglePlaces() {
        if (widePlaces) return
        placesOpen = !placesOpen
        if (placesOpen) {
            host.reloadPlaces()
            placesHome.forceActiveFocus()
        } else listing.forceActiveFocus()
    }
    function returnToFiles() {
        if (!widePlaces) {
            placesOpen = false
            listing.forceActiveFocus()
        }
    }
    onWidePlacesChanged: if (widePlaces) placesOpen = false
    property string copyStatus: ""
    readonly property string selectedPath: listing.currentItem ? listing.currentItem.modelData.path : ""
    readonly property bool canPreview: listing.currentItem !== null && listing.currentItem !== undefined
        && !!listing.currentItem.modelData.previewKind && !host.busy && !host.previewBusy
    readonly property bool selectedFile: !!listing.currentItem
        && listing.currentItem.modelData.kind === "file"
    readonly property bool canOpen: selectedFile && listing.currentItem.modelData.canOpen === true
        && !host.busy && !host.previewBusy && !previewDialog.visible && !showingCompactPlaces
    function showPreview() {
        if (canPreview && !previewDialog.visible && host.requestPreview(selectedPath)) {
            previewDialog.targetPath = selectedPath
            previewDialog.open()
        }
    }
    function activateCurrent(previewFile) {
        if (!listing.currentItem || host.busy) return
        if (listing.currentItem.modelData.kind === "directory")
            host.activateEntry(listing.currentItem.modelData.path)
        else if (previewFile) showPreview()
    }
    function changeOrder(order) {
        // A row index can refer to a different file after reordering.
        const path = selectedPath
        if (!host.sortFiles(order)) return
        listing.forceLayout()
        const index = path ? host.rows.findIndex(row => row.path === path) : -1
        listing.currentIndex = index
        if (index >= 0) listing.positionViewAtIndex(index, GridView.Contain)
        else listing.positionViewAtBeginning()
    }
    function copyPath() {
        copyStatus = host.copyEntryPath(selectedPath || host.currentPath)
                   ? qsTr("경로를 복사했습니다.") : qsTr("복사하지 못했습니다.")
        copyTimer.restart()
    }
    Timer {
        id: copyTimer
        interval: 2000
        onTriggered: root.copyStatus = ""
    }
    MallowConfirmDialog {
        id: previewDialog
        objectName: "filesPreviewDialog"
        parent: Overlay.overlay
        theme: root.theme
        property string targetPath: ""
        // Window-local viewing preference; never changes the file or its pixels.
        property int imageBackgroundMode: 0
        property bool pixelated: false
        // 0 = automatic, 1 = expanded, 2 = collapsed (per opening).
        property int detailsPreference: 0
        readonly property bool detailsExpanded: detailsPreference === 1
            || (detailsPreference === 0 && availableWidth >= 400 && height >= 600)
        width: Math.min(680, parent.width - 32)
        height: Math.min(720, parent.height - 32)
        title: qsTr("빠른 미리보기")
        cancelText: qsTr("닫기")
        confirmationText: qsTr("경로 복사")
        onAccepted: root.host.copyEntryPath(targetPath)
        onPresentationRequestedChanged: {
            if (presentationRequested) detailsPreference = 0
            else root.host.stopPreviewWork()
        }
        onClosed: {
            previewViewport.resetZoom()
            root.host.cancelPreview()
            if (root.visible) listing.forceActiveFocus()
        }
        contentItem: ColumnLayout {
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                spacing: 4
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    text: root.host.preview.name || ""
                    textFormat: Text.PlainText
                    wrapMode: Text.NoWrap
                    elide: Text.ElideMiddle
                }
                MallowButton {
                    objectName: "filesPreviewDetailsToggle"
                    theme: root.theme
                    visible: root.host.preview.kind === "image" && !!root.host.preview.imageInfo
                    text: qsTr("정보")
                    checkable: true
                    checked: previewDialog.detailsExpanded
                    primary: checked
                    Accessible.name: previewDialog.detailsExpanded ? qsTr("이미지 상세 정보 접기") : qsTr("이미지 상세 정보 펼치기")
                    onClicked: previewDialog.detailsPreference = previewDialog.detailsExpanded ? 2 : 1
                }
            }
            MallowLabel {
                objectName: "filesPreviewSummary"
                theme: root.theme
                Layout.fillWidth: true
                visible: root.host.preview.kind === "image" && !!root.host.preview.imageInfo && !previewDialog.detailsExpanded
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
                text: root.host.preview.kind === "image" && root.host.preview.imageInfo ? qsTr("%1 × %2 px · %3 · %4")
                    .arg(root.host.preview.width).arg(root.host.preview.height)
                    .arg(root.host.preview.imageInfo.format).arg(root.host.preview.imageInfo.fileSizeLabel) : ""
            }
            MallowLabel {
                theme: root.theme
                objectName: "filesPreviewStatus"
                Layout.fillWidth: true
                visible: text.length > 0 && (!info || root.host.preview.kind !== "image" || previewDialog.detailsExpanded)
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                readonly property var info: root.host.preview.imageInfo || null
                text: root.host.preview.kind === "loading" ? qsTr("미리보기를 읽는 중…")
                    : root.host.preview.kind === "error" ? root.host.preview.message
                    : root.host.preview.kind === "image" && info
                        ? qsTr("원본(저장 방향) %1 × %2 px · %3")
                            .arg(root.host.preview.width).arg(root.host.preview.height).arg(info.aspectRatio)
                            + "\n" + qsTr("미리보기 %1 × %2 px").arg(info.previewWidth).arg(info.previewHeight)
                            + "\n" + (info.fileBytes < 1000
                                ? qsTr("%1 · %2").arg(info.format).arg(info.fileSizeLabel)
                                : qsTr("%1 · %2 (%3 B)").arg(info.format).arg(info.fileSizeLabel).arg(info.fileBytes))
                            + "\n" + (info.previewHasAlpha ? qsTr("미리보기 알파 채널 있음") : qsTr("미리보기 알파 채널 없음"))
                            + " · " + (info.powerOfTwo ? qsTr("POT") : qsTr("NPOT"))
                    : root.host.preview.kind === "image" ? qsTr("%1 × %2 px · 축소 미리보기").arg(root.host.preview.width).arg(root.host.preview.height)
                    : root.host.preview.truncated ? qsTr("앞부분 64 KiB만 표시합니다.") : ""
                Accessible.description: info ? qsTr("POT는 원본의 두 변이 모두 2의 거듭제곱임을 뜻합니다. 알파 채널 유무는 미리보기 기준입니다.") : ""
            }
            MallowLabel {
                objectName: "filesPreviewQuality"
                theme: root.theme
                Layout.fillWidth: true
                visible: root.host.preview.kind === "image" && !!root.host.preview.imageInfo
                    && !!root.host.preview.imageInfo.sampling
                wrapMode: Text.NoWrap
                elide: Text.ElideRight
                text: root.host.preview.refining || refinedImage.status === Image.Loading
                    ? qsTr("최근접 · 품질 개선 중…")
                    : root.host.preview.refinementFailed ? qsTr("최근접 · 품질 개선 실패")
                    : refinedImage.status === Image.Error ? qsTr("최근접 · 고품질 표시 실패")
                    : root.host.preview.imageInfo && root.host.preview.imageInfo.sampling === "box"
                        ? qsTr("영역 평균") : qsTr("최근접 샘플링")
            }
            ScrollView {
                visible: root.host.preview.kind === "text"
                Layout.fillWidth: true
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true
                MallowTextArea {
                    objectName: "filesPreviewText"
                    theme: root.theme
                    readOnly: true
                    textFormat: TextEdit.PlainText
                    text: root.host.preview.text || ""
                    Accessible.name: qsTr("읽기 전용 파일 미리보기")
                }
            }
            GridLayout {
                id: appearanceControls
                objectName: "filesPreviewAppearanceControls"
                visible: root.host.preview.kind === "image"
                Layout.fillWidth: true
                columnSpacing: 8
                rowSpacing: 4
                // Decide with all possible labels, not the current label:
                // channel progress or selection must not resize the viewport.
                FontMetrics {
                    id: appearanceMetrics
                    font: channelButton.font
                }
                function widestLabel(labels, button) {
                    let widest = 0
                    for (const label of labels)
                        widest = Math.max(widest, appearanceMetrics.advanceWidth(label))
                    return Math.max(root.theme.target, Math.ceil(widest) + button.leftPadding + button.rightPadding)
                }
                readonly property real channelWidth: widestLabel(
                    channelButton.names.map(name => qsTr("채널: %1").arg(name))
                        .concat([qsTr("채널 준비 중…")]), channelButton)
                readonly property real backdropWidth: widestLabel(
                    [qsTr("배경: 체크무늬"), qsTr("배경: 밝게"), qsTr("배경: 어둡게")], backdropButton)
                columns: !channelButton.visible || previewDialog.availableWidth >=
                    channelWidth + backdropWidth + columnSpacing ? 2 : 1
                MallowButton {
                    id: channelButton
                    objectName: "filesPreviewChannelMode"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: appearanceControls.channelWidth
                    visible: root.host.preview.kind === "image" && !root.host.preview.blendVersion
                    enabled: previewImage.previewReady && !root.host.previewBusy
                        && (!root.host.preview.refinedSource || refinedImage.status === Image.Ready)
                    readonly property var modes: ["rgba", "r", "g", "b", "a"]
                    readonly property var names: [qsTr("컬러 (RGBA)"), "R", "G", "B", qsTr("알파 (A)")]
                    readonly property int modeIndex: Math.max(0, modes.indexOf(root.host.preview.channelMode || "rgba"))
                    text: root.host.previewBusy && !root.host.preview.refining ? qsTr("채널 준비 중…") : qsTr("채널: %1").arg(names[modeIndex])
                    Accessible.description: qsTr("컬러와 개별 R, G, B, 알파 채널을 순서대로 표시합니다. 이미지 영역에서 C, R, G, B, A 키로 직접 선택할 수 있습니다.")
                    onClicked: root.host.requestPreviewChannel(modes[(modeIndex + 1) % modes.length])
                }
                MallowButton {
                    id: backdropButton
                    objectName: "filesPreviewBackgroundMode"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: appearanceControls.backdropWidth
                    Layout.columnSpan: channelButton.visible ? 1 : appearanceControls.columns
                    visible: root.host.preview.kind === "image"
                    enabled: previewImage.previewReady
                    text: previewDialog.imageBackgroundMode === 0 ? qsTr("배경: 체크무늬")
                        : previewDialog.imageBackgroundMode === 1 ? qsTr("배경: 밝게") : qsTr("배경: 어둡게")
                    Accessible.description: qsTr("이미지 뒤의 배경을 체크무늬, 밝은색, 어두운색 순서로 바꿉니다.")
                    onClicked: previewDialog.imageBackgroundMode = (previewDialog.imageBackgroundMode + 1) % 3
                }
            }
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                visible: root.host.preview.kind === "image" && text.length > 0
                text: root.host.preview.channelError || ""
                textFormat: Text.PlainText
            }
            GridLayout {
                id: zoomControls
                objectName: "filesPreviewZoomControls"
                visible: root.host.preview.kind === "image"
                Layout.fillWidth: true
                columnSpacing: 4
                rowSpacing: 4
                FontMetrics {
                    id: zoomMetrics
                    font: zoomFitButton.font
                }
                readonly property real fitLabelWidth: {
                    let widest = 0
                    for (let percent = 100; percent <= 400; percent += 50)
                        widest = Math.max(widest, zoomMetrics.advanceWidth(qsTr("맞춤 %1%").arg(percent)))
                    return Math.max(root.theme.target, Math.ceil(widest)
                                    + zoomFitButton.leftPadding + zoomFitButton.rightPadding)
                }
                columns: previewDialog.availableWidth >= pixelFilterButton.implicitWidth
                    + zoomOutButton.implicitWidth + fitLabelWidth + zoomInButton.implicitWidth
                    + 3 * columnSpacing ? 4 : 2
                MallowButton {
                    id: pixelFilterButton
                    objectName: "filesPreviewPixelFilter"
                    theme: root.theme
                    text: qsTr("픽셀")
                    enabled: previewImage.previewReady
                    checkable: true
                    checked: previewDialog.pixelated
                    primary: checked
                    Accessible.name: qsTr("픽셀 경계 강조")
                    Accessible.description: qsTr("확대 시 보간을 끄거나 켭니다. 이미지 영역에서 P 키로도 전환합니다.")
                    onClicked: previewDialog.pixelated = !previewDialog.pixelated
                }
                MallowButton {
                    id: zoomOutButton
                    objectName: "filesPreviewZoomOut"
                    theme: root.theme
                    text: "−"
                    Accessible.name: qsTr("이미지 축소")
                    enabled: previewImage.previewReady && previewViewport.zoom > 1
                    onClicked: previewViewport.setZoom(previewViewport.zoom - 0.5)
                }
                MallowButton {
                    id: zoomFitButton
                    objectName: "filesPreviewZoomFit"
                    theme: root.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: zoomControls.fitLabelWidth
                    text: qsTr("맞춤 %1%").arg(Math.round(previewViewport.zoom * 100))
                    Accessible.name: qsTr("화면 맞춤 복원, 현재 맞춤 배율 %1%").arg(Math.round(previewViewport.zoom * 100))
                    enabled: previewImage.previewReady
                    onClicked: previewViewport.resetZoom()
                }
                MallowButton {
                    id: zoomInButton
                    objectName: "filesPreviewZoomIn"
                    theme: root.theme
                    text: "+"
                    Accessible.name: qsTr("이미지 확대")
                    enabled: previewImage.previewReady && previewViewport.zoom < 4
                    onClicked: previewViewport.setZoom(previewViewport.zoom + 0.5)
                }

            }
            Flickable {
                id: previewViewport
                objectName: "filesPreviewViewport"
                visible: root.host.preview.kind === "image"
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: root.theme.target
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                flickableDirection: Flickable.AutoFlickDirection
                property real zoom: 1
                property real wheelRemainder: 0
                // Keep a stable normalized center, independently of transient
                // layout/content clamping while the viewport is being resized.
                property var centerGeometry: null
                property real centerU: 0.5
                property real centerV: 0.5
                property bool resizePending: false
                property bool adjustingCenter: false
                onWidthChanged: scheduleResizeAnchor()
                onHeightChanged: scheduleResizeAnchor()
                onFitWidthChanged: scheduleResizeAnchor()
                onFitHeightChanged: scheduleResizeAnchor()
                onContentXChanged: rememberCenter(false)
                onContentYChanged: rememberCenter(false)
                readonly property real imageRatio: previewImage.sourceSize.width > 0 && previewImage.sourceSize.height > 0
                    ? previewImage.sourceSize.width / previewImage.sourceSize.height : 1
                readonly property real fitWidth: previewImage.previewReady ? Math.max(0, Math.min(width, height * imageRatio)) : 0
                readonly property real fitHeight: fitWidth / imageRatio
                contentWidth: Math.max(width, fitWidth * zoom)
                contentHeight: Math.max(height, fitHeight * zoom)
                interactive: previewImage.previewReady && zoom > 1
                    && (contentWidth > width || contentHeight > height)
                activeFocusOnTab: previewImage.previewReady
                Accessible.name: qsTr("이미지 확대 및 이동 영역")
                Accessible.description: qsTr("마우스 휠 또는 플러스와 마이너스로 확대·축소, 0으로 화면 맞춤, 방향키로 이동합니다. C는 컬러, R G B A는 개별 채널, P는 픽셀 경계 강조입니다.")
                Keys.onPressed: event => { event.accepted = handlePreviewKey(event) }

                function rememberCenter(force) {
                    if (!previewImage || !previewImage.previewReady || fitWidth <= 0 || fitHeight <= 0
                            || width <= 0 || height <= 0 || adjustingCenter || resizePending) return
                    const g = centerGeometry
                    if (!force && (!g || g.w !== width || g.h !== height
                            || g.fw !== fitWidth || g.fh !== fitHeight || g.z !== zoom)) return
                    const iw = fitWidth * zoom
                    const ih = fitHeight * zoom
                    centerU = Math.max(0, Math.min(1, (contentX + width / 2 - Math.max(0, (width - iw) / 2)) / iw))
                    centerV = Math.max(0, Math.min(1, (contentY + height / 2 - Math.max(0, (height - ih) / 2)) / ih))
                    centerGeometry = {w: width, h: height, fw: fitWidth, fh: fitHeight, z: zoom}
                }
                function scheduleResizeAnchor() {
                    if (resizePending) return
                    resizePending = true
                    Qt.callLater(restoreResizeAnchor)
                }
                function restoreResizeAnchor() {
                    if (!resizePending) return
                    if (!previewDialog.presentationRequested || !previewImage.previewReady
                            || fitWidth <= 0 || fitHeight <= 0 || width <= 0 || height <= 0) {
                        resizePending = false
                        centerGeometry = null
                        return
                    }
                    cancelFlick()
                    adjustingCenter = true
                    const iw = fitWidth * zoom
                    const ih = fitHeight * zoom
                    if (centerGeometry && zoom > 1) {
                        contentX = Math.max(0, Math.min(Math.max(0, iw - width), centerU * iw - width / 2))
                        contentY = Math.max(0, Math.min(Math.max(0, ih - height), centerV * ih - height / 2))
                    } else {
                        contentX = 0
                        contentY = 0
                    }
                    adjustingCenter = false
                    resizePending = false
                    rememberCenter(true)
                }
                function handlePreviewKey(event) {
                    if (!previewImage.previewReady || !previewDialog.presentationRequested) return false
                    const modifiers = event.modifiers & ~Qt.KeypadModifier
                    const zoomIn = event.key === Qt.Key_Plus || event.key === Qt.Key_Equal
                    // Shift is needed for '+' on many keyboard layouts.
                    if (modifiers !== Qt.NoModifier && !(zoomIn && modifiers === Qt.ShiftModifier))
                        return false
                    if (event.key === Qt.Key_P) {
                        previewDialog.pixelated = !previewDialog.pixelated
                        return true
                    }
                    // Direct channel shortcuts only while the image has focus.
                    let mode = ""
                    if (event.key === Qt.Key_C) mode = "rgba"
                    else if (event.key === Qt.Key_R) mode = "r"
                    else if (event.key === Qt.Key_G) mode = "g"
                    else if (event.key === Qt.Key_B) mode = "b"
                    else if (event.key === Qt.Key_A) mode = "a"
                    if (mode) {
                        if (!channelButton.enabled || !channelButton.visible) return false
                        return root.host.requestPreviewChannel(mode)
                    }
                    if (resizePending) restoreResizeAnchor()
                    if (zoomIn) setZoom(zoom + 0.5)
                    else if (event.key === Qt.Key_Minus) setZoom(zoom - 0.5)
                    else if (event.key === Qt.Key_0) resetZoom()
                    else {
                        let dx = 0
                        let dy = 0
                        const stepX = Math.max(48, width * 0.1)
                        const stepY = Math.max(48, height * 0.1)
                        if (event.key === Qt.Key_Left) dx = -stepX
                        else if (event.key === Qt.Key_Right) dx = stepX
                        else if (event.key === Qt.Key_Up) dy = -stepY
                        else if (event.key === Qt.Key_Down) dy = stepY
                        else return false
                        cancelFlick()
                        contentX = Math.max(0, Math.min(Math.max(0, contentWidth - width), contentX + dx))
                        contentY = Math.max(0, Math.min(Math.max(0, contentHeight - height), contentY + dy))
                    }
                    return true
                }
                function handlePreviewWheel(event) {
                    if (!previewImage.previewReady || !previewDialog.presentationRequested
                            || fitWidth <= 0 || fitHeight <= 0
                            || event.modifiers !== Qt.NoModifier || event.buttons !== Qt.NoButton)
                        return false
                    const delta = event.angleDelta.y
                    if (!Number.isFinite(delta) || delta === 0 || Math.abs(event.angleDelta.x) > Math.abs(delta))
                        return false
                    // Respect the system wheel direction; accumulate high-resolution
                    // mouse ticks without changing the existing 50% zoom steps.
                    if ((zoom === 4 && delta > 0) || (zoom === 1 && delta < 0)) {
                        wheelRemainder = 0
                        return true
                    }
                    if (wheelRemainder * delta < 0) wheelRemainder = 0
                    const total = wheelRemainder + delta
                    const steps = Math.trunc(total / 120)
                    wheelRemainder = total - steps * 120
                    if (steps !== 0) {
                        setZoomAt(zoom + steps * 0.5, event.x, event.y)
                        if (zoom === 1 || zoom === 4) wheelRemainder = 0
                    }
                    return true
                }
                function setZoom(value) {
                    wheelRemainder = 0
                    setZoomAt(value, width / 2, height / 2)
                }
                function setZoomAt(value, anchorX, anchorY) {
                    if (resizePending) restoreResizeAnchor()
                    const next = Math.max(1, Math.min(4, value))
                    if (!Number.isFinite(next) || !Number.isFinite(anchorX) || !Number.isFinite(anchorY)
                            || next === zoom || fitWidth <= 0 || fitHeight <= 0) return
                    cancelFlick()
                    // Keep the image point beneath the pointer (or center for
                    // buttons/keys). Outside the image, use its nearest edge.
                    const px = Math.max(0, Math.min(width, anchorX))
                    const py = Math.max(0, Math.min(height, anchorY))
                    const oldW = fitWidth * zoom
                    const oldH = fitHeight * zoom
                    const u = Math.max(0, Math.min(1, (contentX + px - Math.max(0, (width - oldW) / 2)) / oldW))
                    const v = Math.max(0, Math.min(1, (contentY + py - Math.max(0, (height - oldH) / 2)) / oldH))
                    adjustingCenter = true
                    zoom = next
                    const newW = fitWidth * next
                    const newH = fitHeight * next
                    contentX = Math.max(0, Math.min(Math.max(0, newW - width), u * newW - px))
                    contentY = Math.max(0, Math.min(Math.max(0, newH - height), v * newH - py))
                    adjustingCenter = false
                    rememberCenter(true)
                }
                function resetZoom() {
                    cancelFlick()
                    resizePending = false
                    adjustingCenter = true
                    wheelRemainder = 0
                    zoom = 1
                    contentX = 0
                    contentY = 0
                    centerGeometry = null
                    centerU = 0.5
                    centerV = 0.5
                    adjustingCenter = false
                    rememberCenter(true)
                }
                MouseArea {
                    parent: previewViewport
                    anchors.fill: parent
                    z: 3
                    acceptedButtons: Qt.NoButton
                    scrollGestureEnabled: false
                    enabled: previewImage.previewReady && previewDialog.presentationRequested
                    onWheel: event => { event.accepted = previewViewport.handlePreviewWheel(event) }
                }
                // Parent to the viewport, not its scrolling content, so
                // the keyboard focus outline never pans or scales with the image.
                Rectangle {
                    parent: previewViewport
                    objectName: "filesPreviewFocusRing"
                    anchors.fill: parent
                    z: 2
                    visible: previewViewport.activeFocus && previewImage.previewReady
                    color: "transparent"
                    border.width: 2
                    border.color: root.theme.accent
                    Accessible.ignored: true
                    Rectangle {
                        anchors.fill: parent
                        anchors.margins: 2
                        color: "transparent"
                        border.width: 1
                        border.color: root.theme.view
                        Accessible.ignored: true
                    }
                }
                Item {
                    id: imageSurface
                    objectName: "filesPreviewSurface"
                    width: previewViewport.fitWidth
                    height: previewViewport.fitHeight
                    x: Math.max(0, (previewViewport.width - width * scale) / 2)
                    y: Math.max(0, (previewViewport.height - height * scale) / 2)
                    transformOrigin: Item.TopLeft
                    scale: previewViewport.zoom
                    // Scale the existing image and fitted-size checkerboard
                    // together; never allocate a zoom-sized Canvas or decode again.
                    Rectangle {
                        id: imageBackdrop
                        objectName: "filesPreviewBackdrop"
                        anchors.centerIn: parent
                        width: previewImage.paintedWidth
                        height: previewImage.paintedHeight
                        visible: previewImage.previewReady && !channelImage.visible
                        color: previewDialog.imageBackgroundMode === 2 ? "#202124" : "#ffffff"
                        Accessible.ignored: true
                        Canvas {
                            objectName: "filesPreviewCheckerboard"
                            anchors.fill: parent
                            visible: previewDialog.imageBackgroundMode === 0
                            // Paint only the fitted image area, and only when its
                            // geometry/visibility changes; no per-frame redraw.
                            onWidthChanged: if (visible) requestPaint()
                            onHeightChanged: if (visible) requestPaint()
                            onVisibleChanged: if (visible) requestPaint()
                            onAvailableChanged: if (available && visible) requestPaint()
                            onPaint: {
                                const ctx = getContext("2d")
                                const tile = 12
                                ctx.clearRect(0, 0, width, height)
                                ctx.fillStyle = "#c9cbd0"
                                for (let y = 0, row = 0; y < height; y += tile, ++row)
                                    for (let x = (row % 2) * tile; x < width; x += tile * 2)
                                        ctx.fillRect(x, y, Math.min(tile, width - x), Math.min(tile, height - y))
                            }
                        }
                    }
                    Image {
                        id: previewImage
                        objectName: "filesPreviewImage"
                        readonly property bool previewReady: status === Image.Ready
                        anchors.fill: parent
                        fillMode: Image.PreserveAspectFit
                        source: root.host.preview.source || ""
                        smooth: !previewDialog.pixelated
                        cache: false
                        // A ready channel is opaque. Keep geometry/source, but skip hidden layers.
                        visible: !refinedImage.visible && !channelImage.visible
                        Accessible.name: qsTr("이미지 미리보기")
                    }
                    Image {
                        id: refinedImage
                        objectName: "filesPreviewRefinedImage"
                        anchors.fill: parent
                        fillMode: Image.PreserveAspectFit
                        source: root.host.preview.refinedSource || ""
                        smooth: !previewDialog.pixelated
                        cache: false
                        visible: status === Image.Ready && source.toString().length > 0 && !channelImage.visible
                        Accessible.name: qsTr("고품질 이미지 미리보기")
                    }
                    Image {
                        id: channelImage
                        objectName: "filesPreviewChannelImage"
                        anchors.fill: parent
                        fillMode: Image.PreserveAspectFit
                        source: root.host.preview.channelSource || ""
                        smooth: !previewDialog.pixelated
                        cache: false
                        visible: status === Image.Ready && source.toString().length > 0
                        Accessible.name: qsTr("선택한 이미지 채널")
                    }
                }
            }
            Item {
                Layout.fillHeight: true
                visible: root.host.preview.kind !== "text" && root.host.preview.kind !== "image"
            }
        }
    }
    Component.onCompleted: host.goHome()
    onClosing: host.closeBrowser()
    Connections {
        target: root.host
        function onPathChanged() {
            pathField.text = root.host.currentPath
            listing.currentIndex = -1
            listing.positionViewAtBeginning()
            root.returnToFiles()
            root.copyStatus = ""
        }
        function onSnapshotChanged() {
            listing.currentIndex = -1
        }
        function onActiveTabChanged() {
            root.restoringTab = true
            searchField.text = root.host.searchQuery
            hiddenSwitch.checked = root.host.showHidden
            root.restoringTab = false
            root.returnToFiles()
            listing.forceActiveFocus()
            Qt.callLater(() => root.revealTab(root.host.activeTab))
        }
    }
    Shortcut {
        sequence: "Ctrl+L"
        enabled: !previewDialog.visible
        onActivated: { root.returnToFiles(); pathField.forceActiveFocus(); pathField.selectAll() }
    }
    Shortcut {
        sequence: "Ctrl+F"
        enabled: !previewDialog.visible
        onActivated: { root.returnToFiles(); searchField.forceActiveFocus(); searchField.selectAll() }
    }
    Shortcut { sequence: "Alt+Left"; enabled: !previewDialog.visible && !root.host.busy && root.host.canBack; onActivated: root.host.goBack() }
    Shortcut { sequence: "Alt+Right"; enabled: !previewDialog.visible && !root.host.busy && root.host.canForward; onActivated: root.host.goForward() }
    Shortcut { sequence: "Alt+Up"; enabled: !previewDialog.visible && !root.host.busy && root.host.canUp; onActivated: root.host.goUp() }
    Shortcut { sequence: "Ctrl+O"; enabled: root.canOpen; onActivated: root.host.openEntry(root.selectedPath) }
    Shortcut { sequence: "F5"; enabled: !previewDialog.visible && !root.host.busy; onActivated: root.host.refreshFiles() }
    Shortcut { sequence: "Ctrl+T"; enabled: root.canChangeTabs && root.host.tabs.length < root.host.tabLimit && root.host.currentPath.length > 0; onActivated: root.host.newTab() }
    Shortcut { sequence: "Ctrl+W"; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.host.closeTab() }
    Shortcut { sequence: "Ctrl+Tab"; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.cycleTab(1) }
    Shortcut { sequence: "Ctrl+Shift+Tab"; enabled: root.canChangeTabs && root.host.tabs.length > 1; onActivated: root.cycleTab(-1) }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                text: qsTr("파일")
                Layout.fillWidth: true
            }
            MallowButton {
                objectName: "filesPlaces"
                theme: root.theme
                visible: !root.widePlaces
                text: root.placesOpen ? qsTr("파일") : qsTr("장소")
                Accessible.name: root.placesOpen ? qsTr("파일 목록으로 돌아가기") : qsTr("빠른 이동 장소 보기")
                onClicked: root.togglePlaces()
            }
            MallowButton {
                objectName: "filesHome"
                theme: root.theme
                text: qsTr("홈")
                enabled: !root.host.busy
                onClicked: { root.returnToFiles(); root.host.goHome() }
            }
            MallowButton {
                objectName: "filesRefresh"
                theme: root.theme
                text: qsTr("새로고침")
                enabled: !root.host.busy
                onClicked: root.host.refreshFiles()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Flickable {
                id: tabsFlick
                objectName: "filesTabs"
                Layout.fillWidth: true
                Layout.minimumWidth: root.theme.target
                Layout.preferredHeight: tabRow.implicitHeight
                clip: true
                contentWidth: tabRow.implicitWidth
                contentHeight: tabRow.implicitHeight
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds
                onWidthChanged: Qt.callLater(() => root.revealTab(root.host.activeTab))
                Accessible.name: qsTr("탐색 탭")
                Row {
                    id: tabRow
                    spacing: 4
                    Repeater {
                        id: tabRepeater
                        model: root.host.tabs
                        delegate: MallowButton {
                            id: tabButton
                            required property var modelData
                            required property int index
                            objectName: "filesTab" + index
                            theme: root.theme
                            width: Math.max(theme.target, Math.min(164, tabsFlick.width))
                            height: Math.max(theme.target, implicitHeight)
                            text: modelData.name
                            primary: index === root.host.activeTab
                            enabled: root.canChangeTabs
                            Accessible.role: Accessible.PageTab
                            Accessible.name: primary ? qsTr("%1번째 탭: %2, 선택됨").arg(index + 1).arg(modelData.name)
                                : qsTr("%1번째 탭: %2").arg(index + 1).arg(modelData.name)
                            Accessible.description: modelData.path
                            onClicked: root.host.selectTab(index)
                            onActiveFocusChanged: if (activeFocus) root.revealTab(index)
                        }
                    }
                }
            }
            MallowButton {
                objectName: "filesNewTab"
                theme: root.theme
                text: "+"
                Accessible.name: qsTr("새 탐색 탭 (Ctrl+T)")
                enabled: root.canChangeTabs && root.host.tabs.length < root.host.tabLimit && root.host.currentPath.length > 0
                onClicked: root.host.newTab()
            }
            MallowButton {
                objectName: "filesCloseTab"
                theme: root.theme
                text: "×"
                Accessible.name: qsTr("현재 탐색 탭 닫기 (Ctrl+W)")
                enabled: root.canChangeTabs && root.host.tabs.length > 1
                onClicked: root.host.closeTab()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            MallowButton {
                objectName: "filesBack"
                theme: root.theme
                text: "←"
                Accessible.name: qsTr("이전 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canBack
                onClicked: root.host.goBack()
            }
            MallowButton {
                objectName: "filesForward"
                theme: root.theme
                text: "→"
                Accessible.name: qsTr("다음 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canForward
                onClicked: root.host.goForward()
            }
            MallowButton {
                objectName: "filesUp"
                theme: root.theme
                text: "↑"
                Accessible.name: qsTr("상위 폴더")
                enabled: !previewDialog.visible && !root.host.busy && root.host.canUp
                onClicked: root.host.goUp()
            }
            MallowField {
                id: pathField
                objectName: "filesPath"
                theme: root.theme
                text: root.host.homePath
                Accessible.name: qsTr("폴더 절대 경로")
                Layout.fillWidth: true
                enabled: !root.host.busy
                onAccepted: if (!inputMethodComposing) root.host.openDirectory(text)
            }
            MallowButton {
                objectName: "filesGo"
                theme: root.theme
                text: qsTr("이동")
                enabled: !root.host.busy && !pathField.inputMethodComposing && pathField.text.length > 0
                onClicked: root.host.openDirectory(pathField.text)
            }
        }
        RowLayout {
            Layout.fillWidth: true
            MallowField {
                id: searchField
                objectName: "filesSearch"
                theme: root.theme
                placeholderText: qsTr("이 폴더에서 찾기")
                Accessible.name: qsTr("이 폴더의 이름 검색")
                Layout.fillWidth: true
                maximumLength: 256
                onTextEdited: if (!root.restoringTab && !inputMethodComposing) root.host.filterFiles(text, hiddenSwitch.checked)
                onInputMethodComposingChanged: if (!root.restoringTab && !inputMethodComposing) root.host.filterFiles(text, hiddenSwitch.checked)
                Keys.onEscapePressed: event => {
                    if (inputMethodComposing || !text.length) { event.accepted = false; return }
                    clear()
                    root.host.filterFiles("", hiddenSwitch.checked)
                    event.accepted = true
                }
            }
            MallowButton {
                objectName: "filesViewMode"
                theme: root.theme
                text: root.gridMode ? qsTr("목록") : qsTr("격자")
                Accessible.name: root.gridMode ? qsTr("목록 보기로 전환") : qsTr("격자 보기로 전환")
                onClicked: root.host.setGridMode(!root.gridMode)
            }
        }
        MallowSwitch {
            id: hiddenSwitch
            objectName: "filesHidden"
            theme: root.theme
            text: qsTr("숨김 파일 표시")
            Layout.fillWidth: true
            onToggled: if (!root.restoringTab) root.host.filterFiles(searchField.text, checked)
        }
        MallowLabel {
            theme: root.theme
            objectName: "filesError"
            visible: root.host.error.length > 0
            text: root.host.error
            Accessible.role: Accessible.AlertMessage
            Layout.fillWidth: true
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 8
            MallowCard {
                id: placesCard
                objectName: "filesPlacesPanel"
                theme: root.theme
                visible: root.widePlaces || root.placesOpen
                enabled: visible
                Accessible.ignored: !visible
                Layout.fillWidth: !root.widePlaces
                Layout.preferredWidth: root.widePlaces ? 228 : 0
                Layout.fillHeight: true
                ScrollView {
                    id: placesScroll
                    objectName: "filesPlacesScroll"
                    anchors.fill: parent
                    anchors.margins: 8
                    contentWidth: availableWidth
                    clip: true
                    ColumnLayout {
                        width: placesScroll.availableWidth
                        height: implicitHeight
                        spacing: 4
                        MallowLabel {
                            theme: root.theme
                            heading: true
                            text: qsTr("빠른 이동")
                            Layout.fillWidth: true
                        }
                        MallowButton {
                            id: placesHome
                            objectName: "placesHome"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("홈 폴더")
                            primary: root.host.currentPath === root.host.homePath
                            enabled: !root.host.busy
                            onClicked: { root.returnToFiles(); root.host.goHome() }
                        }
                        MallowButton {
                            objectName: "placesRoot"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("파일 시스템 /")
                            primary: root.host.currentPath === "/"
                            enabled: !root.host.busy
                            onClicked: { root.returnToFiles(); root.host.openDirectory("/") }
                        }
                        MallowLabel {
                            theme: root.theme
                            text: qsTr("즐겨찾기")
                            heading: true
                            Layout.fillWidth: true
                        }
                        MallowButton {
                            objectName: "filesToggleFavorite"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: root.host.currentFavorite ? qsTr("현재 폴더 해제") : qsTr("현재 폴더 추가")
                            Accessible.name: root.host.currentFavorite ? qsTr("현재 폴더 즐겨찾기 해제") : qsTr("현재 폴더 즐겨찾기 추가")
                            enabled: !root.host.busy && root.host.currentPath.length > 0
                            onClicked: root.host.toggleCurrentFavorite()
                        }
                        Repeater {
                            model: root.host.favorites
                            delegate: RowLayout {
                                id: favoriteRow
                                required property var modelData
                                required property int index
                                Layout.fillWidth: true
                                spacing: 4
                                MallowButton {
                                    id: favoriteButton
                                    objectName: "favoriteOpen" + favoriteRow.index
                                    theme: root.theme
                                    Layout.fillWidth: true
                                    text: favoriteRow.modelData.name
                                    primary: root.host.currentPath === favoriteRow.modelData.path
                                    enabled: !root.host.busy
                                    Accessible.name: favoriteRow.modelData.name
                                    Accessible.description: favoriteRow.modelData.path
                                    contentItem: ColumnLayout {
                                            spacing: 2
                                            transform: Translate { y: favoriteButton.paintedY }
                                            Text {
                                                Layout.fillWidth: true
                                                textFormat: Text.PlainText
                                                text: favoriteRow.modelData.name
                                                color: favoriteButton.down && favoriteButton.enabled ? favoriteButton.pressedInk : favoriteButton.restingInk
                                                font: favoriteButton.font
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                textFormat: Text.PlainText
                                                text: favoriteRow.modelData.path
                                                color: favoriteButton.down && favoriteButton.enabled ? favoriteButton.pressedInk : favoriteButton.restingInk
                                                font.family: favoriteButton.font.family
                                                font.pixelSize: root.theme.caption
                                                elide: Text.ElideMiddle
                                            }
                                        }
                                    onClicked: {
                                        root.returnToFiles()
                                        root.host.openFavorite(favoriteRow.modelData.path)
                                    }
                                }
                                MallowButton {
                                    objectName: "favoriteRemove" + favoriteRow.index
                                    theme: root.theme
                                    text: "×"
                                    Accessible.name: qsTr("%1 즐겨찾기 해제").arg(favoriteRow.modelData.path)
                                    enabled: !root.host.busy
                                    onClicked: {
                                        placesHome.forceActiveFocus()
                                        root.host.removeFavorite(favoriteRow.modelData.path)
                                    }
                                }
                            }
                        }
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            visible: root.host.favorites.length === 0
                            text: qsTr("자주 쓰는 폴더를 추가하세요.")
                        }
                        MallowButton {
                            objectName: "filesReloadPlaces"
                            theme: root.theme
                            Layout.fillWidth: true
                            text: qsTr("즐겨찾기 새로고침")
                            onClicked: root.host.reloadPlaces()
                        }
                    }
                }
            }
            MallowCard {
                theme: root.theme
                visible: !root.showingCompactPlaces
                enabled: visible
                Accessible.ignored: !visible
                Layout.fillWidth: true
                Layout.fillHeight: true
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 8
                    spacing: 4
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: root.host.currentPath.length > 0
                        text: root.host.currentPath
                        color: root.theme.muted
                        font.pixelSize: root.theme.caption
                        wrapMode: Text.NoWrap
                        elide: Text.ElideMiddle
                        Accessible.name: qsTr("현재 폴더: %1").arg(text)
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: root.host.limited || root.host.skipped > 0
                        text: (root.host.limited ? qsTr("최대 5,000개 항목만 조회했습니다. ") : "")
                            + (root.host.skipped ? qsTr("%1개 항목을 표시하지 못했습니다.").arg(root.host.skipped) : "")
                    }
                    GridLayout {
                        objectName: "filesSortGrid"
                        Layout.fillWidth: true
                        columns: width >= Math.max(300, root.theme.body * 20) ? 3 : 2
                        columnSpacing: 4
                        rowSpacing: 4
                        Repeater {
                            model: [
                                {order: "name", key: "filesSortName", label: qsTr("이름순"), spoken: qsTr("이름 오름차순 정렬")},
                                {order: "size", key: "filesSortSize", label: qsTr("큰 파일순"), spoken: qsTr("파일 크기 내림차순 정렬")},
                                {order: "modified", key: "filesSortModified", label: qsTr("최근 수정순"), spoken: qsTr("최근 수정한 파일 먼저 정렬")}
                            ]
                            MallowButton {
                                required property var modelData
                                objectName: modelData.key
                                theme: root.theme
                                Layout.fillWidth: true
                                enabled: !root.host.busy && !previewDialog.visible
                                primary: root.host.order === modelData.order
                                text: modelData.label
                                Accessible.name: modelData.spoken
                                Accessible.role: Accessible.RadioButton
                                Accessible.checkable: true
                                Accessible.checked: primary
                                Accessible.onToggleAction: if (enabled) root.changeOrder(modelData.order)
                                onClicked: root.changeOrder(modelData.order)
                            }
                        }
                    }
                    GridView {
                        id: listing
                        objectName: "filesListing"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        enabled: !root.host.busy
                        activeFocusOnTab: true
                        keyNavigationEnabled: true
                        model: root.host.rows
                        cellWidth: root.gridMode ? width / Math.max(1, Math.floor(width / 136)) : width
                        cellHeight: root.gridMode ? Math.max(108, root.theme.body * 4 + 48) : Math.max(64, root.theme.body * 2 + 28)
                        Accessible.name: qsTr("파일 및 폴더")
                        Accessible.description: qsTr("방향키로 이동하고 Enter 또는 Space로 폴더를 열거나 지원 파일을 미리 봅니다.")
                        ScrollBar.vertical: ScrollBar {}
                        function handleActivationKey(event) {
                            if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)
                                    && (event.modifiers & ~Qt.KeypadModifier) === Qt.NoModifier) {
                                event.accepted = true
                                if (!event.isAutoRepeat) root.activateCurrent(true)
                            }
                        }
                        Keys.onPressed: event => handleActivationKey(event)
                        delegate: MallowButton {
                            id: entry
                            required property var modelData
                            required property int index
                            objectName: "fileEntry" + index
                            theme: root.theme
                            width: listing.cellWidth - 4
                            height: listing.cellHeight - 4
                            focusPolicy: Qt.NoFocus
                            Keys.onPressed: event => listing.handleActivationKey(event)
                            text: modelData.name
                            primary: GridView.isCurrentItem
                            Accessible.name: modelData.name
                            Accessible.description: metadata
                            readonly property string metadata: modelData.kind === "directory" ? qsTr("폴더")
                                : modelData.kind === "link" ? qsTr("심볼릭 링크")
                                : modelData.kind === "file" ? (root.host.order === "modified"
                                    ? qsTr("수정 · %1").arg(Qt.formatDateTime(new Date(modelData.modifiedMs), "yyyy-MM-dd hh:mm"))
                                    : qsTr("파일 · %1 B").arg(modelData.size))
                                : qsTr("특수 항목")
                            readonly property color ink: down && enabled ? pressedInk : restingInk
                            onClicked: {
                                listing.currentIndex = index
                                listing.forceActiveFocus()
                                root.activateCurrent(false)
                            }
                            contentItem: GridLayout {
                                columns: root.gridMode ? 1 : 2
                                rowSpacing: 3
                                columnSpacing: 10
                                transform: Translate { y: entry.paintedY }
                                Item {
                                    Layout.preferredWidth: 36
                                    Layout.preferredHeight: 32
                                    Layout.alignment: root.gridMode ? Qt.AlignHCenter : Qt.AlignVCenter
                                    Accessible.ignored: true
                                    Rectangle {
                                        visible: entry.modelData.kind === "directory"
                                        x: 3; y: 2; width: 15; height: 9
                                        radius: 3; color: entry.ink
                                    }
                                    Rectangle {
                                        x: entry.modelData.kind === "directory" ? 1 : 7
                                        y: entry.modelData.kind === "directory" ? 7 : 1
                                        width: entry.modelData.kind === "directory" ? 34 : 22
                                        height: entry.modelData.kind === "directory" ? 22 : 29
                                        radius: 4
                                        color: "transparent"
                                        border.width: 2
                                        border.color: entry.ink
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        Layout.fillWidth: true
                                        text: entry.modelData.name
                                        textFormat: Text.PlainText
                                        color: entry.ink
                                        font: entry.font
                                        elide: Text.ElideRight
                                        horizontalAlignment: root.gridMode ? Text.AlignHCenter : Text.AlignLeft
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: entry.metadata
                                        textFormat: Text.PlainText
                                        color: entry.ink
                                        font.family: entry.font.family
                                        font.pixelSize: root.theme.caption
                                        elide: Text.ElideRight
                                        horizontalAlignment: root.gridMode ? Text.AlignHCenter : Text.AlignLeft
                                    }
                                }
                            }
                        }
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        visible: root.host.busy || listing.count === 0
                        text: root.host.busy ? qsTr("폴더를 읽는 중…")
                            : searchField.text.length ? qsTr("검색 결과가 없습니다.")
                            : qsTr("표시할 항목이 없습니다.")
                    }
                }
            }
        }
        MallowLabel {
            theme: root.theme
            objectName: "filesPlacesError"
            Layout.fillWidth: true
            visible: root.host.placesError.length > 0
            text: root.host.placesError
        }
        MallowButton {
            objectName: "filesOpen"
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.showingCompactPlaces && root.selectedFile
            enabled: root.canOpen
            text: qsTr("기본 앱으로 열기")
            Accessible.name: text
            Accessible.description: enabled ? qsTr("Ctrl+O") : qsTr("지원하는 일반 파일만 열 수 있습니다.")
            onClicked: root.host.openEntry(root.selectedPath)
        }
        MallowLabel {
            objectName: "filesOpenStatus"
            theme: root.theme
            Layout.fillWidth: true
            visible: !root.showingCompactPlaces && root.host.openMessage.length > 0
            text: root.host.openMessage
            Accessible.role: Accessible.AlertMessage
        }
        RowLayout {
            visible: !root.showingCompactPlaces
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                Layout.fillWidth: true
                text: root.copyStatus || qsTr("%1개 항목").arg(listing.count)
                color: root.theme.muted
            }
            MallowButton {
                objectName: "filesPreview"
                theme: root.theme
                text: qsTr("미리보기")
                enabled: root.canPreview
                onClicked: root.showPreview()
            }
            MallowButton {
                objectName: "filesCopyPath"
                theme: root.theme
                text: qsTr("경로 복사")
                Accessible.name: root.selectedPath ? qsTr("선택 항목 경로 복사") : qsTr("현재 폴더 경로 복사")
                enabled: !root.host.busy && root.host.currentPath.length > 0
                onClicked: root.copyPath()
            }
        }
    }
}
