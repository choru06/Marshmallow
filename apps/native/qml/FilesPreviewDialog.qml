import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0
import "../../../companion-shell/Format.js" as Format

MallowConfirmDialog {
    id: previewDialog
    objectName: "filesPreviewDialog"
    required property var host
    property string targetPath: ""
    // Window-local viewing preference; never changes the file or its pixels.
    property int imageBackgroundMode: 0
    property bool pixelated: false
    readonly property bool refinedSelected: host.preview.qualityMode !== "fast"
    // 0 = automatic, 1 = expanded, 2 = collapsed (per opening).
    property int detailsPreference: 0
    readonly property bool detailsExpanded: detailsPreference === 1
        || (detailsPreference === 0 && availableWidth >= 400 && height >= 600)
    width: parent ? Math.max(0, Math.min(680, parent.width - 32)) : 0
    height: parent ? Math.max(0, Math.min(720, parent.height - 32)) : 0
    title: qsTr("빠른 미리보기")
    cancelText: qsTr("닫기")
    confirmationText: qsTr("경로 복사")
    onPresentationRequestedChanged: {
        if (presentationRequested) {
            detailsPreference = 0
            controlsViewport.contentY = 0
        } else {
            host.stopPreviewWork()
        }
    }
    onClosed: {
        previewViewport.resetZoom()
        host.cancelPreview()
    }
    contentItem: ColumnLayout {
        id: contentLayout
        spacing: 8
        RowLayout {
            id: titleRow
            Layout.fillWidth: true
            spacing: 4
            MallowLabel {
                theme: previewDialog.theme
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: previewDialog.host.preview.name || ""
                textFormat: Text.PlainText
                wrapMode: Text.NoWrap
                elide: Text.ElideMiddle
            }
            MallowButton {
                objectName: "filesPreviewDetailsToggle"
                theme: previewDialog.theme
                visible: previewDialog.host.preview.kind === "image" && !!previewDialog.host.preview.imageInfo
                text: qsTr("정보")
                checkable: true
                checked: previewDialog.detailsExpanded
                primary: checked
                Accessible.name: previewDialog.detailsExpanded ? qsTr("이미지 상세 정보 접기") : qsTr("이미지 상세 정보 펼치기")
                onClicked: previewDialog.detailsPreference = previewDialog.detailsExpanded ? 2 : 1
            }
        }
        Flickable {
            id: controlsViewport
            visible: viewTools.implicitHeight > 0
            Layout.fillWidth: true
            // Use the actual body height after the dialog header and footer.
            Layout.preferredHeight: Math.min(viewTools.implicitHeight,
                Math.max(0, contentLayout.height - titleRow.height
                    - previewDialog.theme.target - 2 * contentLayout.spacing))
            Layout.maximumHeight: Layout.preferredHeight
            contentWidth: width
            contentHeight: viewTools.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            ScrollBar.vertical: ScrollBar {
                id: toolsBar
                policy: ScrollBar.AsNeeded
            }
            function revealFocusedControl(item) {
                for (let ancestor = item; ancestor; ancestor = ancestor.parent) {
                    if (ancestor !== viewTools) continue
                    const top = viewTools.mapFromItem(item, 0, 0).y
                    if (top < contentY) contentY = top
                    else if (top + item.height > contentY + height)
                        contentY = top + item.height - height
                    return
                }
            }
            Connections {
                target: controlsViewport.Window.window
                function onActiveFocusItemChanged() {
                    if (controlsViewport.visible)
                        controlsViewport.revealFocusedControl(controlsViewport.Window.window.activeFocusItem)
                }
            }
            ColumnLayout {
                id: viewTools
                width: controlsViewport.width
                    - (contentLayout.height < 400 ? toolsBar.implicitWidth : 0)
                spacing: 8
                MallowLabel {
                    objectName: "filesPreviewSummary"
                    theme: previewDialog.theme
                    Layout.fillWidth: true
                    visible: previewDialog.host.preview.kind === "image" && !!previewDialog.host.preview.imageInfo && !previewDialog.detailsExpanded
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                    text: previewDialog.host.preview.kind === "image" && previewDialog.host.preview.imageInfo ? qsTr("%1 × %2 px · %3 · %4")
                        .arg(previewDialog.host.preview.width).arg(previewDialog.host.preview.height)
                        .arg(previewDialog.host.preview.imageInfo.format).arg(Format.storageBytes(previewDialog.host.preview.imageInfo.fileBytes)) : ""
                }
                MallowLabel {
                    theme: previewDialog.theme
                    objectName: "filesPreviewStatus"
                    Layout.fillWidth: true
                    Layout.minimumWidth: 0
                    visible: text.length > 0 && (!info || previewDialog.detailsExpanded)
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    readonly property var info: previewDialog.host.preview.imageInfo || null
                    text: previewDialog.host.preview.kind === "loading" ? qsTr("미리보기를 읽는 중…")
                        : previewDialog.host.preview.kind === "error" ? previewDialog.host.preview.message
                        : previewDialog.host.preview.kind === "image" && info
                            ? qsTr("원본(저장 방향) %1 × %2 px · %3")
                                .arg(previewDialog.host.preview.width).arg(previewDialog.host.preview.height).arg(info.aspectRatio)
                                + "\n" + qsTr("미리보기 %1 × %2 px").arg(info.previewWidth).arg(info.previewHeight)
                                + "\n" + (info.fileBytes < 1000
                                    ? qsTr("%1 · %2").arg(info.format).arg(Format.storageBytes(info.fileBytes))
                                    : qsTr("%1 · %2 (%3 B)").arg(info.format).arg(Format.storageBytes(info.fileBytes)).arg(info.fileBytes))
                                + "\n" + (info.previewHasAlpha ? qsTr("미리보기 알파 채널 있음") : qsTr("미리보기 알파 채널 없음"))
                                + " · " + (info.powerOfTwo ? qsTr("POT") : qsTr("NPOT"))
                        : previewDialog.host.preview.kind === "image" ? (previewDialog.host.preview.blendVersion
                            ? qsTr("Blender %1 · 저장된 썸네일 · %2 × %3 px").arg(previewDialog.host.preview.blendVersion)
                                .arg(previewDialog.host.preview.width).arg(previewDialog.host.preview.height)
                                + (previewDialog.host.preview.blendCompression ? " · " + previewDialog.host.preview.blendCompression.toUpperCase() : "")
                            : qsTr("%1 × %2 px · 축소 미리보기").arg(previewDialog.host.preview.width).arg(previewDialog.host.preview.height))
                        : previewDialog.host.preview.truncated ? qsTr("앞부분 64 KiB만 표시합니다.") : ""
                    Accessible.description: info ? qsTr("POT는 원본의 두 변이 모두 2의 거듭제곱임을 뜻합니다. 알파 채널 유무는 미리보기 기준입니다.") : ""
                }
                GridLayout {
                    id: appearanceControls
                    objectName: "filesPreviewAppearanceControls"
                    visible: previewDialog.host.preview.kind === "image"
                    Layout.fillWidth: true
                    columnSpacing: 8
                    rowSpacing: 4
                    // Decide with all possible labels, not the current label:
                    // channel progress or selection must not resize the viewport.
                    Text {
                        id: channelLabels
                        visible: false
                        font: channelButton.font
                        textFormat: Text.PlainText
                        text: channelButton.names.map(name => qsTr("채널: %1").arg(name))
                            .concat([qsTr("채널 준비 중…")]).join("\n")
                    }
                    Text {
                        id: backdropLabels
                        visible: false
                        font: backdropButton.font
                        textFormat: Text.PlainText
                        text: [qsTr("배경: 체크무늬"), qsTr("배경: 밝게"), qsTr("배경: 어둡게")].join("\n")
                    }
                    readonly property real channelWidth: Math.max(previewDialog.theme.target,
                        Math.ceil(channelLabels.implicitWidth) + channelButton.leftPadding + channelButton.rightPadding)
                    readonly property real backdropWidth: Math.max(previewDialog.theme.target,
                        Math.ceil(backdropLabels.implicitWidth) + backdropButton.leftPadding + backdropButton.rightPadding)
                    columns: !channelButton.visible || viewTools.width >=
                        channelWidth + backdropWidth + columnSpacing ? 2 : 1
                    MallowButton {
                        id: channelButton
                        objectName: "filesPreviewChannelMode"
                        theme: previewDialog.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: appearanceControls.channelWidth
                        visible: previewDialog.host.preview.kind === "image" && !previewDialog.host.preview.blendVersion
                        enabled: previewImage.previewReady && !previewDialog.host.previewBusy
                            && (!previewDialog.refinedSelected || !previewDialog.host.preview.refinedSource
                                || refinedImage.status === Image.Ready)
                        readonly property var modes: ["rgba", "r", "g", "b", "a"]
                        readonly property var names: [qsTr("컬러 (RGBA)"), "R", "G", "B", qsTr("알파 (A)")]
                        readonly property int modeIndex: Math.max(0, modes.indexOf(previewDialog.host.preview.channelMode || "rgba"))
                        text: previewDialog.host.previewBusy && !previewDialog.host.preview.refining
                            ? qsTr("채널 준비 중…") : qsTr("채널: %1").arg(names[modeIndex])
                        Accessible.description: qsTr("컬러와 개별 R, G, B, 알파 채널을 순서대로 표시합니다. 이미지 영역에서 C, R, G, B, A 키로 직접 선택할 수 있습니다.")
                        onClicked: previewDialog.host.requestPreviewChannel(modes[(modeIndex + 1) % modes.length])
                    }
                    MallowButton {
                        id: backdropButton
                        objectName: "filesPreviewBackgroundMode"
                        theme: previewDialog.theme
                        Layout.fillWidth: true
                        Layout.preferredWidth: appearanceControls.backdropWidth
                        Layout.columnSpan: channelButton.visible ? 1 : appearanceControls.columns
                        visible: previewDialog.host.preview.kind === "image"
                        enabled: previewImage.previewReady
                        text: previewDialog.imageBackgroundMode === 0 ? qsTr("배경: 체크무늬")
                            : previewDialog.imageBackgroundMode === 1 ? qsTr("배경: 밝게") : qsTr("배경: 어둡게")
                        Accessible.description: qsTr("이미지 뒤의 배경을 체크무늬, 밝은색, 어두운색 순서로 바꿉니다.")
                        onClicked: previewDialog.imageBackgroundMode = (previewDialog.imageBackgroundMode + 1) % 3
                    }
                }
                MallowButton {
                    objectName: "filesPreviewQualityMode"
                    theme: previewDialog.theme
                    Layout.fillWidth: true
                    visible: previewDialog.host.preview.kind === "image"
                        && !!previewDialog.host.preview.imageInfo && !!previewDialog.host.preview.imageInfo.sampling
                    enabled: !previewDialog.host.previewBusy && !!previewDialog.host.preview.refinedSource
                        && refinedImage.status === Image.Ready
                    text: previewDialog.refinedSelected ? qsTr("품질: 선명하게") : qsTr("품질: 빠르게")
                    Accessible.description: qsTr("빠른 미리보기와 영역 평균 미리보기를 전환합니다. 확대 배율과 위치는 유지합니다.")
                    onClicked: previewDialog.host.requestPreviewQuality(previewDialog.refinedSelected ? "fast" : "refined")
                }
                MallowLabel {
                    objectName: "filesPreviewSampling"
                    theme: previewDialog.theme
                    Layout.fillWidth: true
                    visible: previewDialog.host.preview.kind === "image"
                        && !!previewDialog.host.preview.imageInfo && !!previewDialog.host.preview.imageInfo.sampling
                    wrapMode: Text.NoWrap
                    elide: Text.ElideRight
                    text: previewDialog.host.preview.refining
                        || (previewDialog.refinedSelected && refinedImage.status === Image.Loading)
                        ? qsTr("최근접 · 품질 개선 중…")
                        : previewDialog.host.preview.refinementFailed ? qsTr("최근접 · 품질 개선 실패")
                        : previewDialog.refinedSelected && refinedImage.status === Image.Error
                            ? qsTr("최근접 · 고품질 표시 실패")
                        : previewDialog.refinedSelected && previewDialog.host.preview.imageInfo
                            && previewDialog.host.preview.imageInfo.sampling === "box"
                            ? qsTr("영역 평균") : qsTr("최근접 샘플링")
                }
                MallowLabel {
                    theme: previewDialog.theme
                    Layout.fillWidth: true
                    visible: previewDialog.host.preview.kind === "image" && text.length > 0
                    text: previewDialog.host.preview.channelError || ""
                    textFormat: Text.PlainText
                }
                GridLayout {
                    id: zoomControls
                    objectName: "filesPreviewZoomControls"
                    visible: previewDialog.host.preview.kind === "image"
                    Layout.fillWidth: true
                    columnSpacing: 4
                    rowSpacing: 4
                    // Measure via the same Text renderer as MallowButton, including
                    // fallback glyphs. The current zoom must not change the layout.
                    Text {
                        id: fitLabels
                        visible: false
                        font: zoomFitButton.font
                        textFormat: Text.PlainText
                        text: [100, 150, 200, 250, 300, 350, 400]
                            .map(percent => qsTr("맞춤 %1%").arg(percent)).join("\n")
                    }
                    readonly property real fitLabelWidth: Math.max(previewDialog.theme.target,
                        Math.ceil(fitLabels.implicitWidth) + zoomFitButton.leftPadding + zoomFitButton.rightPadding)
                    columns: viewTools.width >= pixelFilterButton.implicitWidth
                        + zoomOutButton.implicitWidth + fitLabelWidth + zoomInButton.implicitWidth
                        + 3 * columnSpacing ? 4 : 2
                    MallowButton {
                        id: pixelFilterButton
                        objectName: "filesPreviewPixelFilter"
                        theme: previewDialog.theme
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
                        theme: previewDialog.theme
                        text: "−"
                        Accessible.name: qsTr("이미지 축소")
                        enabled: previewImage.previewReady && previewViewport.zoom > 1
                        onClicked: previewViewport.setZoom(previewViewport.zoom - 0.5)
                    }
                    MallowButton {
                        id: zoomFitButton
                        objectName: "filesPreviewZoomFit"
                        theme: previewDialog.theme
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
                        theme: previewDialog.theme
                        text: "+"
                        Accessible.name: qsTr("이미지 확대")
                        enabled: previewImage.previewReady && previewViewport.zoom < 4
                        onClicked: previewViewport.setZoom(previewViewport.zoom + 0.5)
                    }
                }
            }
        }
        ScrollView {
            visible: previewDialog.host.preview.kind === "text"
            Layout.fillWidth: true
            Layout.fillHeight: true
            contentWidth: availableWidth
            clip: true
            MallowTextArea {
                objectName: "filesPreviewText"
                theme: previewDialog.theme
                readOnly: true
                textFormat: TextEdit.PlainText
                text: previewDialog.host.preview.text || ""
                Accessible.name: qsTr("읽기 전용 파일 미리보기")
            }
        }
        Flickable {
            id: previewViewport
            objectName: "filesPreviewViewport"
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: previewDialog.theme.target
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
            visible: previewImage.previewReady
            activeFocusOnTab: true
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
                    return previewDialog.host.requestPreviewChannel(mode)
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
                border.color: previewDialog.theme.accent
                Accessible.ignored: true
                Rectangle {
                    anchors.fill: parent
                    anchors.margins: 2
                    color: "transparent"
                    border.width: 1
                    border.color: previewDialog.theme.view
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
                    source: previewDialog.host.preview.source || ""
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
                    source: previewDialog.host.preview.refinedSource || ""
                    smooth: !previewDialog.pixelated
                    cache: false
                    visible: previewDialog.refinedSelected && status === Image.Ready
                        && source.toString().length > 0 && !channelImage.visible
                    Accessible.name: qsTr("고품질 이미지 미리보기")
                }
                Image {
                    id: channelImage
                    objectName: "filesPreviewChannelImage"
                    anchors.fill: parent
                    fillMode: Image.PreserveAspectFit
                    source: previewDialog.host.preview.channelSource || ""
                    smooth: !previewDialog.pixelated
                    cache: false
                    visible: status === Image.Ready && source.toString().length > 0
                    Accessible.name: qsTr("선택한 이미지 채널")
                }
            }
        }
        Item {
            Layout.fillHeight: true
            visible: previewDialog.host.preview.kind !== "text" && previewDialog.host.preview.kind !== "image"
        }
    }
}
