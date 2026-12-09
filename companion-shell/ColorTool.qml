// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ToolMath.js" as MathTools
import "ColorPreview.js" as Preview
import "SettingIntent.js" as Intent

ToolPage {
    id: tool
    required property var theme
    signal copyRequested(string text)
    property string mode: "hex"
    readonly property var foreground: mode === "hex" ? MathTools.colorCode(frontHex.text)
        : mode === "rgb" ? MathTools.rgbColor(red.text, green.text, blue.text)
        : MathTools.hslColor(hue.text, saturation.text, lightness.text)
    readonly property var backgroundColor: MathTools.colorCode(backHex.text)
    readonly property var rgba: MathTools.rgba(foreground ? foreground.hex : "", opacityField.text)
    readonly property var channels: MathTools.colorChannels(foreground ? foreground.hex : "")
    property bool channelsOpen: false
    readonly property bool foregroundComposing: mode === "hex" ? frontHex.inputMethodComposing
        : mode === "rgb" ? red.inputMethodComposing || green.inputMethodComposing || blue.inputMethodComposing
        : hue.inputMethodComposing || saturation.inputMethodComposing || lightness.inputMethodComposing
    readonly property bool channelsReady: visible && enabled && channels.ok && !foregroundComposing
    function copyChannels(linear) {
        if (!channelsOpen || !channelsReady) return false;
        copyRequested(linear ? channels.linearText : channels.srgbText);
        return true;
    }
    readonly property var result: MathTools.contrast(foreground ? foreground.hex : "", backgroundColor ? backgroundColor.hex : "", opacityField.text)
    readonly property var previewComparison: Preview.comparison(result, backgroundColor ? backgroundColor.hex : "")
    readonly property bool copySourceReady: visible && enabled && !!foreground && !foregroundComposing
    readonly property bool copyRgbaReady: copySourceReady && rgba.ok && !opacityField.inputMethodComposing
    readonly property bool copyCompositeReady: copyRgbaReady && result.ok && !backHex.inputMethodComposing
    function colorIntent(kind) {
        const ready = kind==="RGBA" ? copyRgbaReady
            : kind==="composite" || kind==="suggestion" ? copyCompositeReady : copySourceReady;
        return Preview.actionIntent(kind,mode,foreground,backgroundColor,rgba,result,suggestion,
            ready && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized);
    }
    component ColorAction: TouchButton {
        id: guarded
        required property var owner
        required property string kind
        readonly property string actionIntent: enabled && visible ? owner.colorIntent(kind) : ""
        property bool armed: false
        property bool invalidated: false
        property string heldIntent: ""
        onActionIntentChanged: if (armed && actionIntent!==heldIntent) invalidated=true
        function resetIntent() { armed=false; invalidated=false; heldIntent=""; }
        onPressed: { heldIntent=actionIntent; invalidated=heldIntent===""; armed=true; }
        onCanceled: resetIntent()
        onClicked: {
            const valid=Intent.accepts(armed?heldIntent:"",actionIntent,invalidated)
                && (!armed || heldIntent!=="");
            resetIntent();
            if (valid) {
                if (kind==="suggestion") owner.applySuggestion();
                else owner.copyColor(kind);
            }
        }
    }
    function copyColor(kind) {
        if (kind === "RGBA" && copyRgbaReady) copyRequested(rgba.text);
        else if (kind === "composite" && copyCompositeReady) copyRequested(result.compositeHex);
        else if (copySourceReady && ["HEX", "RGB", "HSL"].includes(kind))
            copyRequested(kind === "HEX" ? foreground.hex : kind === "RGB" ? foreground.rgbText : foreground.hslText);
        else return false;
        return true;
    }
    readonly property var suggestion: result.ok && !result.aa
        ? MathTools.suggestContrast(foreground.hex, backgroundColor.hex, opacityField.text) : null
    readonly property string colorError: mode === "rgb" ? "RGB는 0~255 사이의 정수로 입력하세요."
        : mode === "hsl" ? "H에는 각도, S와 L에는 0~100 사이의 숫자를 입력하세요."
        : "글자 색은 HEX, rgb(), hsl() 형식으로 입력하세요. 불투명도는 별도로 입력합니다."
    readonly property string backgroundError: "배경 색은 불투명한 HEX, rgb(), hsl() 형식으로 입력하세요."
    function writeForeground(current, next) {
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
    }
    function switchMode(next) {
        if (next === mode || !["hex", "rgb", "hsl"].includes(next)) return;
        writeForeground(foreground, next);
        mode = next;
    }
    function applySuggestion() {
        const candidate = suggestion;
        if (!copyCompositeReady || !candidate || !candidate.ok || !candidate.changed) return;
        const corrected = MathTools.color(candidate.hex);
        if (!corrected) return;
        writeForeground(corrected, mode);
        // The action disappears when AA passes; return focus to the edited field.
        const field = mode === "hex" ? frontHex : mode === "rgb" ? red : hue;
        field.forceActiveFocus(Qt.TabFocusReason);
    }

    ToolChoice {
        objectName: "colorMode"
        theme: tool.theme
        label: "글자 색 입력 방식"
        model: [{id: "hex", label: "HEX·CSS"}, {id: "rgb", label: "RGB"}, {id: "hsl", label: "HSL"}]
        currentIndex: tool.mode === "hex" ? 0 : tool.mode === "rgb" ? 1 : 2
        onActivated: index => tool.switchMode(["hex", "rgb", "hsl"][index])
    }
    ToolLabel {
        theme: tool.theme
        text: tool.mode === "hex" ? "글자 색 · HEX / CSS 코드" : tool.mode === "rgb" ? "글자 색 · R G B (0~255)" : "글자 색 · H° S% L%"
    }
    ToolField {
        id: frontHex
        objectName: "colorForeground"
        visible: tool.mode === "hex"
        theme: tool.theme
        label: "글자 색 HEX 또는 RGB, HSL 코드"
        text: "#493239"
        maximumLength: 96
        inputMethodHints: Qt.ImhNoPredictiveText
    }
    RowLayout {
        Layout.fillWidth: true
        visible: tool.mode === "rgb"
        spacing: 8
        ToolField { id: red; objectName: "colorRed"; theme: tool.theme; label: "빨강 R"; placeholderText: "R"; text: "73"; inputMethodHints: Qt.ImhDigitsOnly }
        ToolField { id: green; objectName: "colorGreen"; theme: tool.theme; label: "초록 G"; placeholderText: "G"; text: "50"; inputMethodHints: Qt.ImhDigitsOnly }
        ToolField { id: blue; objectName: "colorBlue"; theme: tool.theme; label: "파랑 B"; placeholderText: "B"; text: "57"; inputMethodHints: Qt.ImhDigitsOnly }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: tool.mode === "hsl"
        spacing: 8
        ToolField { id: hue; objectName: "colorHue"; theme: tool.theme; label: "H 색상 각도"; placeholderText: "H°"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        ToolField { id: saturation; objectName: "colorSaturation"; theme: tool.theme; label: "S 채도 퍼센트"; placeholderText: "S%"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        ToolField { id: lightness; objectName: "colorLightness"; theme: tool.theme; label: "L 명도 퍼센트"; placeholderText: "L%"; inputMethodHints: Qt.ImhFormattedNumbersOnly }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            spacing: 6
            ToolLabel { theme: tool.theme; text: "불투명도 %" }
            ToolField {
                id: opacityField
                objectName: "colorOpacity"
                theme: tool.theme
                label: "글자 불투명도 퍼센트"
                text: "100"
                maximumLength: 24
                inputMethodHints: Qt.ImhFormattedNumbersOnly
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 2
            spacing: 6
            ToolLabel { theme: tool.theme; text: "배경 색" }
            ToolField {
                id: backHex
                objectName: "colorBackground"
                theme: tool.theme
                label: "배경 색 HEX 또는 RGB, HSL 코드"
                text: "#FFF8F8"
                maximumLength: 96
                inputMethodHints: Qt.ImhNoPredictiveText
            }
        }
    }
    Rectangle {
        objectName: "colorPreview"
        Layout.fillWidth: true
        implicitHeight: previewStack.implicitHeight + 32
        visible: tool.result.ok
        color: tool.backgroundColor ? tool.backgroundColor.hex : tool.theme.card
        radius: Math.min(20, width / 2, height / 2)
        border.color: tool.theme.stroke
        ColumnLayout {
            id: previewStack
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 16
            spacing: 8
            Text {
                objectName: "colorPreviewText"
                Layout.fillWidth: true
                text: "가나다 Aa 123"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: tool.result.ok ? tool.result.compositeHex : tool.theme.ink
                font.family: tool.theme.fontFamily
                font.variableAxes: tool.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 23
                Accessible.ignored: true
            }
            Text {
                objectName: "colorPreviewNormalText"
                Layout.fillWidth: true
                text: "일반 글자 · 가나다 Aa 123"
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: tool.result.ok ? tool.result.compositeHex : tool.theme.ink
                font.family: tool.theme.fontFamily
                font.variableAxes: tool.theme.fontAxes(Font.Normal)
                font.pixelSize: 14
                Accessible.ignored: true
            }
        }
    }
    GridLayout {
        objectName: "colorSwatchGrid"
        Layout.fillWidth: true
        visible: tool.result.ok
        columns: width >= 270 ? 3 : 1
        columnSpacing: 8
        rowSpacing: 6
        Repeater {
            model: ["Source", "Composite", "Background"]
            ColumnLayout {
                id: swatch
                required property string modelData
                readonly property string hex: modelData === "Source" ? (tool.foreground ? tool.foreground.hex : "")
                    : modelData === "Composite" ? (tool.result.ok ? tool.result.compositeHex : "")
                    : (tool.backgroundColor ? tool.backgroundColor.hex : "")
                readonly property string swatchLabel: modelData === "Source" ? "원본" : modelData === "Composite" ? "겹친 색" : "배경"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 4
                Rectangle {
                    objectName: "colorSwatch" + swatch.modelData
                    Layout.fillWidth: true
                    implicitHeight: 28
                    radius: Math.min(8, width / 2, height / 2)
                    color: swatch.hex || "transparent"
                    border.width: 1
                    border.color: tool.theme.stroke
                    Accessible.ignored: true
                }
                ToolLabel {
                    theme: tool.theme
                    text: swatch.swatchLabel + " " + swatch.hex
                }
            }
        }
    }
    ToolLabel {
        objectName: "colorContrast"
        theme: tool.theme
        heading: true
        text: tool.result.ok ? "대비 " + tool.result.text : !tool.foreground ? tool.colorError
            : !tool.backgroundColor ? tool.backgroundError : tool.result.error
    }
    ToolLabel {
        objectName: "colorContrastLevels"
        theme: tool.theme
        visible: tool.result.ok
        text: tool.result.ok ? Preview.levels(tool.result) : ""
    }
    ToolLabel {
        objectName: "colorPreviewContrast"
        theme: tool.theme
        visible: !!tool.previewComparison && tool.rgba.ok && tool.rgba.alpha < 1
        text: visible ? "8비트 미리보기 대비 " + tool.previewComparison.text
            + " · " + Preview.levels(tool.previewComparison)
            + (tool.previewComparison.differs ? "\n반올림된 겹친 색의 판정은 수학적 합성값과 다릅니다." : "") : ""
        Accessible.role: visible && tool.previewComparison.differs ? Accessible.AlertMessage : Accessible.StaticText
    }
    ToolLabel {
        objectName: "colorContrastSuggestion"
        theme: tool.theme
        visible: tool.suggestion !== null
        text: !tool.suggestion ? "" : tool.suggestion.ok
            ? "일반 글자 AA 추천 · " + tool.suggestion.hex + " · " + tool.suggestion.text
                + "\n배경과 불투명도는 그대로 유지합니다."
            : tool.suggestion.error
    }
    ColorAction {
        owner: tool; kind: "suggestion"
        objectName: "applyColorContrastSuggestion"
        theme: tool.theme
        Layout.fillWidth: true
        visible: !!tool.suggestion && tool.suggestion.ok && tool.suggestion.changed
        enabled: visible && tool.copyCompositeReady
        text: "추천 글자 색 적용"
        label: visible ? text + ", " + tool.suggestion.hex : text
    }
    ToolLabel {
        objectName: "colorRoundingNotice"
        theme: tool.theme
        visible: tool.result.ok && tool.result.roundedBoundary > 0
        text: visible ? "반올림 전 대비는 " + tool.result.roundedBoundary + ":1 미만이라 미달입니다." : ""
    }
    ToolLabel {
        objectName: "colorComposite"
        theme: tool.theme
        visible: tool.result.ok && tool.rgba.ok && tool.rgba.alpha < 1
        text: visible ? "배경에 겹친 색 " + tool.result.compositeHex : ""
    }
    ToolLabel {
        objectName: "colorSourceCodes"
        theme: tool.theme
        visible: !!tool.foreground
        text: tool.foreground ? tool.foreground.hex + "\n" + tool.foreground.rgbText + "\n" + tool.foreground.hslText
            + (tool.rgba.ok && tool.rgba.alpha < 1 ? "\n" + tool.rgba.text : "") : ""
    }
    ToolLabel { theme: tool.theme; text: "복사" }
    Flow {
        Layout.fillWidth: true
        spacing: 6
        Repeater {
            model: ["HEX", "RGB", "HSL"]
            ColorAction {
                required property string modelData
                owner: tool; kind: modelData
                objectName: "copyColor" + modelData
                theme: tool.theme
                enabled: tool.copySourceReady
                text: modelData
                label: "원본 불투명 색 " + modelData + " 코드 복사"
            }
        }
        ColorAction {
            owner: tool; kind: "RGBA"
            objectName: "copyColorRGBA"
            theme: tool.theme
            enabled: tool.copyRgbaReady
            text: "RGBA"
            label: "글자 불투명도를 포함한 RGBA 코드 복사"
        }
        ColorAction {
            owner: tool; kind: "composite"
            objectName: "copyColorComposite"
            theme: tool.theme
            enabled: tool.copyCompositeReady
            text: "겹친 색"
            label: "배경에 합성한 글자 색 HEX 복사"
        }
    }
    TouchButton {
        id: channelToggle
        objectName: "colorChannelsToggle"
        theme: tool.theme
        Layout.fillWidth: true
        plain: true
        baseHeight: 48
        text: tool.channelsOpen ? "0~1 색상 값 접기" : "0~1 색상 값 보기"
        Accessible.checkable: true
        Accessible.checked: tool.channelsOpen
        onClicked: tool.channelsOpen = !tool.channelsOpen
    }
    ColumnLayout {
        visible: tool.channelsOpen
        enabled: visible
        Layout.fillWidth: true
        spacing: 8
        ToolLabel {
            theme: tool.theme
            text: "원본 RGB만 변환합니다. 불투명도·배경은 포함하지 않습니다."
        }
        ToolLabel { theme: tool.theme; heading: true; text: "sRGB 0~1" }
        ToolResult {
            objectName: "colorNormalizedResult"
            theme: tool.theme
            valid: tool.channelsReady
            value: valid ? tool.channels.srgbText : ""
            detail: "감마 인코딩된 R, G, B"
            copyLabel: "sRGB 0~1 값 복사"
            error: "글자 색을 확인하세요."
            onCopyRequested: tool.copyChannels(false)
        }
        ToolLabel { theme: tool.theme; heading: true; text: "선형 sRGB" }
        ToolResult {
            objectName: "colorLinearResult"
            theme: tool.theme
            valid: tool.channelsReady
            value: valid ? tool.channels.linearText : ""
            detail: "선형 R, G, B (0~1)"
            copyLabel: "선형 sRGB 값 복사"
            error: "글자 색을 확인하세요."
            onCopyRequested: tool.copyChannels(true)
        }
        ToolLabel {
            theme: tool.theme
            text: "선형 sRGB는 색상 입력과 선형 연산용입니다. 노멀·러프니스 등 비색상 데이터에는 감마 변환을 적용하지 마세요."
        }
    }
}
