// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Dialogs
import "Palettes.js" as Palettes
import "weather" as Weather
import "weather/WeatherLogic.js" as WeatherLogic

// cfg_ properties are the native Plasma wallpaper KConfig contract. The only
// link to the touch shell is FollowShell: the live view then reads the shell's
// scene choices read-only (ShellSettings.qml); this form never touches them.
Controls.ScrollView {
    id: form
    clip: true
    implicitWidth: 560
    implicitHeight: Math.min(620, fields.implicitHeight)
    contentWidth: availableWidth
    contentHeight: fields.implicitHeight
    Controls.ScrollBar.horizontal.policy: Controls.ScrollBar.AlwaysOff
    property var configDialog
    property var wallpaperConfiguration
    property var weatherTransport: null
    property string cfg_Palette: "Strawberry"
    property string cfg_Mode: "artwork"
    property bool cfg_WeatherEnabled: false
    property string cfg_WeatherSource: "manual"
    property string cfg_ManualScene: "clear"
    property bool cfg_FollowShell: true
    property bool cfg_ManualDay: true
    property string cfg_LocationName: ""
    property real cfg_Latitude: 91
    property real cfg_Longitude: 181
    property string cfg_Units: "celsius"
    property real cfg_Intensity: 0.65
    property bool cfg_Animated: true
    property bool cfg_ReducedMotion: false
    property string cfg_AnimationSource: ""
    property bool cfg_ProtectClock: true
    property string cfg_PaletteDefault: "Strawberry"
    property string cfg_ModeDefault: "artwork"
    property bool cfg_WeatherEnabledDefault: false
    property string cfg_WeatherSourceDefault: "manual"
    property string cfg_ManualSceneDefault: "clear"
    property bool cfg_FollowShellDefault: true
    property bool cfg_ManualDayDefault: true
    property string cfg_LocationNameDefault: ""
    property real cfg_LatitudeDefault: 91
    property real cfg_LongitudeDefault: 181
    property string cfg_UnitsDefault: "celsius"
    property real cfg_IntensityDefault: 0.65
    property bool cfg_AnimatedDefault: true
    property bool cfg_ReducedMotionDefault: false
    property string cfg_AnimationSourceDefault: ""
    property bool cfg_ProtectClockDefault: true
    readonly property bool korean: (Qt.uiLanguage || Qt.locale().name).slice(0, 2) === "ko"
    readonly property bool weatherMode: cfg_Mode === "weather"
    readonly property bool animationMode: cfg_Mode === "animation"
    readonly property bool previewActive: visible && Window.window !== null
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
        && contentItem !== null && contentItem.contentY !== undefined
        && preview.y + preview.height > contentItem.contentY
        && preview.y < contentItem.contentY + availableHeight
    readonly property bool locationValid: cfg_LocationName.trim() !== "" && WeatherLogic.validCoordinates(cfg_Latitude, cfg_Longitude)
    readonly property var scenePalette: Palettes.entries[Palettes.indexOf(cfg_Palette)]
    readonly property var modes: [{id: "artwork", label: tr("마시멜로 그림", "Marshmallow artwork")},
                                 {id: "weather", label: tr("날씨에 반응하는 배경", "Weather scene")},
                                 {id: "animation", label: tr("로컬 애니메이션", "Local animation")}]
    readonly property var scenes: [{id: "clear", label: tr("맑음", "Clear")}, {id: "cloudy", label: tr("흐림", "Cloudy")},
        {id: "rain", label: tr("비", "Rain")}, {id: "snow", label: tr("눈", "Snow")},
        {id: "storm", label: tr("뇌우", "Storm")}, {id: "fog", label: tr("안개", "Fog")}]

    function tr(ko, en) { return korean ? ko : en; }
    function indexOf(model, value) { return Math.max(0, model.findIndex(entry => entry.id === value)); }
    function reveal(item) {
        Qt.callLater(function () {
            const flick = form.contentItem;
            if (!item || !item.activeFocus || !flick || flick.contentY === undefined) return;
            const top = item.mapToItem(fields, 0, 0).y;
            const bottom = top + item.height;
            if (top < flick.contentY + 8) flick.contentY = Math.max(0, top - 8);
            else if (bottom > flick.contentY + form.availableHeight - 8)
                flick.contentY = Math.max(0, Math.min(flick.contentHeight - form.availableHeight, bottom - form.availableHeight + 8));
        });
    }
    function searchLocation() {
        if (cfg_WeatherEnabled && weatherMode) searchProvider.search(searchField.text);
    }
    function selectLocation(location) {
        if (!location || !WeatherLogic.validCoordinates(location.latitude, location.longitude)) return;
        cfg_Latitude = location.latitude;
        cfg_Longitude = location.longitude;
        cfg_LocationName = location.label;
        searchProvider.results = [];
        searchProvider.searchError = "";
    }
    onCfg_WeatherEnabledChanged: if (!cfg_WeatherEnabled) { searchProvider.abortSearch(); searchProvider.results = []; }
    onWeatherModeChanged: if (!weatherMode) searchProvider.abortSearch()
    onCfg_WeatherSourceChanged: if (cfg_WeatherSource !== "live") { searchProvider.abortSearch(); searchProvider.results = []; }

    component FieldLabel: Controls.Label {
        width: fields.width
        wrapMode: Text.WordWrap
        font.bold: true
    }
    component Detail: Controls.Label {
        width: fields.width
        wrapMode: Text.WordWrap
        opacity: 0.82
    }
    component Combo: Controls.ComboBox {
        width: fields.width
        implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset, implicitContentHeight + topPadding + bottomPadding)
        textRole: "label"
        valueRole: "id"
        onActiveFocusChanged: if (activeFocus) form.reveal(this)
    }
    component Action: Controls.Button {
        width: fields.width
        implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset, implicitContentHeight + topPadding + bottomPadding)
        onActiveFocusChanged: if (activeFocus) form.reveal(this)
    }
    component Check: Controls.CheckBox {
        id: checkControl
        width: fields.width
        implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset, implicitContentHeight + topPadding + bottomPadding)
        contentItem: Controls.Label {
            text: checkControl.text
            font: checkControl.font
            wrapMode: Text.WordWrap
            verticalAlignment: Text.AlignVCenter
            leftPadding: checkControl.indicator ? checkControl.indicator.width + checkControl.spacing : 0
        }
        onActiveFocusChanged: if (activeFocus) form.reveal(this)
    }
    component Input: Controls.TextField {
        width: fields.width
        implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset, contentHeight + topPadding + bottomPadding)
        selectByMouse: true
        onActiveFocusChanged: if (activeFocus) form.reveal(this)
    }

    Weather.WeatherProvider {
        id: searchProvider
        objectName: "wallpaperLocationProvider"
        enabled: false
        transport: form.weatherTransport
    }
    FileDialog {
        id: fileDialog
        title: form.tr("로컬 애니메이션 선택", "Choose a local animation")
        fileMode: FileDialog.OpenFile
        nameFilters: [form.tr("애니메이션", "Animations") + " (*.gif *.mp4 *.webm *.mkv *.mov *.m4v *.ogv)", form.tr("모든 파일", "All files") + " (*)"]
        onAccepted: form.cfg_AnimationSource = selectedFile.toString()
    }

    Column {
        id: fields
        width: form.availableWidth
        spacing: 10
        Controls.Label {
            width: fields.width
            text: form.tr("마시멜로 배경", "Marshmallow wallpaper")
            font.pixelSize: 22
            font.bold: true
            wrapMode: Text.WordWrap
        }
        Detail {
            text: form.tr("이 창에서 적용하면 현재 바탕화면 또는 잠금화면의 배경이 바뀝니다. 여기 설정은 셸과 별도로 저장됩니다.",
                          "Apply here to change this desktop or lock-screen wallpaper. These options are saved separately from the shell.")
        }
        FieldLabel { text: form.tr("배경 모드", "Wallpaper mode") }
        Combo {
            objectName: "wallpaperMode"
            Accessible.name: form.tr("배경 모드", "Wallpaper mode")
            model: form.modes
            currentIndex: form.indexOf(form.modes, form.cfg_Mode)
            onActivated: index => form.cfg_Mode = form.modes[index].id
        }
        FieldLabel { text: form.tr("팔레트", "Palette") }
        Combo {
            objectName: "wallpaperPalette"
            Accessible.name: form.tr("팔레트", "Palette")
            model: Palettes.entries
            textRole: form.korean ? "ko" : "en"
            currentIndex: Palettes.indexOf(form.cfg_Palette)
            onActivated: index => form.cfg_Palette = Palettes.entries[index].id
        }

        Rectangle {
            id: preview
            width: fields.width
            height: 170
            color: form.scenePalette.view
            radius: 12
            clip: true
            Image {
                anchors.fill: parent
                source: Qt.resolvedUrl("../images/" + form.scenePalette.id + "-Landscape.svg")
                sourceSize.width: 800
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
            }
            Weather.WeatherScene {
                objectName: "wallpaperScenePreview"
                anchors.fill: parent
                visible: form.weatherMode
                scene: form.cfg_ManualScene
                isDay: form.cfg_ManualDay
                animated: form.cfg_Animated
                reducedMotion: form.cfg_ReducedMotion
                active: visible && form.previewActive
                intensity: form.cfg_Intensity
                colors: ({paper: form.scenePalette.view, card: form.scenePalette.card, tint: form.scenePalette.tint,
                          berry: form.scenePalette.accent, ink: form.scenePalette.ink, secondary: form.scenePalette.secondary})
            }
            Weather.AnimatedWallpaper {
                id: animationPreview
                objectName: "wallpaperAnimationPreview"
                anchors.fill: parent
                visible: form.animationMode
                source: visible ? form.cfg_AnimationSource : ""
                active: visible && form.previewActive
                animated: form.cfg_Animated
                reducedMotion: form.cfg_ReducedMotion
                korean: form.korean
            }
        }
        Detail {
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            text: form.tr("미리보기는 수동 장면입니다. 실제 날씨와 낮·밤은 배경에 적용한 뒤 선택한 지역에 맞춰집니다.",
                          "The preview uses the manual scene. After applying, live weather and day/night follow the selected location.")
        }

        Check {
            objectName: "wallpaperFollowShell"
            visible: form.weatherMode
            text: form.tr("터치 셸의 날씨 장면 따르기", "Follow the touch shell's weather scene")
            checked: form.cfg_FollowShell
            onToggled: form.cfg_FollowShell = checked
        }
        Detail {
            objectName: "wallpaperFollowShellDetail"
            visible: form.weatherMode
            text: form.cfg_FollowShell
                ? form.tr("셸의 ‘날씨와 배경’에서 고른 장면·날씨 움직임·장면 강도를 씁니다. 셸에서 고른 ‘현재 날씨’는 아래에서 이 배경의 지역과 날씨 요청을 허용했을 때만 따릅니다. 셸 설정이 없으면 아래 값을 씁니다.",
                          "Uses the scene, weather motion and intensity chosen in the shell's Weather page. The shell's “current weather” is followed only when this wallpaper has its own location and weather permission below. Without shell settings the values below apply.")
                : form.tr("아래 장면·움직임·강도만 씁니다.", "Only the scene, motion and intensity below are used.")
        }
        FieldLabel { visible: form.weatherMode; text: form.tr("장면 선택", "Scene source") }
        Combo {
            objectName: "wallpaperWeatherSource"
            visible: form.weatherMode
            Accessible.name: form.tr("장면 선택", "Scene source")
            model: [{id: "manual", label: form.tr("직접 선택 · 네트워크 없음", "Manual · no network")}, {id: "live", label: form.tr("선택한 지역의 실시간 날씨", "Live weather for the selected location")}]
            currentIndex: form.cfg_WeatherSource === "live" ? 1 : 0
            onActivated: index => form.cfg_WeatherSource = index === 1 ? "live" : "manual"
        }
        Combo {
            objectName: "wallpaperManualScene"
            visible: form.weatherMode && form.cfg_WeatherSource !== "live"
            Accessible.name: form.tr("수동 날씨 장면", "Manual weather scene")
            model: form.scenes
            currentIndex: form.indexOf(form.scenes, form.cfg_ManualScene)
            onActivated: index => form.cfg_ManualScene = form.scenes[index].id
        }
        Check {
            objectName: "wallpaperManualDay"
            visible: form.weatherMode && form.cfg_WeatherSource !== "live"
            text: form.tr("낮 장면", "Daytime scene")
            checked: form.cfg_ManualDay
            onToggled: form.cfg_ManualDay = checked
        }
        Check {
            objectName: "wallpaperWeatherConsent"
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            text: form.tr("지역 검색과 날씨 요청 허용", "Allow location search and weather requests")
            checked: form.cfg_WeatherEnabled
            onToggled: form.cfg_WeatherEnabled = checked
        }
        Detail {
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            text: form.tr("검색어와 선택한 지역 좌표를 Open-Meteo에 전송합니다. 자동 위치 추적은 하지 않습니다. 지역을 선택하기 전에는 날씨를 요청하지 않습니다.",
                          "Search terms and the selected coordinates are sent to Open-Meteo. Your device location is not tracked. Weather is requested only after choosing a location.")
        }
        Input {
            id: searchField
            objectName: "wallpaperLocationSearch"
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            enabled: form.cfg_WeatherEnabled
            placeholderText: form.tr("도시 또는 지역 이름", "City or region")
            Accessible.name: placeholderText
            onAccepted: form.searchLocation()
        }
        Action {
            objectName: "wallpaperSearchButton"
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            enabled: form.cfg_WeatherEnabled && searchField.text.trim().length >= 2 && !searchProvider.searching
            text: searchProvider.searching ? form.tr("검색 중…", "Searching…") : form.tr("지역 검색", "Search locations")
            onClicked: form.searchLocation()
        }
        Repeater {
            model: form.weatherMode && form.cfg_WeatherSource === "live" && form.cfg_WeatherEnabled ? searchProvider.results : []
            Action {
                required property var modelData
                objectName: "wallpaperLocation_" + modelData.id
                text: modelData.label
                contentItem: Controls.Label {
                    text: parent.text
                    font: parent.font
                    horizontalAlignment: Text.AlignLeft
                    verticalAlignment: Text.AlignVCenter
                    wrapMode: Text.WordWrap
                }
                onClicked: form.selectLocation(modelData)
            }
        }
        Detail {
            objectName: "wallpaperSearchStatus"
            visible: form.weatherMode && form.cfg_WeatherSource === "live"
            text: searchProvider.searchError || (form.locationValid ? form.tr("선택한 지역: ", "Selected location: ") + form.cfg_LocationName
                : form.tr("지역을 선택하면 실시간 날씨를 사용할 수 있습니다.", "Choose a location to use live weather."))
        }
        Action {
            objectName: "wallpaperForgetLocation"
            visible: form.weatherMode && form.cfg_WeatherSource === "live" && form.locationValid
            text: form.tr("저장된 지역 지우기", "Clear saved location")
            onClicked: { form.cfg_LocationName = ""; form.cfg_Latitude = 91; form.cfg_Longitude = 181; }
        }
        Detail {
            visible: form.weatherMode
            text: form.tr("Open-Meteo · 기상 모델 기반. 눈 쌓임은 시각 효과이며 실제 적설량이 아닙니다.",
                          "Open-Meteo · weather model data. Snow accumulation is a visual effect, not a measured depth.")
        }
        FieldLabel { visible: form.weatherMode; text: form.tr("효과 강도", "Effect intensity") }
        Controls.Slider {
            objectName: "wallpaperIntensity"
            width: fields.width
            implicitHeight: Math.max(48, implicitBackgroundHeight + topInset + bottomInset, implicitHandleHeight + topPadding + bottomPadding)
            visible: form.weatherMode
            from: 0; to: 1; stepSize: 0.05
            value: form.cfg_Intensity
            Accessible.name: form.tr("효과 강도", "Effect intensity")
            onMoved: form.cfg_Intensity = value
            onActiveFocusChanged: if (activeFocus) form.reveal(this)
        }

        FieldLabel { visible: form.animationMode; text: form.tr("로컬 GIF 또는 동영상", "Local GIF or video") }
        Input {
            objectName: "wallpaperAnimationPath"
            visible: form.animationMode
            text: form.cfg_AnimationSource
            placeholderText: form.tr("파일을 선택하거나 절대 경로를 입력하세요", "Choose a file or enter an absolute path")
            Accessible.name: form.tr("애니메이션 파일 경로", "Animation file path")
            onEditingFinished: form.cfg_AnimationSource = text
        }
        Action {
            objectName: "wallpaperChooseFile"
            visible: form.animationMode
            text: form.tr("파일 선택…", "Choose file…")
            onClicked: fileDialog.open()
        }
        Action {
            objectName: "wallpaperClearFile"
            visible: form.animationMode && form.cfg_AnimationSource !== ""
            text: form.tr("파일 선택 지우기", "Clear selected file")
            onClicked: form.cfg_AnimationSource = ""
        }
        Detail {
            objectName: "wallpaperAnimationStatus"
            visible: form.animationMode
            text: animationPreview.error || form.tr("영상은 항상 무음으로 반복됩니다. GIF는 Qt Quick, 동영상은 설치된 Qt Multimedia와 코덱을 사용합니다. 재생할 수 없으면 마시멜로 그림을 표시합니다.",
                "Videos always loop silently. GIFs use Qt Quick; videos require Qt Multimedia and installed codecs. Artwork appears when playback is unavailable.")
        }
        Check {
            objectName: "wallpaperAnimated"
            visible: form.weatherMode || form.animationMode
            text: form.tr("애니메이션 재생", "Play animations")
            checked: form.cfg_Animated
            onToggled: form.cfg_Animated = checked
        }
        Check {
            objectName: "wallpaperReducedMotion"
            visible: form.weatherMode || form.animationMode
            text: form.tr("동작 줄이기 · 배경 움직임 정지", "Reduce motion · pause the background")
            checked: form.cfg_ReducedMotion
            onToggled: form.cfg_ReducedMotion = checked
        }
        Detail {
            visible: form.weatherMode || form.animationMode
            text: form.tr("숨겨지거나 동작 줄이기가 켜지면 재생이 멈춥니다. 아직 재생하지 않은 동영상은 기본 그림을 표시할 수 있습니다.",
                "Playback pauses while hidden or when reduced motion is enabled. A video that has not started yet may show the default artwork.")
        }
        Check {
            objectName: "wallpaperProtectClock"
            text: form.tr("잠금화면 글자 보호", "Protect lock-screen text")
            checked: form.cfg_ProtectClock
            onToggled: form.cfg_ProtectClock = checked
        }
        Detail {
            text: form.tr("시계와 암호 입력 뒤의 대비를 보정합니다. 바탕화면에서 장면 본래의 색을 보려면 끄세요. 위 미리보기에는 보정을 적용하지 않습니다.",
                "Adds contrast behind the clock and password field. Turn this off on the desktop to see the original scene colors. The preview above is untinted.")
        }
    }
}
