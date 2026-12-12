// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "StandaloneLogic.js" as Logic
import "../weather/WeatherLogic.js" as WeatherLogic
import ".." as Shell

// One output's lock screen: the Marshmallow lock design (palette artwork,
// clock, date, an optional weather line) and the password prompt. The same
// item is the settings preview, where nothing is authenticated.
//
// Privacy: this surface reads only the clock, the shared weather reading and
// the palette. Notifications, media titles and window titles are never
// passed in, so they cannot appear here.
FocusScope {
    id: surface
    objectName: "lockSurface"
    required property var theme
    property var weather: null
    // LockScreenController, or null in the preview.
    property var controller: null
    property bool preview: false
    // Only the output that should take the keyboard first asks for focus.
    property bool primary: true
    property string userName: ""
    readonly property alias field: passwordField
    readonly property bool portrait: height > width
    readonly property bool motionAllowed: feedbackMotion.spatial
    property bool showPassword: false
    // Best effort: Qt reports no Caps Lock state, so it is inferred from
    // letters typed with or without Shift.
    property bool capsLockLikely: false
    property string previewMessage: ""
    property date now: new Date()

    readonly property string message: preview ? previewMessage
        : !controller ? ""
        : controller.waiting ? "잠시 뒤 다시 시도할 수 있습니다 · " + controller.retrySeconds + "초"
        : controller.message
    readonly property bool messageIsError: !preview && !!controller && (controller.messageIsError || controller.waiting)
    readonly property bool inputEnabled: preview || (!!controller && controller.canSubmit)
    // The surface never treats a lock request as compositor confirmation.
    // These are presentation states only, not authentication decisions.
    readonly property string lockPresentation: presentationState(preview, controller)
    function presentationState(isPreview, control) {
        if (isPreview) return "preview";
        if (control && control.locked === true && control.secure === true) return "secure";
        if (control && control.locked === true) return "pending";
        return "unconfirmed";
    }
    readonly property string lockStatusText: lockPresentation === "preview" ? "잠금 화면 미리 보기"
        : lockPresentation === "secure" ? "잠금됨"
        : lockPresentation === "pending" ? "잠금 확인 중" : "잠금 확인되지 않음"
    // Do not leave a revealed password on screen while PAM is working.
    property bool keyboardOpen: false
    readonly property bool keyboardAllowed: visible && inputEnabled && lockPresentation === "secure"
    onKeyboardAllowedChanged: if (!keyboardAllowed) keyboardOpen = false
    onControllerChanged: keyboardOpen = false
    onInputEnabledChanged: if (!inputEnabled) showPassword = false
    readonly property bool useArtwork: !!theme && theme.isDark !== true && theme.colorMode === "palette"
        && ["Strawberry", "Cream", "Lavender", "Mint"].includes(theme.flavour)
    readonly property string weatherLine: {
        const data = weather && weather.dataValid ? weather.data : null;
        if (!data) return "";
        return Logic.lockWeatherSummary(data, WeatherLogic.conditionLabel(data.code),
            WeatherLogic.temperatureText(data.temperature, theme && theme.weatherUnits ? theme.weatherUnits : "celsius"));
    }

    Accessible.role: Accessible.Pane
    Accessible.name: preview ? "잠금 화면 미리 보기" : "잠금 화면"
    focus: primary

    function submit() {
        if (preview) {
            passwordField.text = "";
            previewMessage = "미리 보기에서는 비밀번호를 확인하지 않습니다.";
            return;
        }
        if (controller) controller.submit(passwordField);
    }
    function clear() {
        showPassword = false;
        if (preview) {
            passwordField.text = "";
            previewMessage = "";
        } else if (controller) controller.clearField(passwordField);
    }
    function noteKey(event) {
        if (event.key === Qt.Key_CapsLock) {
            capsLockLikely = !capsLockLikely;
            return;
        }
        const text = event.text || "";
        if (text.length !== 1 || text.toLowerCase() === text.toUpperCase()) return;
        const shift = (event.modifiers & Qt.ShiftModifier) !== 0;
        capsLockLikely = (text === text.toUpperCase()) !== shift;
    }

    Timer {
        interval: 1000
        repeat: true
        running: surface.visible
        triggeredOnStart: true
        onTriggered: surface.now = new Date()
    }
    Connections {
        target: surface.controller
        function onAttemptChanged() {
            surface.showPassword = false;
            if (surface.primary || passwordField.activeFocus) passwordField.forceActiveFocus();
            if (surface.controller.messageIsError && surface.motionAllowed) errorPose.replayContinuous();
            else errorPose.settle();
        }
    }

    // ---- background ------------------------------------------------------
    Rectangle { anchors.fill: parent; color: surface.theme.paper }
    Image {
        objectName: "lockArtwork"
        anchors.fill: parent
        visible: surface.useArtwork && status === Image.Ready
        source: surface.useArtwork ? Qt.resolvedUrl("../../art/" + surface.theme.flavour
                                                    + (surface.portrait ? "-Portrait.svg" : "-Landscape.svg")) : ""
        sourceSize.width: Math.max(1, Math.ceil(Math.max(width, height * (surface.portrait ? 0.625 : 1.6))))
        fillMode: Image.PreserveAspectCrop
        horizontalAlignment: Image.AlignRight
        verticalAlignment: Image.AlignBottom
        asynchronous: true
        cache: false
        Accessible.ignored: true
    }
    // Custom colours and dark palettes: the palette-drawn standalone artwork.
    Loader {
        anchors.fill: parent
        active: !surface.useArtwork
        sourceComponent: NativeWallpaper {
            theme: surface.theme
            mode: "theme"
            preview: surface.preview
            presentationActive: surface.visible
        }
    }

    // ---- clock -----------------------------------------------------------
    // A quiet text bed follows the palette rather than casting a dark halo
    // around every glyph. Keep authentication and its input plane untouched.
    Rectangle {
        objectName: "lockClockGlass"
        anchors.horizontalCenter: clockColumn.horizontalCenter
        y: clockColumn.y - 12
        width: Math.min(Math.max(0, surface.width - 32),
            Math.max(clockText.implicitWidth, dateText.implicitWidth, weatherText.visible ? weatherText.implicitWidth : 0) + 48)
        height: clockColumn.height + 24
        radius: Math.min(24, height / 2)
        visible: clockColumn.visible
        color: Qt.rgba(surface.theme.card.r, surface.theme.card.g, surface.theme.card.b,
            surface.theme.reduceTransparency === true || surface.theme.highContrast === true ? 1 : 0.72)
        border.width: surface.theme.highContrast === true ? 2 : 1
        border.color: surface.theme.highContrast === true ? surface.theme.ink
            : Qt.rgba(surface.theme.ink.r, surface.theme.ink.g, surface.theme.ink.b, 0.10)
        Accessible.ignored: true
        Rectangle {
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: parent.radius
            anchors.rightMargin: parent.radius
            height: 1
            color: Qt.rgba(1, 1, 1, surface.theme.isDark ? 0.16 : 0.64)
            visible: surface.theme.highContrast !== true && surface.theme.reduceTransparency !== true
            Accessible.ignored: true
        }
    }
    ColumnLayout {
        id: clockColumn
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.topMargin: Math.round(surface.height * (surface.portrait ? 0.12 : 0.10))
        width: Math.max(0, Math.min(parent.width - 32, 720))
        // When the output is too short, password access wins over the clock.
        visible: promptViewport.y >= Math.max(100, 2 * surface.theme.typeScale.section + 56)
        spacing: 8
        Text {
            id: clockText
            objectName: "lockClock"
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText
            text: Qt.locale("ko_KR").toString(surface.now, Logic.lockClockFormat(surface.theme.widgetClockFormat))
            color: surface.theme.ink
            font.family: surface.theme.fontFamily
            font.weight: Font.Bold
            font.pixelSize: Math.round(Math.max(28, Math.min(120, promptViewport.y * 0.35,
                Math.min(surface.width, surface.height) * (surface.preview ? 0.16 : 0.11))))
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        Text {
            id: dateText
            objectName: "lockDate"
            Layout.fillWidth: true
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText
            text: Qt.locale("ko_KR").toString(surface.now, "yyyy년 M월 d일 dddd")
            color: surface.theme.ink
            font.family: surface.theme.fontFamily
            font.weight: Font.DemiBold
            font.pixelSize: surface.preview ? surface.theme.typeScale.body : Math.round(surface.theme.typeScale.section * 1.2)
            Accessible.role: Accessible.StaticText
            Accessible.name: text
        }
        Text {
            id: weatherText
            objectName: "lockWeather"
            Layout.fillWidth: true
            visible: text !== "" && promptViewport.y >= 180
            horizontalAlignment: Text.AlignHCenter
            textFormat: Text.PlainText
            text: surface.weatherLine
            color: surface.theme.secondary
            font.family: surface.theme.fontFamily
            font.pixelSize: surface.preview ? surface.theme.typeScale.caption : surface.theme.typeScale.body
            Accessible.role: Accessible.StaticText
            Accessible.name: "날씨 " + text
        }
    }

    // ---- prompt ----------------------------------------------------------
    Loader {
        id: touchKeyboard
        objectName: "lockKeyboard"
        active: surface.keyboardOpen && surface.keyboardAllowed
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        width: Math.min(740, surface.width)
        height: active && item ? Math.min(item.implicitHeight, Math.max(0, surface.height - 84)) : 0
        sourceComponent: Component {
            TouchKeyboard {
                theme: surface.theme
                field: passwordField
                enabled: surface.keyboardAllowed
                onAccepted: surface.submit()
                onDismissed: surface.keyboardOpen = false
            }
        }
    }
    Flickable {
        id: promptViewport
        objectName: "lockPromptViewport"
        anchors.horizontalCenter: parent.horizontalCenter
        width: Math.max(0, Math.min(surface.width - 16, 420))
        // Reserve room for the permanent controls, not the changing error or
        // retry message. Authentication never moves the input plane.
        readonly property real reservedHeight: promptCard.controlsBottom + promptCard.padding + 36
        y: Math.max(0, Math.min(Math.round(surface.height * (surface.portrait ? 0.52 : 0.48)),
            touchKeyboard.y - reservedHeight - 8))
        height: Math.max(0, touchKeyboard.y - y - 8)
        contentWidth: width
        contentHeight: Math.max(height, promptCard.height)
        interactive: contentHeight > height
        onInteractiveChanged: if (!interactive) contentY = 0
        onHeightChanged: Qt.callLater(revealFocusedControl)
        onVisibleChanged: if (visible) Qt.callLater(revealFocusedControl)
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        function revealFocusedControl() {
            // Resizing can move the active control without changing focus.
            // Check focus after bindings settle, including any output switch.
            if (!visible) return;
            if (passwordField.activeFocus) revealControl(passwordField);
            else if (togglePassword.activeFocus) revealControl(togglePassword);
            else if (submitButton.activeFocus) revealControl(submitButton);
            else if (keyboardToggle.activeFocus) revealControl(keyboardToggle);
        }
        function revealControl(control) {
            if (!visible || !interactive || !control) return;
            const top = control.mapToItem(promptCard, 0, 0).y;
            if (top < contentY) contentY = Math.max(0, top);
            else if (top + control.height > contentY + height)
                contentY = Math.max(0, Math.min(contentHeight - height, top + control.height - height));
        }
        Rectangle {
            id: promptCard
            objectName: "lockPrompt"
            width: promptViewport.width
            readonly property real padding: width < 260 ? 8 : 16
            readonly property real gap: 10
            readonly property real innerWidth: Math.max(0, width - 2 * padding)
            readonly property real controlsBottom: keyboardToggle.visible
                ? keyboardToggle.y + keyboardToggle.height : inputGrid.y + inputGrid.height
            implicitHeight: Math.max(controlsBottom, feedbackColumn.visible
                ? feedbackColumn.y + feedbackColumn.implicitHeight : 0) + padding
            height: implicitHeight
            radius: Math.max(0, Math.min(surface.theme.radius + 8, width / 2, height / 2))
            color: surface.theme.highContrast === true ? surface.theme.card
                : Qt.rgba(surface.theme.card.r, surface.theme.card.g, surface.theme.card.b, 0.96)
            border.width: surface.theme.highContrast === true ? 2 : 1
            border.color: surface.theme.highContrast === true ? surface.theme.ink
                : Qt.rgba(surface.theme.berry.r, surface.theme.berry.g, surface.theme.berry.b, 0.24)
            // Authentication feedback must never move the password field or its
            // hit targets. Only the error message uses the shared spatial pose.
            Shell.MotionStyle {
                id: feedbackMotion
                theme: surface.theme
                channel: "controls"
            }
            Shell.MotionTransition {
                id: errorPose
                objectName: "lockErrorTransition"
                style: feedbackMotion
                animateOnCompleted: false
                entryX: 0
                entryY: feedbackMotion.spatial ? -Math.min(8, feedbackMotion.travel) : 0
                entryScale: feedbackMotion.spatial ? Math.max(0.96, feedbackMotion.entryScale) : 1
            }

            // Anchor the permanent controls independently of the growing
            // feedback text. A layout's implicit height and polish can change
            // after an auth result; neither may reposition the password field.
            FontMetrics {
                id: statusMetrics
                font.family: surface.theme.fontFamily
                font.pixelSize: surface.theme.typeScale.caption + 1
                font.weight: Font.DemiBold
            }
            FontMetrics {
                id: fieldMetrics
                font.family: surface.theme.fontFamily
                font.pixelSize: surface.theme.typeScale.body
            }
            TextMetrics {
                id: showMetrics
                font.family: surface.theme.fontFamily
                font.pixelSize: surface.theme.typeScale.control
                font.weight: Font.DemiBold
                text: "보기"
            }
            TextMetrics {
                id: hideMetrics
                font: showMetrics.font
                text: "숨김"
            }
            RowLayout {
                id: statusRow
                objectName: "lockStatusSeal"
                x: promptCard.padding
                y: promptCard.padding
                width: promptCard.innerWidth
                height: Math.max(24, Math.ceil(statusMetrics.height))
                spacing: 6
                Item { Layout.fillWidth: true }
                Rectangle {
                    objectName: "lockConfirmedSeal"
                    Layout.preferredWidth: 24
                    Layout.preferredHeight: 24
                    radius: 12
                    color: surface.theme.tint
                    visible: surface.lockPresentation === "secure"
                    Accessible.ignored: true
                    // The outline is local geometry, avoiding image loading
                    // or icon-theme dependencies on the secure surface.
                    Rectangle {
                        x: 8; y: 4; width: 8; height: 10; radius: 4
                        color: "transparent"
                        border.width: 2
                        border.color: surface.theme.ink
                    }
                    Rectangle {
                        x: 6; y: 10; width: 12; height: 10; radius: 3
                        color: surface.theme.ink
                    }
                    Rectangle {
                        x: 11; y: 13; width: 2; height: 4; radius: 1
                        color: surface.theme.paper
                    }
                }
                Text {
                    objectName: "lockStatusLabel"
                    Layout.maximumWidth: Math.max(0, statusRow.width - 36)
                    text: surface.lockStatusText
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: surface.theme.ink
                    font.family: surface.theme.fontFamily
                    font.weight: Font.DemiBold
                    font.pixelSize: surface.theme.typeScale.caption + 1
                    Accessible.role: Accessible.StaticText
                    Accessible.name: text
                }
                Item { Layout.fillWidth: true }
            }
            Text {
                id: userLabel
                objectName: "lockUser"
                x: promptCard.padding
                y: statusRow.y + statusRow.height + promptCard.gap
                width: promptCard.innerWidth
                height: Math.ceil(fieldMetrics.height)
                visible: text !== ""
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
                elide: Text.ElideRight
                text: surface.userName
                color: surface.theme.ink
                font.family: surface.theme.fontFamily
                font.weight: Font.DemiBold
                font.pixelSize: surface.theme.typeScale.body
            }
            Item {
                id: inputGrid
                objectName: "lockInputGrid"
                x: promptCard.padding
                y: (userLabel.visible ? userLabel.y + userLabel.height
                    : statusRow.y + statusRow.height) + promptCard.gap
                width: promptCard.innerWidth
                readonly property real toggleWidth: Math.max(48,
                    Math.ceil(Math.max(showMetrics.advanceWidth, hideMetrics.advanceWidth)) + 28)
                readonly property real rowHeight: Math.max(52, Math.ceil(fieldMetrics.height) + 28)
                readonly property real gap: 6
                readonly property bool stacked: width < 2 * 48 + gap
                readonly property bool compact: stacked || width < 120 + toggleWidth + submitButton.implicitWidth + 2 * gap
                readonly property real pairWidth: Math.max(0, (width - gap) / 2)
                height: stacked ? 3 * rowHeight + 2 * gap : compact ? 2 * rowHeight + gap : rowHeight
                onHeightChanged: Qt.callLater(promptViewport.revealFocusedControl)
                onYChanged: Qt.callLater(promptViewport.revealFocusedControl)
                TextField {
                    id: passwordField
                    objectName: "lockPasswordField"
                    x: 0
                    y: 0
                    width: inputGrid.compact ? inputGrid.width
                        : Math.max(0, inputGrid.width - togglePassword.width - submitButton.width - 2 * inputGrid.gap)
                    height: inputGrid.rowHeight
                    padding: 14
                    focus: true
                    maximumLength: 512
                    echoMode: surface.showPassword ? TextInput.Normal : TextInput.Password
                    passwordCharacter: "●"
                    inputMethodHints: Qt.ImhSensitiveData | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    readOnly: !surface.inputEnabled
                    placeholderText: surface.controller && surface.controller.secondaryPrompt ? "답변" : "비밀번호"
                    color: surface.theme.ink
                    placeholderTextColor: surface.theme.secondary
                    selectionColor: surface.theme.berry
                    selectedTextColor: surface.theme.paper
                    font.family: surface.theme.fontFamily
                    font.pixelSize: surface.theme.typeScale.body
                    Accessible.name: surface.controller && surface.controller.secondaryPrompt ? surface.message : "비밀번호"
                    onAccepted: surface.submit()
                    onActiveFocusChanged: if (activeFocus) promptViewport.revealControl(passwordField)
                    Keys.onEscapePressed: surface.clear()
                    Keys.onPressed: event => surface.noteKey(event)
                    background: Rectangle {
                        radius: 14
                        color: surface.theme.paper
                        border.color: passwordField.activeFocus ? surface.theme.berry : (surface.theme.stroke || surface.theme.tint)
                        border.width: passwordField.activeFocus ? 2 : 1
                    }
                }
                Shell.TouchButton {
                    id: togglePassword
                    objectName: "lockTogglePassword"
                    x: inputGrid.compact ? 0 : passwordField.width + inputGrid.gap
                    y: inputGrid.compact ? inputGrid.rowHeight + inputGrid.gap : 0
                    width: inputGrid.stacked ? inputGrid.width : inputGrid.compact ? inputGrid.pairWidth : inputGrid.toggleWidth
                    height: inputGrid.rowHeight
                    enabled: surface.inputEnabled
                    onActiveFocusChanged: if (activeFocus) promptViewport.revealControl(togglePassword)
                    theme: surface.theme
                    plain: true
                    baseHeight: 52
                    curve: 14
                    text: surface.showPassword ? "숨김" : "보기"
                    label: surface.showPassword ? "비밀번호 숨기기" : "비밀번호 보기"
                    focusPolicy: Qt.TabFocus
                    onClicked: {
                        surface.showPassword = !surface.showPassword;
                        passwordField.forceActiveFocus();
                    }
                }
                Shell.TouchButton {
                    id: submitButton
                    objectName: "lockSubmit"
                    x: inputGrid.stacked ? 0 : togglePassword.x + togglePassword.width + inputGrid.gap
                    y: inputGrid.stacked ? 2 * (inputGrid.rowHeight + inputGrid.gap) : togglePassword.y
                    width: inputGrid.stacked ? inputGrid.width : inputGrid.compact ? inputGrid.pairWidth : implicitWidth
                    height: inputGrid.rowHeight
                    onActiveFocusChanged: if (activeFocus) promptViewport.revealControl(submitButton)
                    theme: surface.theme
                    accent: true
                    baseHeight: 52
                    curve: 14
                    symbol: "next"
                    label: "잠금 해제"
                    enabled: surface.inputEnabled
                    focusPolicy: Qt.TabFocus
                    onClicked: surface.submit()
                }
            }
            Shell.TouchButton {
                id: keyboardToggle
                objectName: "lockKeyboardToggle"
                x: promptCard.padding
                y: inputGrid.y + inputGrid.height + promptCard.gap
                width: promptCard.innerWidth
                height: 48
                visible: !surface.preview
                enabled: surface.keyboardAllowed
                focusPolicy: Qt.TabFocus
                onActiveFocusChanged: if (activeFocus) promptViewport.revealControl(keyboardToggle)
                theme: surface.theme
                plain: true
                text: surface.keyboardOpen ? "자판 닫기" : "화면 자판"
                onClicked: {
                    surface.keyboardOpen = !surface.keyboardOpen;
                    passwordField.forceActiveFocus();
                    if (surface.keyboardOpen) Qt.inputMethod.hide();
                }
            }
            Column {
                id: feedbackColumn
                x: promptCard.padding
                y: promptCard.controlsBottom + promptCard.gap
                width: promptCard.innerWidth
                spacing: promptCard.gap
                visible: (surface.capsLockLikely && passwordField.activeFocus) || surface.message !== ""
                Text {
                    id: capsNotice
                    objectName: "lockCapsLock"
                    width: parent.width
                    wrapMode: Text.Wrap
                    visible: surface.capsLockLikely && passwordField.activeFocus
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    text: "Caps Lock이 켜져 있는 것 같습니다."
                    color: surface.theme.berry
                    font.family: surface.theme.fontFamily
                    font.pixelSize: surface.theme.typeScale.caption + 1
                }
                Text {
                    id: authNotice
                    objectName: "lockMessage"
                    width: parent.width
                    visible: text !== ""
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: surface.message
                    // The error remains readable at full opacity even while settling.
                    transformOrigin: Item.Top
                    scale: surface.messageIsError && feedbackMotion.spatial ? errorPose.poseScale : 1
                    transform: Translate { y: surface.messageIsError && feedbackMotion.spatial ? errorPose.poseY : 0 }
                    color: surface.messageIsError ? surface.theme.berry : surface.theme.secondary
                    font.family: surface.theme.fontFamily
                    font.pixelSize: surface.theme.typeScale.caption + 1
                    Accessible.role: surface.messageIsError ? Accessible.AlertMessage : Accessible.StaticText
                    Accessible.name: text
                }
            }
        }

    }

    // Typing anywhere goes to the password field; Escape clears it.
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Escape) {
            surface.clear();
            event.accepted = true;
            return;
        }
        const text = event.text || "";
        if (!passwordField.activeFocus && text.length > 0 && text.charCodeAt(0) >= 0x20 && text.charCodeAt(0) !== 0x7f) {
            surface.noteKey(event);
            passwordField.forceActiveFocus();
            if (!passwordField.readOnly) passwordField.insert(passwordField.cursorPosition, text);
            event.accepted = true;
        } else if (!passwordField.activeFocus && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) {
            passwordField.forceActiveFocus();
            surface.submit();
            event.accepted = true;
        }
    }
    // A tap on the background hands the keyboard back to the field.
    TapHandler {
        onTapped: passwordField.forceActiveFocus()
    }
}
