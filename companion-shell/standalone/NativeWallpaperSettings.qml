// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".." as Shell
import "../weather/WeatherLogic.js" as WeatherLogic
import "../SettingsSchema.js" as Schema
import "../mallow-kit/SemanticKeys.js" as KeysLogic
import "../icons/Fluent.js" as Fluent

// The standalone session's wallpaper choice, in place of Plasma's
// kcm_wallpaper. Visual first: the card above is the real wallpaper item.
ColumnLayout {
    id: settings
    required property var theme
    property var weather: null
    // ScreenShell runs the file chooser; the sheet steps aside meanwhile.
    property bool picking: false
    property string pickerMessage: ""
    signal pickMedia()
    readonly property var options: theme.editingOptions || ({})
    readonly property string mode: ["theme", "weather", "media"].includes(options.wallpaperMode) ? options.wallpaperMode : "theme"
    readonly property string scene: options.wallpaperScene || "hills"
    readonly property string mascot: options.wallpaperMascot || "right"
    readonly property bool drift: options.wallpaperDrift !== false
    readonly property string mediaPath: typeof options.wallpaperMediaPath === "string" ? options.wallpaperMediaPath : ""
    readonly property alias previewItem: preview
    // Typing is a local draft, not a setting change. A different output may
    // update the saved path while this field is being edited.
    property string draftPath: ""
    property string draftBasePath: ""
    property bool draftDirty: false
    readonly property bool writable: theme.settingsWritable !== false
    readonly property bool saving: theme.savingSettings === true
    property string submittedPath: ""
    readonly property bool submitting: submittedPath !== ""
    property string pathSaveMessage: ""
    readonly property bool pathConflict: draftDirty && !submitting && draftBasePath !== mediaPath
    onSavingChanged: if (!saving && submitting) Qt.callLater(finishPathSubmission)
    readonly property string normalizedDraft: Schema.wallpaperPath(draftPath)
    readonly property string pathProblem: {
        if (!draftDirty) return "";
        if (pathConflict) return "다른 화면에서 사진이 바뀌었습니다. 되돌린 뒤 다시 입력하세요.";
        if (!normalizedDraft) return "이 컴퓨터에 있는 사진 경로를 넣어 주세요.";
        try {
            if (preview.inspectMedia(normalizedDraft).error)
                return "PNG·JPG·WebP·GIF·BMP·SVG 사진 경로를 확인하세요.";
        } catch (_) { return "사진 경로를 확인하세요."; }
        return "";
    }
    readonly property bool canApplyPath: mode === "media" && writable && !picking
        && !submitting && draftDirty && pathProblem === ""
    onMediaPathChanged: if (!draftDirty && !submitting) resetPath()
    Component.onCompleted: resetPath()
    spacing: 16

    function choose(value) {
        if (writable && mode !== value && typeof theme.setOption === "function") theme.setOption("wallpaperMode", value);
    }
    function customize(key, value) {
        if (!writable || mode !== "theme" || typeof theme.setOptions !== "function") return;
        theme.setOptions({[key]: value});
    }
    function resetPath() {
        draftDirty = false;
        pathSaveMessage = "";
        draftBasePath = mediaPath;
        draftPath = mediaPath;
    }
    function editPath(text) {
        if (submitting) return;
        if (!draftDirty) draftBasePath = mediaPath;
        pathSaveMessage = "";
        draftPath = text;
        draftDirty = text !== mediaPath;
    }
    function finishPathSubmission() {
        if (!submitting || saving) return;
        // editingOptions is optimistic until the shared write queue drains.
        // A rejected write rolls it back; never discard the draft on enqueue.
        const attempted = submittedPath;
        submittedPath = "";
        if (mediaPath === attempted) resetPath();
        else pathSaveMessage = "사진 경로를 저장하지 못했습니다. 다시 적용해 보세요.";
    }
    function usePath() {
        if (!canApplyPath || typeof theme.setOptions !== "function") return false;
        pathSaveMessage = "";
        submittedPath = normalizedDraft;
        if (!theme.setOptions({wallpaperMode: "media", wallpaperMediaPath: submittedPath})) {
            submittedPath = "";
            return false;
        }
        // Handles unchanged values and synchronously acknowledged writes.
        finishPathSubmission();
        return true;
    }
    readonly property string fileName: mediaPath ? mediaPath.slice(mediaPath.lastIndexOf("/") + 1) : ""
    readonly property string statusText: pickerMessage ? pickerMessage
        : picking ? "사진을 고르는 중…"
        : mode === "theme" ? ""
        : mode === "weather" ? (weather && weather.dataValid ? WeatherLogic.conditionLabel(weather.data.code) : "날씨 설정의 장면")
            + " · " + preview.lightLabel
        : preview.statusText || fileName

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: settings.theme.secondary
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
    }

    // Live preview: same item, same palette, same motion policy as the desktop.
    Rectangle {
        objectName: "wallpaperPreviewCard"
        Layout.fillWidth: true
        Layout.maximumWidth: 560
        Layout.alignment: Qt.AlignHCenter
        implicitHeight: Math.round(width * 9 / 16)
        radius: settings.theme.radius
        color: settings.theme.card
        clip: true
        Accessible.role: Accessible.Graphic
        Accessible.name: "바탕화면 미리 보기"
        Accessible.description: settings.mode === "theme"
            ? settings.sceneChoices[settings.sceneKeys.indexOf(settings.scene)] : settings.statusText
        NativeWallpaper {
            id: preview
            objectName: "wallpaperPreview"
            anchors.fill: parent
            theme: settings.theme
            weather: settings.weather
            mode: settings.mode
            scene: settings.scene
            mascot: settings.mascot
            driftEnabled: settings.drift
            mediaPath: settings.mediaPath
            preview: true
            presentationActive: settings.visible
        }
    }

    Shell.Segmented {
        objectName: "wallpaperModeChooser"
        Layout.fillWidth: true
        theme: settings.theme
        label: "바탕화면 종류"
        enabled: settings.writable
        options: [["theme", "테마 배경"], ["weather", "날씨 장면"], ["media", "사진"]]
        current: settings.mode
        onChosen: value => settings.choose(value)
    }

    readonly property var sceneKeys: ["hills", "ribbon", "solid"]
    readonly property var sceneChoices: ["언덕", "리본", "단색"]
    RowLayout {
        id: swatches
        visible: settings.mode === "theme"
        enabled: settings.writable
        Layout.fillWidth: true
        spacing: 8
        Accessible.role: Accessible.Grouping
        Accessible.name: "배경 그림"
        Repeater {
            model: swatches.visible ? settings.sceneKeys : []
            delegate: Button {
                id: swatch
                required property string modelData
                required property int index
                objectName: "wallpaperScene_" + modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 48
                Layout.preferredWidth: 120
                implicitHeight: Math.min(76, Math.round(width * 0.52)) + caption.implicitHeight + 20
                Layout.minimumHeight: 48
                padding: 4
                focusPolicy: Qt.StrongFocus
                checked: settings.scene === modelData
                text: settings.sceneChoices[index]
                Accessible.role: Accessible.RadioButton
                Accessible.name: text
                Accessible.checked: checked
                Accessible.checkable: true
                Keys.onPressed: event => KeysLogic.buttonPress(event, enabled, () => swatch.click())
                Keys.onReleased: event => KeysLogic.buttonRelease(event)
                onClicked: if (!checked) settings.customize("wallpaperScene", modelData)
                background: Rectangle {
                    radius: 8
                    color: swatch.down ? settings.theme.pressed : swatch.hovered ? settings.theme.hover : "transparent"
                    border.color: swatch.visualFocus ? settings.theme.ink : settings.theme.berry
                    border.width: swatch.visualFocus ? 3 : swatch.checked ? 2 : 0
                }
                contentItem: Column {
                    spacing: 6
                    WallpaperArt {
                        width: parent.width
                        height: parent.height - caption.implicitHeight - 12
                        colors: preview
                        scene: swatch.modelData
                    }
                    Row {
                        anchors.horizontalCenter: parent.horizontalCenter
                        spacing: 4
                        Shell.ShellGlyph {
                            visible: swatch.checked
                            anchors.verticalCenter: parent.verticalCenter
                            width: 16; height: 16
                            theme: settings.theme
                            source: Fluent.urlFor("check")
                            monochrome: true
                            tone: settings.theme.berry
                        }
                        Text {
                            id: caption
                            text: swatch.text
                            color: settings.theme.ink
                            font.family: settings.theme.fontFamily
                            font.pixelSize: settings.theme.typeScale.control
                            font.weight: swatch.checked ? Font.DemiBold : Font.Normal
                        }
                    }
                }
            }
        }
    }

    GridLayout {
        visible: settings.mode === "theme"
        enabled: settings.writable
        Layout.fillWidth: true
        columns: width < settings.theme.typeScale.control * 22 ? 1 : 2
        columnSpacing: 24
        rowSpacing: 8
        Caption { text: "마시멜로 위치" }
        Shell.Segmented {
            objectName: "wallpaperMascotChooser"
            Layout.fillWidth: true
            Layout.preferredWidth: 320
            theme: settings.theme
            label: "마시멜로 위치"
            options: [["left", "왼쪽"], ["right", "오른쪽"], ["hidden", "숨김"]]
            current: settings.mascot
            onChosen: value => settings.customize("wallpaperMascot", value)
        }
        Caption { text: "배경 움직임"; visible: settings.scene !== "solid" }
        Shell.Segmented {
            objectName: "wallpaperDriftChooser"
            visible: settings.scene !== "solid"
            Layout.fillWidth: true
            Layout.preferredWidth: 320
            theme: settings.theme
            label: "배경 움직임"
            options: [[false, "정지"], [true, "시스템 따름"]]
            current: settings.drift
            onChosen: value => settings.customize("wallpaperDrift", value)
        }
    }

    RowLayout {
        objectName: "wallpaperMediaRow"
        visible: settings.mode === "media"
        Layout.fillWidth: true
        spacing: 8
        TextField {
            id: pathField
            objectName: "wallpaperMediaPath"
            Layout.fillWidth: true
            implicitHeight: 52
            maximumLength: 4096
            text: settings.draftPath
            readOnly: !settings.writable || settings.picking || settings.submitting
            placeholderText: "/home/…/사진.jpg"
            Accessible.name: "바탕화면 사진 경로"
            selectByMouse: true
            leftPadding: 14
            rightPadding: 14
            color: settings.theme.ink
            placeholderTextColor: settings.theme.secondary
            selectionColor: settings.theme.berry
            selectedTextColor: settings.theme.paper
            font.family: settings.theme.fontFamily
            font.pixelSize: settings.theme.typeScale.control
            onTextEdited: settings.editPath(text)
            onAccepted: if (!inputMethodComposing) settings.usePath()
            background: Rectangle {
                radius: settings.theme.radius
                color: settings.theme.card
                border.width: pathField.activeFocus ? 2 : 0
                border.color: settings.theme.berry
            }
        }
        Shell.TouchButton {
            objectName: "wallpaperPickMedia"
            theme: settings.theme
            baseHeight: 52
            symbol: "document-open"
            text: "고르기"
            label: "바탕화면 사진 고르기"
            enabled: settings.writable && !settings.picking && !settings.submitting
            onClicked: settings.pickMedia()
        }
    }

    RowLayout {
        visible: settings.mode === "media"
        Layout.fillWidth: true
        spacing: 8
        Shell.TouchButton {
            objectName: "wallpaperResetPath"
            theme: settings.theme
            Layout.fillWidth: true
            text: "되돌리기"
            label: "입력한 사진 경로 되돌리기"
            enabled: settings.draftDirty && !settings.picking && !settings.submitting
            onClicked: {
                settings.resetPath();
                pathField.forceActiveFocus(Qt.TabFocusReason);
            }
        }
        Shell.TouchButton {
            objectName: "wallpaperApplyPath"
            theme: settings.theme
            Layout.fillWidth: true
            text: "적용"
            label: "입력한 사진 경로 적용"
            accent: settings.canApplyPath
            enabled: settings.canApplyPath
            onClicked: settings.usePath()
        }
    }
    Caption {
        objectName: "wallpaperPathProblem"
        visible: settings.mode === "media" && text !== ""
        text: settings.submitting ? "사진 경로를 저장하는 중…" : settings.pathProblem || settings.pathSaveMessage
        color: settings.submitting ? settings.theme.secondary : settings.theme.berry
        Accessible.role: settings.submitting ? Accessible.StaticText : Accessible.AlertMessage
    }
    Caption {
        objectName: "wallpaperStatus"
        visible: text !== ""
        text: settings.statusText
        color: settings.pickerMessage || (settings.mode === "media" && preview.mediaError !== "" && preview.mediaError !== "empty")
            ? settings.theme.berry : settings.theme.secondary
        Accessible.role: settings.pickerMessage || preview.mediaError ? Accessible.AlertMessage : Accessible.StaticText
        Accessible.name: text
    }
}
