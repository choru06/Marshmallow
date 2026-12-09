// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools
import "TextureMath.js" as TextureMath

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property string axis: "width"
    property bool allowUpscale: false
    property bool textureOpen: false
    property bool textureMipmaps: false
    readonly property bool fitting: axis === "fit"
    readonly property bool scaling: axis === "scale"
    readonly property bool cropping: axis === "crop"
    readonly property var result: cropping
        ? MathTools.centerCrop(sourceWidth.text, sourceHeight.text, cropWidth.text, cropHeight.text)
        : fitting
        ? MathTools.fitSize(sourceWidth.text, sourceHeight.text, maxWidth.text, maxHeight.text, allowUpscale)
        : scaling ? MathTools.scaleSize(sourceWidth.text, sourceHeight.text, scaleAmount.text)
        : MathTools.resize(sourceWidth.text, sourceHeight.text, targetSize.text, axis)
    readonly property var pixels: MathTools.pixelSummary(sourceWidth.text, sourceHeight.text, result)
    readonly property bool cropComposing: sourceWidth.inputMethodComposing || sourceHeight.inputMethodComposing
        || cropWidth.inputMethodComposing || cropHeight.inputMethodComposing
    readonly property var percentage: MathTools.percent(percentBase.text, percentAmount.text, percentMode.currentValue || "part")

    ToolLabel { theme: tool.theme; text: "원래 크기 (가로 × 세로)" }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ToolField { id: sourceWidth; objectName: "ratioWidth"; theme: tool.theme; label: "원래 가로"; text: "1920"; inputMethodHints: Qt.ImhDigitsOnly }
        Text { text: "×"; color: tool.theme.secondary; font.family: tool.theme.fontFamily; font.pixelSize: 20; Accessible.ignored: true }
        ToolField { id: sourceHeight; objectName: "ratioHeight"; theme: tool.theme; label: "원래 세로"; text: "1080"; inputMethodHints: Qt.ImhDigitsOnly }
        TouchButton {
            objectName: "rotateRatio"
            theme: tool.theme
            Layout.preferredWidth: 52
            baseHeight: 52
            symbol: "swap"
            label: "가로와 세로 맞바꾸기"
            onClicked: { const old = sourceWidth.text; sourceWidth.text = sourceHeight.text; sourceHeight.text = old; }
        }
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: [["1:1", "1", "1"], ["4:3", "4", "3"], ["16:9", "16", "9"], ["9:16", "9", "16"]]
            TouchButton {
                required property var modelData
                theme: tool.theme
                plain: true
                text: modelData[0]
                label: modelData[0] + " 비율 사용"
                onClicked: { sourceWidth.text = modelData[1]; sourceHeight.text = modelData[2]; }
            }
        }
    }
    ToolLabel { theme: tool.theme; text: "새 크기" }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ToolChoice {
            objectName: "ratioAxis"
            theme: tool.theme
            label: "새 크기의 계산 방식"
            Layout.fillWidth: tool.fitting || tool.cropping
            Layout.preferredWidth: 128
            model: [{id: "width", label: "가로"}, {id: "height", label: "세로"}, {id: "fit", label: "영역 맞춤"}, {id: "scale", label: "배율 (%)"}, {id: "crop", label: "중앙 자르기"}]
            currentIndex: ["width", "height", "fit", "scale", "crop"].indexOf(tool.axis)
            onActivated: index => tool.axis = ["width", "height", "fit", "scale", "crop"][index]
        }
        ToolField {
            id: targetSize
            objectName: "ratioTarget"
            visible: !tool.fitting && !tool.scaling && !tool.cropping
            theme: tool.theme
            label: tool.axis === "width" ? "새 가로 (px)" : "새 세로 (px)"
            text: "1280"
            inputMethodHints: Qt.ImhDigitsOnly
        }
        ToolField {
            id: scaleAmount
            objectName: "ratioScale"
            visible: tool.scaling
            theme: tool.theme
            label: "원래 크기의 배율 (%)"
            text: "50"
            inputMethodHints: Qt.ImhFormattedNumbersOnly
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: tool.fitting
        spacing: 8
        ToolLabel { theme: tool.theme; text: "최대 크기 (가로 × 세로)" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolField { id: maxWidth; objectName: "ratioMaxWidth"; theme: tool.theme; label: "최대 가로 (px)"; text: "1024"; inputMethodHints: Qt.ImhDigitsOnly }
            Text { text: "×"; color: tool.theme.secondary; font.family: tool.theme.fontFamily; font.pixelSize: 20; Accessible.ignored: true }
            ToolField { id: maxHeight; objectName: "ratioMaxHeight"; theme: tool.theme; label: "최대 세로 (px)"; text: "1024"; inputMethodHints: Qt.ImhDigitsOnly }
        }
        TouchButton {
            objectName: "ratioAllowUpscale"
            theme: tool.theme
            Layout.fillWidth: true
            text: tool.allowUpscale ? "✓ 작은 원본 확대 허용" : "작은 원본 확대 허용"
            plain: !tool.allowUpscale
            accent: tool.allowUpscale
            Accessible.role: Accessible.CheckBox
            Accessible.checkable: true
            Accessible.checked: tool.allowUpscale
            onClicked: tool.allowUpscale = !tool.allowUpscale
        }
        ToolLabel { theme: tool.theme; text: "잘라내지 않고 최대 크기 안에 맞춥니다." }
    }
    ColumnLayout {
        visible: tool.cropping
        Layout.fillWidth: true
        spacing: 8
        ToolLabel { theme: tool.theme; text: "자를 비율 (가로 : 세로)" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolField { id: cropWidth; objectName: "ratioCropWidth"; theme: tool.theme; label: "자를 비율 가로"; text: "1"; inputMethodHints: Qt.ImhDigitsOnly }
            Text { text: ":"; color: tool.theme.secondary; font.family: tool.theme.fontFamily; font.pixelSize: 20; Accessible.ignored: true }
            ToolField { id: cropHeight; objectName: "ratioCropHeight"; theme: tool.theme; label: "자를 비율 세로"; text: "1"; inputMethodHints: Qt.ImhDigitsOnly }
        }
        Flow {
            Layout.fillWidth: true
            spacing: 6
            Repeater {
                model: [[1,1],[4,3],[16,9],[9,16],[3,2],[2,3]]
                TouchButton {
                    required property var modelData
                    objectName: "ratioCropPreset_" + modelData.join("_")
                    theme: tool.theme
                    plain: true
                    text: modelData.join(":")
                    label: text + " 자르기 비율"
                    onClicked: { cropWidth.text = String(modelData[0]); cropHeight.text = String(modelData[1]); }
                }
            }
        }
        ToolLabel { theme: tool.theme; text: "원본 안에서 정확한 비율을 이루는 최대 정수 픽셀 영역을 구합니다. 파일은 변경하지 않습니다." }
    }
    // The two non-crop panels share the same scale, so a size comparison
    // cannot make a much smaller result look equal to the source.
    Rectangle {
        id: sizePreview
        objectName: tool.cropping ? "ratioCropPreview" : "ratioSizePreview"
        visible: tool.visible && tool.result.ok
        Layout.fillWidth: true
        implicitHeight: previewContent.implicitHeight + 24
        radius: tool.theme.radius
        color: tool.theme.card
        readonly property var geometry: visible ? MathTools.ratioPreviewGeometry(canvas.width, canvas.height,
            MathTools.number(sourceWidth.text), MathTools.number(sourceHeight.text), tool.result,
            tool.fitting ? {width: MathTools.number(maxWidth.text), height: MathTools.number(maxHeight.text)} : null) : null
        Accessible.role: Accessible.StaticText
        Accessible.name: !visible ? "" : tool.cropping
            ? tool.result.text + " px 자르기 미리보기, " + tool.result.boundsText
            : "원본 " + MathTools.number(sourceWidth.text) + " × " + MathTools.number(sourceHeight.text)
                + " px, 결과 " + tool.result.text + " px"
                + (tool.fitting ? ", 최대 영역 " + MathTools.number(maxWidth.text) + " × " + MathTools.number(maxHeight.text) + " px" : "")
        ColumnLayout {
            id: previewContent
            anchors.fill: parent
            anchors.margins: 12
            spacing: 6
            Text {
                Layout.fillWidth: true
                text: tool.cropping ? "원본 안의 자르기 영역" : tool.fitting ? "원본 · 최대 영역과 결과" : "원본 · 결과"
                textFormat: Text.PlainText
                color: tool.theme.secondary
                font.family: tool.theme.fontFamily
                font.pixelSize: tool.theme.typeScale.caption
                wrapMode: Text.Wrap
                Accessible.ignored: true
            }
            Item {
                id: canvas
                objectName: "ratioPreviewCanvas"
                Layout.fillWidth: true
                Layout.preferredHeight: 120
                clip: true
                Accessible.ignored: true
                Rectangle {
                    id: originalOutline
                    objectName: "ratioPreviewSource"
                    readonly property var rect: sizePreview.geometry ? sizePreview.geometry.source : null
                    visible: !!rect && sizePreview.geometry?.legible === true
                    x: rect ? rect.x : 0; y: rect ? rect.y : 0
                    width: rect ? rect.width : 0; height: rect ? rect.height : 0
                    color: tool.theme.tint
                    border.color: tool.theme.secondary
                    border.width: tool.theme.highContrast === true ? 2 : 1
                }
                Rectangle {
                    objectName: "ratioFitBounds"
                    readonly property var rect: sizePreview.geometry ? sizePreview.geometry.limit : null
                    visible: !!rect && sizePreview.geometry?.legible === true
                    x: rect ? rect.x : 0; y: rect ? rect.y : 0
                    width: rect ? rect.width : 0; height: rect ? rect.height : 0
                    color: "transparent"
                    border.color: tool.theme.secondary
                    border.width: tool.theme.highContrast === true ? 2 : 1
                }
                Rectangle {
                    objectName: tool.cropping ? "ratioCropArea" : "ratioPreviewOutput"
                    readonly property var rect: sizePreview.geometry ? sizePreview.geometry.output : null
                    visible: !!rect && sizePreview.geometry?.legible === true
                    x: rect ? rect.x : 0; y: rect ? rect.y : 0
                    width: rect ? rect.width : 0; height: rect ? rect.height : 0
                    color: tool.theme.paper
                    border.color: tool.theme.berry
                    border.width: Math.min(2, width/2, height/2)
                }
                Text {
                    anchors.centerIn: parent
                    width: parent.width
                    visible: !sizePreview.geometry || !sizePreview.geometry.legible
                    text: "비율 차이가 커서 도형 대신 아래의 정확한 수치를 확인하세요."
                    color: tool.theme.secondary
                    font.family: tool.theme.fontFamily
                    font.pixelSize: tool.theme.typeScale.caption
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    Accessible.ignored: true
                }
            }
            Text {
                Layout.fillWidth: true
                text: tool.cropping ? "안쪽 윤곽 = 남기는 영역 · 나머지 = 잘리는 영역"
                    : tool.fitting ? "왼쪽 원본 · 오른쪽 결과와 최대 영역 · 같은 축척"
                    : "왼쪽 원본 · 오른쪽 결과 · 같은 축척"
                textFormat: Text.PlainText
                color: tool.theme.secondary
                font.family: tool.theme.fontFamily
                font.pixelSize: tool.theme.typeScale.caption
                wrapMode: Text.Wrap
                Accessible.ignored: true
            }
        }
    }
    ToolResult {
        objectName: "ratioResult"
        theme: tool.theme
        valid: tool.result.ok
        value: valid ? tool.result.text + " px" : ""
        copyValue: valid ? tool.result.text : ""
        error: tool.result.error || ""
        detail: valid ? (tool.cropping ? tool.result.ratio + " · " + tool.result.boundsText
            : tool.result.ratio + " · " + tool.result.scale + "%"
            + (tool.fitting ? " · " + (tool.result.limitingAxis === "original" ? "원본 유지"
                : tool.result.limitingAxis === "width" ? "가로 기준" : "세로 기준") : "")
            + (tool.result.rounded ? " · " + tool.result.exact + " px에서 반올림" : ""))
            + (tool.pixels ? "\n전체 픽셀: " + tool.pixels.text : "") : ""
        onCopyRequested: text => tool.copyRequested(text)
    }
    TouchButton {
        id: coordinateCopy
        objectName: "ratioCopyCropCoordinates"
        theme: tool.theme
        visible: tool.cropping && tool.result.ok
        enabled: snapshot !== ""
        Layout.fillWidth: true
        plain: true
        property bool held: false
        property bool invalidated: false
        property bool retry: false
        property string pressedSnapshot: ""
        readonly property string snapshot: tool.cropping && tool.result.ok && visible && tool.visible && tool.enabled && !tool.cropComposing
            && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
            ? tool.result.sourceWidth + "x" + tool.result.sourceHeight + ":" + tool.result.coordinates : ""
        onSnapshotChanged: {
            if (held && snapshot !== pressedSnapshot) invalidated = true;
            if (!snapshot) retry = false;
        }
        function clearPress() { held = false; invalidated = false; pressedSnapshot = ""; }
        onPressed: { pressedSnapshot = snapshot; invalidated = !snapshot; held = true; retry = false; }
        onCanceled: clearPress()
        text: retry ? "자르기 좌표 다시 복사" : "자르기 좌표 복사"
        label: visible ? text + ", " + tool.result.coordinates : text
        onClicked: {
            const expected = held ? pressedSnapshot : snapshot;
            const accepted = !invalidated && expected !== "" && expected === snapshot;
            clearPress();
            retry = !accepted && snapshot !== "";
            if (accepted && expected === snapshot) tool.copyRequested(tool.result.coordinates);
        }
    }
    TouchButton {
        objectName: "ratioTextureToggle"
        theme: tool.theme
        Layout.fillWidth: true
        plain: !tool.textureOpen
        accent: tool.textureOpen
        text: tool.textureOpen ? "텍스처 용량 접기" : "텍스처 용량 계산"
        Accessible.role: Accessible.CheckBox
        Accessible.checkable: true
        Accessible.checked: tool.textureOpen
        onClicked: tool.textureOpen = !tool.textureOpen
    }
    ColumnLayout {
        id: texturePanel
        visible: tool.textureOpen
        Layout.fillWidth: true
        spacing: 8
        readonly property string kind: textureKind.currentValue || "2d"
        readonly property string formatId: kind === "volume" ? "raw" : textureFormat.currentValue || "raw"
        readonly property bool raw: formatId === "raw"
        readonly property var block: raw ? null : TextureMath.blockFormat(formatId)
        readonly property var estimate: visible && tool.result.ok
            ? TextureMath.estimateTexture(tool.result.width,tool.result.height,
                kind === "volume" ? MathTools.number(textureDepth.text) : 1, kind, formatId,
                Number(textureChannels.currentValue),Number(textureBits.currentValue),
                tool.textureMipmaps,MathTools.number(textureCount.text)) : null
        ToolLabel { theme: tool.theme; heading: true; text: "텍스처 데이터 용량" }
        ToolLabel {
            theme: tool.theme
            text: tool.result.ok ? "계산된 크기: " + tool.result.text + " px" : "먼저 올바른 크기를 계산하세요."
        }
        ToolChoice {
            id: textureKind
            objectName: "textureKind"
            theme: tool.theme
            label: "텍스처 종류"
            model: [{id:"2d",label:"2D 텍스처"},{id:"cube",label:"큐브맵 · 6면"},
                {id:"volume",label:"3D 볼륨 · 비압축"}]
            currentIndex: 0
        }
        ToolLabel {
            theme: tool.theme
            visible: texturePanel.kind === "volume"
            text: "깊이 (텍셀) · 밉맵마다 세 축 모두 절반으로 감소"
        }
        ToolField {
            id: textureDepth
            objectName: "textureDepth"
            visible: texturePanel.kind === "volume"
            theme: tool.theme
            label: "볼륨 깊이 (텍셀, 1~10000000)"
            text: "1"
            inputMethodHints: Qt.ImhDigitsOnly
        }
        ToolLabel {
            theme: tool.theme
            visible: texturePanel.kind === "cube"
            text: "정사각형 한 면의 크기로 6면 전체를 계산합니다."
        }
        ToolChoice {
            id: textureFormat
            visible: texturePanel.kind !== "volume"
            objectName: "textureFormat"
            theme: tool.theme
            label: "텍스처 저장 형식"
            model: [{id:"raw",label:"비압축"}].concat(TextureMath.blockFormats)
            currentIndex: 0
        }
        ToolChoice {
            id: textureChannels
            visible: texturePanel.raw
            objectName: "textureChannels"
            theme: tool.theme
            label: "채널 수"
            model: [{id:"1",label:"R · 1채널"},{id:"2",label:"RG · 2채널"},
                {id:"3",label:"RGB · 3채널"},{id:"4",label:"RGBA · 4채널"}]
            currentIndex: 3
        }
        ToolChoice {
            id: textureBits
            visible: texturePanel.raw
            objectName: "textureBits"
            theme: tool.theme
            label: "채널당 비트"
            model: [{id:"8",label:"8비트 / 채널"},{id:"16",label:"16비트 / 채널"},{id:"32",label:"32비트 / 채널"}]
        }
        ToolField {
            id: textureCount
            objectName: "textureCount"
            theme: tool.theme
            label: texturePanel.kind === "cube" ? "큐브맵 수 (1~1000)" : texturePanel.kind === "volume" ? "볼륨 수 (1~1000)" : "같은 크기·형식 텍스처 수 (1~1000)"
            text: "1"
            inputMethodHints: Qt.ImhDigitsOnly
        }
        TouchButton {
            objectName: "textureMipmaps"
            theme: tool.theme
            Layout.fillWidth: true
            plain: !tool.textureMipmaps
            accent: tool.textureMipmaps
            text: tool.textureMipmaps ? "✓ 전체 밉맵 포함" : "전체 밉맵 포함"
            Accessible.role: Accessible.CheckBox
            Accessible.checkable: true
            Accessible.checked: tool.textureMipmaps
            onClicked: tool.textureMipmaps = !tool.textureMipmaps
        }
        ToolResult {
            objectName: "textureResult"
            theme: tool.theme
            valid: texturePanel.estimate !== null
            value: valid ? TextureMath.displayBytes(texturePanel.estimate.totalBytes) : ""
            detail: valid ? texturePanel.estimate.totalBytes + " B · 텍스처당 "
                + TextureMath.displayBytes(texturePanel.estimate.textureBytes) + " · "
                + texturePanel.estimate.levels + " 레벨" : ""
            copyValue: valid ? String(texturePanel.estimate.totalBytes) : ""
            copyLabel: "텍스처 전체 바이트 수 복사"
            error: !tool.result.ok ? "먼저 올바른 크기를 계산하세요."
                : texturePanel.kind === "cube" && tool.result.width !== tool.result.height ? "큐브맵은 가로와 세로가 같아야 합니다."
                : "텍스처 수·깊이와 계산 범위를 확인하세요."
            onCopyRequested: text => tool.copyRequested(text)
        }
        ToolLabel {
            theme: tool.theme
            text: texturePanel.raw ? "행 정렬·GPU 패딩·드라이버 오버헤드를 제외한 비압축 픽셀 데이터입니다. 실제 VRAM 또는 파일 용량과 다를 수 있습니다."
                : texturePanel.block ? texturePanel.block.w+"×"+texturePanel.block.h+" 텍셀당 "+texturePanel.block.bytes
                    +"바이트. 각 밉 레벨의 불완전한 블록도 전체 블록으로 계산합니다. GPU 형식 지원, API 크기 제한, 행 정렬 및 드라이버 오버헤드는 별도입니다." : ""
        }
    }
    ToolLabel { theme: tool.theme; heading: true; text: "백분율"; Layout.topMargin: 8 }
    ToolChoice {
        id: percentMode
        objectName: "percentMode"
        theme: tool.theme
        label: "백분율 계산 방식"
        model: [{id: "part", label: "전체의 몇 %"}, {id: "change", label: "증감률"}, {id: "discount", label: "할인가"}]
    }
    ToolLabel { theme: tool.theme; text: percentMode.currentValue === "change" ? "이전 값" : percentMode.currentValue === "discount" ? "원래 값" : "전체 값" }
    ToolField { id: percentBase; objectName: "percentBase"; theme: tool.theme; label: percentMode.currentValue === "change" ? "이전 값" : percentMode.currentValue === "discount" ? "원래 값" : "전체 값"; text: "200"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
    ToolLabel { theme: tool.theme; text: percentMode.currentValue === "change" ? "이후 값" : percentMode.currentValue === "discount" ? "할인율 (%)" : "비율 (%)" }
    ToolField { id: percentAmount; objectName: "percentAmount"; theme: tool.theme; label: percentMode.currentValue === "change" ? "이후 값" : percentMode.currentValue === "discount" ? "할인율 (%)" : "비율 (%)"; text: "25"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
    ToolResult {
        objectName: "percentResult"
        theme: tool.theme
        valid: tool.percentage.ok
        value: valid ? tool.percentage.text + tool.percentage.suffix : ""
        copyValue: valid ? tool.percentage.text : ""
        error: tool.percentage.error || ""
        onCopyRequested: text => tool.copyRequested(text)
    }
}
