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

    ToolLabel { theme: tool.theme; heading: true; text: "비율을 유지하며 크기 바꾸기" }
    ToolLabel { theme: tool.theme; text: "원래 가로 × 세로" }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ToolField { id: sourceWidth; objectName: "ratioWidth"; theme: tool.theme; label: "원래 가로"; text: "1920"; inputMethodHints: Qt.ImhDigitsOnly }
        Text { text: "×"; color: tool.theme.secondary; font.pixelSize: 20 }
        ToolField { id: sourceHeight; objectName: "ratioHeight"; theme: tool.theme; label: "원래 세로"; text: "1080"; inputMethodHints: Qt.ImhDigitsOnly }
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: [["1:1", "1", "1"], ["4:3", "4", "3"], ["16:9", "16", "9"], ["9:16", "9", "16"]]
            TouchButton {
                required property var modelData
                theme: tool.theme
                text: modelData[0]
                label: modelData[0] + " 비율 사용"
                onClicked: { sourceWidth.text = modelData[1]; sourceHeight.text = modelData[2]; }
            }
        }
    }
    TouchButton {
        objectName: "rotateRatio"
        theme: tool.theme
        Layout.fillWidth: true
        text: "가로·세로 맞바꾸기"
        onClicked: { const old = sourceWidth.text; sourceWidth.text = sourceHeight.text; sourceHeight.text = old; }
    }
    ToolChoice {
        objectName: "ratioAxis"
        theme: tool.theme
        label: "새 크기의 기준 축"
        model: [{id: "width", label: "새 가로를 기준으로"}, {id: "height", label: "새 세로를 기준으로"}]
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
    ToolResult {
        objectName: "ratioResult"
        theme: tool.theme
        valid: tool.result.ok
        value: valid ? tool.result.text + " px" : ""
        copyValue: valid ? tool.result.text : ""
        error: tool.result.error || ""
        detail: valid ? "원본 비율 " + tool.result.ratio + " · 입력 크기의 " + tool.result.scale + "%"
            + (tool.result.rounded ? "\n반대쪽 크기 " + tool.result.exact + " px를 정수로 반올림했습니다." : "") : ""
        onCopyRequested: text => tool.copyRequested(text)
    }
    ToolLabel { theme: tool.theme; heading: true; text: "백분율 계산" }
    ToolChoice {
        id: percentMode
        objectName: "percentMode"
        theme: tool.theme
        label: "백분율 계산 방식"
        model: [{id: "part", label: "전체의 몇 %"}, {id: "change", label: "이전 값 → 이후 값 증감률"}, {id: "discount", label: "할인 후 값"}]
    }
    ToolLabel { theme: tool.theme; text: percentMode.currentValue === "change" ? "이전 값" : "전체 값" }
    ToolField { id: percentBase; objectName: "percentBase"; theme: tool.theme; label: percentMode.currentValue === "change" ? "이전 값" : "전체 값"; text: "200"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
    ToolLabel { theme: tool.theme; text: percentMode.currentValue === "change" ? "이후 값" : "비율 (%)" }
    ToolField { id: percentAmount; objectName: "percentAmount"; theme: tool.theme; label: percentMode.currentValue === "change" ? "이후 값" : "비율 (%)"; text: "25"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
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
