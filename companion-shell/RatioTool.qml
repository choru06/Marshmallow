// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property string axis: "width"
    property bool allowUpscale: false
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
        Rectangle {
            id: cropPreview
            objectName: "ratioCropPreview"
            visible: tool.cropping && tool.result.ok
            Layout.fillWidth: true
            implicitHeight: 144
            radius: tool.theme.radius
            color: tool.theme.card
            readonly property real factor: visible ? Math.min(Math.max(0,width - 24)/tool.result.sourceWidth,120/tool.result.sourceHeight) : 0
            Accessible.role: Accessible.StaticText
            Accessible.name: visible ? tool.result.text + " px 자르기 미리보기, " + tool.result.boundsText : ""
            Rectangle {
                id: originalOutline
                anchors.centerIn: parent
                width: cropPreview.visible ? tool.result.sourceWidth * cropPreview.factor : 0
                height: cropPreview.visible ? tool.result.sourceHeight * cropPreview.factor : 0
                color: tool.theme.tint
                border.color: tool.theme.secondary
                border.width: 1
                Rectangle {
                    objectName: "ratioCropArea"
                    x: cropPreview.visible ? tool.result.left * cropPreview.factor : 0
                    y: cropPreview.visible ? tool.result.top * cropPreview.factor : 0
                    width: cropPreview.visible ? tool.result.width * cropPreview.factor : 0
                    height: cropPreview.visible ? tool.result.height * cropPreview.factor : 0
                    color: tool.theme.paper
                    border.color: tool.theme.berry
                    border.width: 2
                }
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
        objectName: "ratioCopyCropCoordinates"
        theme: tool.theme
        visible: tool.cropping && tool.result.ok
        enabled: visible
        Layout.fillWidth: true
        plain: true
        text: "자르기 좌표 복사"
        label: visible ? text + ", " + tool.result.coordinates : text
        onClicked: if (tool.cropping && tool.result.ok) tool.copyRequested(tool.result.coordinates)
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
