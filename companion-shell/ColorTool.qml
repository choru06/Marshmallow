// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property string mode: "hex"
    readonly property var foreground: mode === "hex" ? MathTools.color(frontHex.text) : MathTools.rgbColor(red.text, green.text, blue.text)
    readonly property var backgroundColor: MathTools.color(backHex.text)
    readonly property var result: MathTools.contrast(foreground ? foreground.hex : "", backHex.text)
    function switchMode(next) {
        if (next === mode) return;
        const current = foreground;
        if (current) {
            if (next === "hex") frontHex.text = current.hex;
            else { red.text = String(current.rgb[0]); green.text = String(current.rgb[1]); blue.text = String(current.rgb[2]); }
        }
        mode = next;
    }

    ToolLabel { theme: tool.theme; heading: true; text: "색상 코드와 글자 대비" }
    ToolChoice {
        objectName: "colorMode"
        theme: tool.theme
        label: "글자 색 입력 방식"
        model: [{id: "hex", label: "HEX로 입력"}, {id: "rgb", label: "RGB로 입력"}]
        currentIndex: tool.mode === "hex" ? 0 : 1
        onActivated: index => tool.switchMode(index === 0 ? "hex" : "rgb")
    }
    ToolLabel { theme: tool.theme; text: tool.mode === "hex" ? "글자 색 · #RGB 또는 #RRGGBB" : "글자 색 · R / G / B (각 0~255)" }
    ToolField {
        id: frontHex
        objectName: "colorForeground"
        visible: tool.mode === "hex"
        theme: tool.theme
        label: "글자 색 HEX"
        text: "#493239"
        maximumLength: 16
        inputMethodHints: Qt.ImhNoPredictiveText
    }
    RowLayout {
        Layout.fillWidth: true
        visible: tool.mode === "rgb"
        spacing: 8
        ToolField { id: red; objectName: "colorRed"; theme: tool.theme; label: "빨강 R"; text: "73"; inputMethodHints: Qt.ImhDigitsOnly }
        ToolField { id: green; objectName: "colorGreen"; theme: tool.theme; label: "초록 G"; text: "50"; inputMethodHints: Qt.ImhDigitsOnly }
        ToolField { id: blue; objectName: "colorBlue"; theme: tool.theme; label: "파랑 B"; text: "57"; inputMethodHints: Qt.ImhDigitsOnly }
    }
    ToolLabel { theme: tool.theme; text: "배경 색 · #RGB 또는 #RRGGBB" }
    ToolField {
        id: backHex
        objectName: "colorBackground"
        theme: tool.theme
        label: "배경 색 HEX"
        text: "#FFF8F8"
        maximumLength: 16
        inputMethodHints: Qt.ImhNoPredictiveText
    }
    Rectangle {
        objectName: "colorPreview"
        Layout.fillWidth: true
        implicitHeight: preview.implicitHeight + 40
        visible: tool.result.ok
        color: tool.backgroundColor ? tool.backgroundColor.hex : tool.theme.card
        radius: 20
        border.color: tool.theme.stroke
        Text {
            id: preview
            anchors.fill: parent
            anchors.margins: 20
            text: "마시멜로 Aa 123\n선택한 두 색의 미리보기"
            wrapMode: Text.Wrap
            color: tool.foreground ? tool.foreground.hex : tool.theme.ink
            font.family: tool.theme.fontFamily
            font.variableAxes: tool.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 23
        }
    }
    ToolLabel {
        theme: tool.theme
        heading: true
        text: tool.result.ok ? "대비 " + tool.result.text : tool.mode === "rgb" && !tool.foreground
            ? "RGB는 0~255 사이의 정수로 입력하세요." : tool.result.error
    }
    ToolLabel {
        theme: tool.theme
        visible: tool.result.ok
        text: tool.result.ok ? "일반 글자 AA (4.5:1): " + (tool.result.aa ? "충족" : "미달")
            + "\n큰 글자 AA (3:1): " + (tool.result.large ? "충족" : "미달")
            + "\n일반 글자 AAA (7:1): " + (tool.result.aaa ? "충족" : "미달") : ""
    }
    ToolLabel {
        theme: tool.theme
        visible: !!tool.foreground
        text: tool.foreground ? tool.foreground.hex + "\n" + tool.foreground.rgbText + "\n" + tool.foreground.hslText : ""
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: ["HEX", "RGB", "HSL"]
            TouchButton {
                required property string modelData
                theme: tool.theme
                enabled: !!tool.foreground
                text: modelData + " 복사"
                onClicked: tool.copyRequested(modelData === "HEX" ? tool.foreground.hex : modelData === "RGB" ? tool.foreground.rgbText : tool.foreground.hslText)
            }
        }
    }
    ToolLabel {
        theme: tool.theme
        text: "불투명 sRGB 두 색을 계산합니다. HSL은 정수로 반올림하며, 대비 판정은 반올림 전 값을 사용합니다. 큰 글자는 일반 18pt 또는 굵은 14pt 이상입니다."
    }
}
