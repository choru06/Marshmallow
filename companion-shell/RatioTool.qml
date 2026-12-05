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
    readonly property var result: MathTools.resize(sourceWidth.text, sourceHeight.text, targetSize.text, axis)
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
            label: "새 크기의 기준 축"
            Layout.fillWidth: false
            Layout.preferredWidth: 128
            model: [{id: "width", label: "가로"}, {id: "height", label: "세로"}]
            currentIndex: tool.axis === "width" ? 0 : 1
            onActivated: index => tool.axis = index === 0 ? "width" : "height"
        }
        ToolField {
            id: targetSize
            objectName: "ratioTarget"
            theme: tool.theme
            label: tool.axis === "width" ? "새 가로 (px)" : "새 세로 (px)"
            text: "1280"
            inputMethodHints: Qt.ImhDigitsOnly
        }
    }
    ToolResult {
        objectName: "ratioResult"
        theme: tool.theme
        valid: tool.result.ok
        value: valid ? tool.result.text + " px" : ""
        copyValue: valid ? tool.result.text : ""
        error: tool.result.error || ""
        detail: valid ? tool.result.ratio + " · " + tool.result.scale + "%"
            + (tool.result.rounded ? " · " + tool.result.exact + " px에서 반올림" : "") : ""
        onCopyRequested: text => tool.copyRequested(text)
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
