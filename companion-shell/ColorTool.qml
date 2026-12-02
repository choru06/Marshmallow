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
    readonly property var foreground: mode === "hex" ? MathTools.color(frontHex.text)
        : mode === "rgb" ? MathTools.rgbColor(red.text, green.text, blue.text)
        : MathTools.hslColor(hue.text, saturation.text, lightness.text)
    readonly property var backgroundColor: MathTools.color(backHex.text)
    readonly property var rgba: MathTools.rgba(foreground ? foreground.hex : "", opacityField.text)
    readonly property var result: MathTools.contrast(foreground ? foreground.hex : "", backHex.text, opacityField.text)
    readonly property string colorError: mode === "rgb" ? "RGB는 0~255 사이의 정수로 입력하세요."
        : mode === "hsl" ? "H에는 각도, S와 L에는 0~100 사이의 숫자를 입력하세요."
        : "글자 색은 #RGB 또는 #RRGGBB 형식으로 입력하세요."
    function switchMode(next) {
        if (next === mode || !["hex", "rgb", "hsl"].includes(next)) return;
        const current = foreground;
        // Do not replace an invalid edit with a stale, apparently valid color.
        if (next === "hex") frontHex.text = current ? current.hex : "";
        else if (next === "rgb") {
            red.text = current ? String(current.rgb[0]) : "";
            green.text = current ? String(current.rgb[1]) : "";
            blue.text = current ? String(current.rgb[2]) : "";
        } else {
            // Use the unrounded numeric channels, never the HSL display string.
            hue.text = current ? MathTools.format(current.hsl[0]) : "";
            saturation.text = current ? MathTools.format(current.hsl[1]) : "";
            lightness.text = current ? MathTools.format(current.hsl[2]) : "";
        }
        mode = next;
    }

    ToolLabel { theme: tool.theme; heading: true; text: "색상 코드와 글자 대비" }
    ToolChoice {
        objectName: "colorMode"
        theme: tool.theme
        label: "글자 색 입력 방식"
        model: [{id: "hex", label: "HEX로 입력"}, {id: "rgb", label: "RGB로 입력"}, {id: "hsl", label: "HSL로 입력"}]
        currentIndex: tool.mode === "hex" ? 0 : tool.mode === "rgb" ? 1 : 2
        onActivated: index => tool.switchMode(["hex", "rgb", "hsl"][index])
    }
    ToolLabel {
        theme: tool.theme
        text: tool.mode === "hex" ? "글자 색 · #RGB 또는 #RRGGBB"
            : tool.mode === "rgb" ? "글자 색 · R / G / B (각 0~255)"
            : "글자 색 · H는 각도, S·L은 %\n색상 각도는 360°마다 반복합니다."
    }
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
    ColumnLayout {
        Layout.fillWidth: true
        visible: tool.mode === "hsl"
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolLabel { theme: tool.theme; text: "H · 색상"; Layout.fillWidth: false; Layout.preferredWidth: 76 }
            ToolField { id: hue; objectName: "colorHue"; theme: tool.theme; label: "H 색상 각도"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolLabel { theme: tool.theme; text: "S · 채도"; Layout.fillWidth: false; Layout.preferredWidth: 76 }
            ToolField { id: saturation; objectName: "colorSaturation"; theme: tool.theme; label: "S 채도 퍼센트"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolLabel { theme: tool.theme; text: "L · 명도"; Layout.fillWidth: false; Layout.preferredWidth: 76 }
            ToolField { id: lightness; objectName: "colorLightness"; theme: tool.theme; label: "L 명도 퍼센트"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        }
    }
    ToolLabel { theme: tool.theme; text: "글자 불투명도 · 0~100%\n0%는 투명, 100%는 불투명합니다." }
    ToolField {
        id: opacityField
        objectName: "colorOpacity"
        theme: tool.theme
        label: "글자 불투명도 퍼센트"
        text: "100"
        maximumLength: 24
        inputMethodHints: Qt.ImhFormattedNumbersOnly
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
            objectName: "colorPreviewText"
            anchors.fill: parent
            anchors.margins: 20
            text: "마시멜로 Aa 123\n선택한 두 색의 미리보기"
            wrapMode: Text.Wrap
            // Qt Text quantizes its alpha channel. Preview the already-composed
            // 8-bit swatch so it agrees with the displayed/copyable result color.
            color: tool.result.ok ? tool.result.compositeHex : tool.theme.ink
            font.family: tool.theme.fontFamily
            font.variableAxes: tool.theme.fontAxes(Font.Bold)
            font.weight: Font.Bold
            font.pixelSize: 23
        }
    }
    ToolLabel {
        objectName: "colorContrast"
        theme: tool.theme
        heading: true
        text: tool.result.ok ? "대비 " + tool.result.text : !tool.foreground ? tool.colorError : tool.result.error
    }
    ToolLabel {
        objectName: "colorContrastLevels"
        theme: tool.theme
        visible: tool.result.ok
        text: tool.result.ok ? "일반 글자 AA (4.5:1): " + (tool.result.aa ? "충족" : "미달")
            + "\n큰 글자 AA (3:1): " + (tool.result.large ? "충족" : "미달")
            + "\n일반 글자 AAA (7:1): " + (tool.result.aaa ? "충족" : "미달") : ""
    }
    ToolLabel {
        objectName: "colorRoundingNotice"
        theme: tool.theme
        visible: tool.result.ok && tool.result.roundedBoundary > 0
        text: visible ? "표시값은 소수 둘째 자리로 반올림합니다. 실제 대비는 " + tool.result.roundedBoundary + ":1 미만이므로 이 기준에 미달합니다." : ""
    }
    ToolLabel {
        objectName: "colorComposite"
        theme: tool.theme
        visible: tool.result.ok
        text: tool.result.ok ? "배경에 합성한 글자 색 · " + tool.result.compositeHex + "\n합성색 코드는 8비트로 반올림해 표시합니다." : ""
    }
    ToolLabel {
        theme: tool.theme
        heading: true
        text: "원본 색 코드 · 불투명"
    }
    ToolLabel {
        objectName: "colorSourceCodes"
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
                objectName: "copyColor" + modelData
                theme: tool.theme
                enabled: !!tool.foreground
                text: modelData + " 복사"
                label: "원본 불투명 색 " + modelData + " 코드 복사"
                onClicked: tool.copyRequested(modelData === "HEX" ? tool.foreground.hex : modelData === "RGB" ? tool.foreground.rgbText : tool.foreground.hslText)
            }
        }
    }
    ToolLabel {
        objectName: "colorRgbaCode"
        theme: tool.theme
        text: "HEX·RGB·HSL에는 불투명도가 포함되지 않습니다."
            + (tool.rgba.ok ? "\n불투명도 포함 · " + tool.rgba.text : "")
    }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        TouchButton {
            objectName: "copyColorRGBA"
            theme: tool.theme
            enabled: tool.rgba.ok
            text: "RGBA 복사"
            label: "글자 불투명도를 포함한 RGBA 코드 복사"
            onClicked: tool.copyRequested(tool.rgba.text)
        }
        TouchButton {
            objectName: "copyColorComposite"
            theme: tool.theme
            enabled: tool.result.ok
            text: "합성 HEX 복사"
            label: "배경에 합성한 글자 색 HEX 복사"
            onClicked: tool.copyRequested(tool.result.compositeHex)
        }
    }
    ToolLabel {
        theme: tool.theme
        text: "원본 색은 8비트 sRGB로 변환합니다. HSL 표시는 소수 셋째 자리로 반올림합니다. 불투명 배경에 글자 색을 합성한 뒤 대비를 계산하며, 판정에는 반올림 전 값을 씁니다. 큰 글자는 일반 18pt 또는 굵은 14pt 이상입니다."
    }
}
