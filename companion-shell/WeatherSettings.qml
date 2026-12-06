// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "weather" as Weather
import "weather/WeatherLogic.js" as WeatherLogic

ColumnLayout {
    id: settings
    required property var theme
    required property var weather
    readonly property var options: theme.editingOptions
    readonly property var reading: weather && weather.dataValid ? weather.data : null
    readonly property var modes: [["live", "현재 날씨"], ["clear", "맑음"], ["cloudy", "흐림"], ["rain", "비"], ["snow", "눈"], ["storm", "뇌우"], ["fog", "안개"]]
    signal openLockScreenSettings()
    // weatherSceneMode/Animations/Intensity drive this preview and the
    // Marshmallow wallpaper in weather mode, which reads them read-only from
    // the settings file (data/.../contents/ui/ShellSettings.qml).
    signal openWallpaperSettings()
    spacing: 16
    // A response is only actionable for the query still in the field. The
    // provider's token invalidation also rejects replies that arrive after abort.
    readonly property string query: WeatherLogic.safeText(search.text, 80)
    readonly property bool searchMatches: !!weather && query !== "" && query === weather.searchedQuery
    readonly property bool canSearch: !!weather && query.length >= 2 && !search.inputMethodComposing
        && !(searchMatches && weather.searching)
    readonly property bool canChoose: searchMatches && !search.inputMethodComposing && !weather.searching
        && !theme.optionsSaving && theme.settingsWritable
    function clearSearch() {
        if (!weather) return;
        if (typeof weather.abortSearch === "function") weather.abortSearch();
        weather.results = [];
        weather.searchError = "";
        weather.searchedQuery = "";
    }
    // Editing is local only: no implicit request, including when typing a
    // Korean syllable. Normalization is the same as the provider's.
    onQueryChanged: if (weather && query !== weather.searchedQuery
            && (weather.searchedQuery || weather.searching || weather.results.length || weather.searchError)) clearSearch()
    Component.onDestruction: clearSearch()
    function submitSearch() {
        if (!canSearch) return false;
        return weather.search(query);
    }
    function focusFirstResult() {
        if (!canChoose) return false;
        const first = resultRows.itemAt(0);
        if (!first || !first.enabled) return false;
        first.forceActiveFocus(Qt.TabFocusReason);
        return true;
    }

    function chooseLocation(location) {
        if (!canChoose || !location) return false;
        // Recheck membership against the current response, not just the
        // delegate's data: a delegate can outlive a model update briefly.
        const current = weather.results.find(item => item.id === location.id
            && item.latitude === location.latitude && item.longitude === location.longitude && item.label === location.label);
        if (!current || !WeatherLogic.validCoordinates(current.latitude, current.longitude)) return false;
        const name = String(current.label || current.name || "").trim().slice(0, 160);
        if (!name || typeof theme.setOptions !== "function") return false;
        return theme.setOptions({weatherEnabled: true, weatherLocationName: name,
            weatherLatitude: current.latitude, weatherLongitude: current.longitude}, "날씨 지역을 저장했습니다.");
    }
    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: settings.theme.secondary
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
    }
    // Caveats stay folded; assistive technology still gets them from the button.
    component Details: ColumnLayout {
        id: details
        required property string name
        required property string body
        property string about: ""
        property bool open: false
        Layout.fillWidth: true
        spacing: 4
        TouchButton {
            objectName: details.name + "Toggle"
            theme: settings.theme
            plain: true
            text: details.open ? "자세히 닫기" : "자세히"
            label: details.about + " " + text
            Accessible.description: details.body
            Accessible.checkable: true
            Accessible.checked: details.open
            onClicked: details.open = !details.open
        }
        Caption {
            objectName: details.name
            visible: details.open
            text: details.body
        }
    }
    component Heading: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: settings.theme.ink
        font.family: settings.theme.fontFamily
        font.variableAxes: settings.theme.fontAxes(Font.Bold)
        font.weight: Font.Bold
        font.pixelSize: settings.theme.typeScale.body + 1
        Accessible.role: Accessible.Heading
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 620 ? 2 : 1
        columnSpacing: 24
        rowSpacing: 24
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 12
            Heading { text: "지역" }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TextField {
                    id: search
                    objectName: "weatherLocationSearch"
                    Layout.fillWidth: true
                    implicitHeight: 52
                    maximumLength: 80
                    placeholderText: "도시·지역 이름"
                    Accessible.name: "날씨를 볼 도시 또는 지역 검색"
                    selectByMouse: true
                    leftPadding: 14
                    rightPadding: 14
                    color: settings.theme.ink
                    placeholderTextColor: settings.theme.secondary
                    selectionColor: settings.theme.berry
                    selectedTextColor: settings.theme.paper
                    font.family: settings.theme.fontFamily
                    font.pixelSize: settings.theme.typeScale.control
                    onAccepted: settings.submitSearch()
                    Keys.onDownPressed: event => {
                        event.accepted = settings.focusFirstResult();
                    }
                    background: Rectangle {
                        radius: settings.theme.radius
                        color: settings.theme.card
                        border.width: search.activeFocus ? 2 : 0
                        border.color: settings.theme.berry
                    }
                }
                TouchButton {
                    objectName: "weatherSearch"
                    theme: settings.theme
                    baseHeight: 52
                    text: "검색"
                    enabled: settings.canSearch
                    onClicked: settings.submitSearch()
                }
            }
            Caption {
                objectName: "weatherSearchPrivacy"
                visible: !settings.searchMatches || (!settings.weather.searching && !settings.weather.searchError && settings.weather.results.length === 0)
                text: "검색어는 Open-Meteo로 전송"
            }
            Caption {
                objectName: "weatherSearchStatus"
                visible: text !== ""
                text: !settings.searchMatches ? "" : settings.weather.searching ? "지역을 검색하고 있습니다…" : settings.weather.searchError
                color: settings.searchMatches && settings.weather.searchError ? settings.theme.berry : settings.theme.secondary
                Accessible.role: settings.searchMatches && settings.weather.searchError ? Accessible.AlertMessage : Accessible.StaticText
            }
            Repeater {
                id: resultRows
                model: settings.searchMatches ? settings.weather.results : []
                Button {
                    id: result
                    required property var modelData
                    objectName: "weatherLocation_" + modelData.id
                    Layout.fillWidth: true
                    implicitHeight: Math.max(64, placeLabel.implicitHeight + 20)
                    leftPadding: 14
                    rightPadding: 14
                    enabled: settings.canChoose
                    focusPolicy: Qt.StrongFocus
                    Accessible.name: modelData.label + ", 이 지역의 날씨 사용"
                    onClicked: settings.chooseLocation(modelData)
                    Keys.onReturnPressed: event => {
                        event.accepted = true;
                        if (!event.isAutoRepeat && enabled) click();
                    }
                    Keys.onEnterPressed: event => {
                        event.accepted = true;
                        if (!event.isAutoRepeat && enabled) click();
                    }
                    background: PressSurface {
                        theme: settings.theme
                        pressed: result.down
                        hovered: result.hovered
                        keyboardFocus: result.visualFocus
                        curve: settings.theme.radius
                        selected: settings.options.weatherLatitude === result.modelData.latitude
                            && settings.options.weatherLongitude === result.modelData.longitude && !!settings.options.weatherLocationName
                    }
                    contentItem: Text {
                        id: placeLabel
                        text: result.modelData.label
                        textFormat: Text.PlainText
                        wrapMode: Text.Wrap
                        maximumLineCount: 3
                        elide: Text.ElideRight
                        color: settings.theme.ink
                        font.family: settings.theme.fontFamily
                        font.pixelSize: settings.theme.typeScale.control
                        verticalAlignment: Text.AlignVCenter
                    }
                }
            }
            Caption {
                objectName: "weatherSavedLocation"
                text: settings.options.weatherLocationName ? "저장한 지역 · " + settings.options.weatherLocationName : "선택한 지역이 없습니다."
            }
            Group {
                theme: settings.theme
                ListRow {
                    id: enabledToggle
                    objectName: "weatherEnabledToggle"
                    theme: settings.theme
                    text: "이 지역의 날씨 사용"
                    note: settings.options.weatherLocationName ? "30분마다 갱신" : "지역 선택 필요"
                    toggle: true
                    current: settings.options.weatherEnabled
                    enabled: !!settings.options.weatherLocationName
                    divider: false
                    onClicked: settings.theme.toggleOption("weatherEnabled")
                }
            }
            Segmented {
                objectName: "weatherUnits"
                theme: settings.theme
                Layout.fillWidth: true
                // Covers wind and rain/snow too (WeatherLogic.windText/amountText).
                label: "단위"
                options: [["celsius", "°C · km/h · mm"], ["fahrenheit", "°F · mph · in"]]
                current: settings.options.weatherUnits
                onChosen: value => settings.theme.setOption("weatherUnits", value)
            }
            TouchButton {
                objectName: "weatherForgetLocation"
                theme: settings.theme
                text: "지역 지우기"
                enabled: !!settings.options.weatherLocationName
                onClicked: settings.theme.setOptions({weatherEnabled: false, weatherLocationName: "", weatherLatitude: 0, weatherLongitude: 0}, "저장한 날씨 지역을 지웠습니다.")
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            spacing: 12
            Heading { text: "날씨 장면" }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 184
                radius: settings.theme.radius
                clip: true
                color: settings.theme.paper
                Weather.WeatherScene {
                    objectName: "weatherScenePreview"
                    anchors.fill: parent
                    scene: WeatherLogic.resolveScene(settings.options.weatherSceneMode, settings.reading)
                    isDay: !settings.reading || settings.reading.isDay
                    animated: settings.options.weatherAnimations && settings.options.animationsEnabled
                    reducedMotion: settings.options.reducedMotion
                    intensity: settings.options.weatherIntensity / 100
                    active: settings.visible
                    colors: ({paper: settings.theme.paper, card: settings.theme.card, tint: settings.theme.tint,
                        berry: settings.theme.berry, ink: settings.theme.ink, secondary: settings.theme.secondary})
                }
            }
            Caption {
                text: settings.options.weatherSceneMode === "live"
                    ? settings.reading ? "현재 날씨 · " + WeatherLogic.conditionLabel(settings.reading.code) : "날씨 대기 중 · 맑음"
                    : "장면 고정 · 예보는 실제"
            }
            GridLayout {
                objectName: "weatherSceneChoices"
                Layout.fillWidth: true
                columns: width >= 320 ? 4 : 3
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: settings.modes
                    Button {
                        id: choice
                        required property var modelData
                        objectName: "weatherMode_" + modelData[0]
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        implicitHeight: 48
                        focusPolicy: Qt.StrongFocus
                        Accessible.role: Accessible.RadioButton
                        Accessible.name: modelData[1] + " 장면"
                        Accessible.checkable: true
                        Accessible.checked: settings.options.weatherSceneMode === modelData[0]
                        onClicked: settings.theme.setOption("weatherSceneMode", modelData[0])
                        background: PressSurface {
                            theme: settings.theme
                            selected: settings.options.weatherSceneMode === choice.modelData[0]
                            keyboardFocus: choice.visualFocus
                            pressed: choice.down
                            hovered: choice.hovered
                            curve: settings.theme.radius
                        }
                        contentItem: Text {
                            text: choice.modelData[1]
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            color: settings.options.weatherSceneMode === choice.modelData[0] ? settings.theme.berry : settings.theme.ink
                            font.family: settings.theme.fontFamily
                            font.pixelSize: settings.theme.typeScale.control
                            elide: Text.ElideRight
                        }
                    }
                }
            }
            Group {
                theme: settings.theme
                ListRow {
                    objectName: "weatherAnimationsToggle"
                    theme: settings.theme
                    text: "날씨 움직임"
                    note: settings.options.reducedMotion ? "움직임 줄이기 켜짐" : ""
                    Accessible.description: note || "햇살·빗방울·내리는 눈"
                    toggle: true
                    current: settings.options.weatherAnimations
                    onClicked: settings.theme.toggleOption("weatherAnimations")
                }
                AdjustRow {
                    theme: settings.theme
                    title: "장면 강도"
                    keyName: "weatherIntensity"
                    value: settings.options.weatherIntensity
                    minimum: 0
                    maximum: 100
                    increment: 10
                    unit: "%"
                    divider: false
                    onSettled: value => settings.theme.setOption("weatherIntensity", value)
                }
            }
            WeatherWidget {
                objectName: "weatherSettingsWidget"
                theme: settings.theme
                weather: settings.weather
                Layout.fillWidth: true
                compact: true
                // A saved place with weather off needs the switch, not a new search.
                onConfigureRequested: (settings.options.weatherLocationName && !settings.options.weatherEnabled
                    ? enabledToggle : search).forceActiveFocus(Qt.TabFocusReason)
            }
            Details {
                name: "weatherSceneReach"
                about: "날씨 장면 적용 범위"
                body: "‘마시멜로 날씨’ 배경을 날씨 장면 모드로 쓰는 바탕화면·잠금화면도 이 장면·움직임·강도를 따릅니다. ‘현재 날씨’는 그 배경에서 지역과 날씨 요청을 허용했을 때만 따릅니다. 배경 종류와 지역은 각 설정에서 고릅니다."
            }
            Flow {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "weatherOpenWallpaper"
                    theme: settings.theme
                    baseHeight: 48
                    text: "바탕화면 설정"
                    onClicked: settings.openWallpaperSettings()
                }
                TouchButton {
                    objectName: "weatherOpenLockScreen"
                    theme: settings.theme
                    baseHeight: 48
                    text: "잠금화면 설정"
                    onClicked: settings.openLockScreenSettings()
                }
            }
        }
    }
    TouchButton {
        objectName: "weatherProviderLink"
        theme: settings.theme
        baseHeight: 48
        Layout.fillWidth: true
        text: "자료: Open-Meteo · GeoNames"
        label: "Open-Meteo 날씨 제공자 웹사이트 열기"
        plain: true
        onClicked: Qt.openUrlExternally("https://open-meteo.com/")
    }
}
