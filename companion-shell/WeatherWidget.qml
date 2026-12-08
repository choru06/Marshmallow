// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "weather/WeatherLogic.js" as WeatherLogic

ColumnLayout {
    id: widget
    required property var theme
    required property var weather
    property bool compact: false
    readonly property var reading: weather && weather.dataValid ? weather.data : null
    readonly property string unit: weather ? weather.units : "celsius"
    readonly property string scene: reading ? WeatherLogic.sceneForCode(reading.code) : ""
    readonly property bool staleReading: !!reading && !!weather && weather.stale === true
    readonly property bool configured: !!weather && weather.enabled && weather.locationValid
    // unset / off / loading / offline / waiting / ready (WeatherLogic.widgetState).
    readonly property string view: WeatherLogic.widgetState(!!weather && weather.enabled, !!weather && weather.locationValid,
        !!reading, !!weather && weather.loading, weather ? weather.error : "")
    // The provider's minute clock; no timer of its own.
    readonly property string updatedText: reading && weather ? WeatherLogic.updatedAgoText(reading.fetchedAt, weather.clockNow) : ""
    readonly property string placeName: weather && weather.locationName ? weather.locationName : ""
    signal configureRequested()
    spacing: compact ? 8 : 12
    MotionStyle {
        id: motion
        theme: widget.theme
        channel: "controls"
        onSignatureChanged: if (sceneGlyph) sceneGlyph.settle()
    }
    // Coming back into view (for example after waking the laptop) catches up
    // at once when the reading is due; refreshIfDue() never adds requests.
    onVisibleChanged: if (visible && weather && typeof weather.refreshIfDue === "function") weather.refreshIfDue()

    RowLayout {
        objectName: "weatherReadingRow"
        // Without a location there is nothing to show: no "—" placeholder.
        visible: !!widget.reading || widget.configured
        Layout.fillWidth: true
        spacing: 12
        Text {
            Layout.preferredWidth: 52
            id: sceneGlyph
            objectName: "weatherObservationGlyph"
            readonly property bool canAnimate: widget.visible && visible && !!widget.reading
                && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
            onCanAnimateChanged: if (!canAnimate && sceneSwap) settle()
            function settle() {
                sceneSwap.stop();
                scale = 1;
                opacity = 1;
            }
            onVisibleChanged: if (!visible && sceneSwap) settle()
            onTextChanged: {
                if (!sceneSwap) return;
                if (canAnimate && motion.spatial && text !== "") sceneSwap.restart();
                else settle();
            }
            SequentialAnimation {
                id: sceneSwap
                ParallelAnimation {
                    NumberAnimation { target: sceneGlyph; property: "scale"; to: 0.84; duration: motion.duration("press"); easing.type: Easing.OutCubic }
                    NumberAnimation { target: sceneGlyph; property: "opacity"; to: motion.fade ? 0.5 : 1; duration: motion.duration("press"); easing.type: Easing.OutCubic }
                }
                ParallelAnimation {
                    NumberAnimation {
                        target: sceneGlyph; property: "scale"; to: 1
                        duration: motion.duration("settle")
                        easing.type: motion.easing("settle")
                        easing.bezierCurve: motion.bezierCurve("settle")
                        easing.overshoot: motion.overshoot
                    }
                    NumberAnimation { target: sceneGlyph; property: "opacity"; to: 1; duration: motion.duration("fade"); easing.type: Easing.OutCubic }
                }
            }
            text: WeatherLogic.observationGlyph(widget.reading)
            horizontalAlignment: Text.AlignHCenter
            color: widget.theme.berry
            font.family: widget.theme.fontFamily
            font.pixelSize: 40
            Accessible.ignored: true
        }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 4
            Text {
                objectName: "weatherPlace"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                // A long "도시 · 도 · 나라" label ends in "…" on one line;
                // the spoken summary below keeps the whole name.
                text: widget.placeName || "날씨"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                maximumLineCount: 1
                color: widget.theme.secondary
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption + 1
                Accessible.ignored: !!widget.reading
            }
            Text {
                objectName: "weatherTemperature"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: widget.reading ? WeatherLogic.temperatureText(widget.reading.temperature, widget.unit) : "—"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.variableAxes: widget.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: widget.compact ? 30 : 36
                Accessible.role: Accessible.StaticText
                // One sentence: "서울, 맑음, 3도, 체감 영하 1도".
                Accessible.name: WeatherLogic.observationSummary(widget.placeName, widget.reading, widget.unit, widget.staleReading)
            }
        }
        TouchButton {
            id: refreshButton
            objectName: "weatherRefresh"
            theme: widget.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            symbol: "restart"
            // Keep the Tab stop during a request, just like the retry action.
            // The provider also rejects duplicate requests; the button never
            // dispatches them while busy, including through keyboard activation.
            readonly property bool busy: widget.configured && widget.weather.loading
            label: busy ? "날씨를 새로 받는 중" : "날씨 새로 고침"
            enabled: widget.configured
            onClicked: { if (enabled && !busy) widget.weather.refresh(); }
        }
    }
    Text {
        Layout.fillWidth: true
        objectName: "weatherCondition"
        text: widget.reading ? WeatherLogic.conditionLabel(widget.reading.code)
            : widget.view === "loading" ? "날씨를 받는 중…"
            : widget.view === "off" ? "날씨 사용이 꺼져 있습니다."
            : widget.view === "unset" ? "지역을 고르면 날씨가 나옵니다."
            : "아직 날씨를 받지 못했습니다."
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.theme.ink
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.control
        // With a reading the temperature's summary already says it.
        Accessible.ignored: !!widget.reading
    }
    Text {
        // The small card's one extra line from values already received.
        objectName: "weatherDetailLine"
        Layout.fillWidth: true
        visible: widget.compact && text !== ""
        text: widget.reading ? WeatherLogic.detailLine(widget.reading, widget.unit) : ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption + 1
    }
    GridLayout {
        visible: !!widget.reading && !widget.compact
        Layout.fillWidth: true
        columns: width >= 260 ? 2 : 1
        columnSpacing: 12
        rowSpacing: 6
        Repeater {
            model: widget.reading ? [
                "체감 " + WeatherLogic.temperatureText(widget.reading.apparent, widget.unit),
                "바람 " + WeatherLogic.windText(widget.reading.wind, widget.unit),
                "강수 " + WeatherLogic.amountText(widget.reading.precipitation, "mm", widget.unit),
                "눈 " + WeatherLogic.amountText(widget.reading.snowfall, "cm", widget.unit)
            ] : []
            Text {
                required property string modelData
                Layout.fillWidth: true
                text: modelData
                wrapMode: Text.Wrap
                color: widget.theme.secondary
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption + 1
            }
        }
    }
    Text {
        objectName: "weatherStatus"
        Layout.fillWidth: true
        visible: text !== ""
        text: widget.weather && widget.weather.loading && widget.reading
            ? (widget.staleReading ? "이전 날씨 · " : "") + "날씨를 새로 받는 중…"
            : widget.weather && widget.weather.error ? (widget.reading ? "이전 날씨 · " : "") + widget.weather.error
            : widget.weather && widget.weather.stale ? "이전 날씨 · " + (widget.updatedText ? widget.updatedText + " · " : "") + "새로 고쳐 주세요."
            // Device time with its zone: a city elsewhere must not read as local time there.
            : widget.reading ? (widget.updatedText ? widget.updatedText + " · " : "")
                + "예보 기준 " + Qt.formatDateTime(new Date(widget.reading.updatedAt), "M/d HH:mm t") + " (이 기기 시각)" : ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.weather && widget.weather.error ? widget.theme.berry : widget.theme.secondary
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.caption
        Accessible.role: widget.weather && widget.weather.error ? Accessible.AlertMessage : Accessible.StaticText
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            objectName: "weatherAttribution"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: widget.reading ? "Open-Meteo" : ""
            elide: Text.ElideRight
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption
        }
        TouchButton {
            id: retryButton
            objectName: "weatherRetry"
            theme: widget.theme
            baseHeight: 48
            // Its own retry is running: it stays (and stays enabled) so
            // keyboard focus is not dropped while the request is out.
            property bool retrying: false
            readonly property bool busy: widget.configured && widget.weather.loading
            text: busy ? "받는 중…" : "다시 시도"
            label: busy ? "날씨를 받는 중" : "날씨 다시 받기"
            // After a failure, with or without an older reading.
            visible: widget.configured && (widget.weather.error !== "" || retrying)
            strong: widget.view === "offline"
            onClicked: {
                if (busy || !widget.configured || !visible || !enabled) return;
                retrying = true;
                if (!widget.weather.refresh()) retrying = false;
            }
            // Runs after the reply handler has set data or error. On success
            // the button goes; focus moves to the refresh button beside it.
            function settle() {
                if (widget.configured && widget.weather.loading) return;
                const focused = activeFocus;
                retrying = false;
                if (!visible && focused && refreshButton.visible) refreshButton.forceActiveFocus(Qt.OtherFocusReason);
            }
        }
        Connections {
            target: widget.weather
            ignoreUnknownSignals: true
            function onLoadingChanged() {
                // The provider sets loading before clearing the old error.
                if (widget.weather.loading && widget.weather.error !== "") retryButton.retrying = true;
                else if (!widget.weather.loading && retryButton.retrying) retrySettle.restart();
            }
            // A retry belongs to its location, not the next city's request.
            function onLocationKeyChanged() {
                retrySettle.stop();
                retryButton.retrying = false;
            }
            function onEnabledChanged() {
                if (!widget.weather.enabled) {
                    retrySettle.stop();
                    retryButton.retrying = false;
                }
            }
        }
        Timer {
            id: retrySettle
            interval: 0
            onTriggered: retryButton.settle()
        }
        TouchButton {
            objectName: "weatherConfigure"
            theme: widget.theme
            baseHeight: 48
            text: widget.view === "unset" ? "지역 고르기" : widget.view === "off" ? "설정 열기" : "지역"
            label: widget.view === "off" ? "날씨 사용 설정 열기" : "날씨 지역 설정"
            // The one thing to do when no location is set or weather is off.
            plain: !strong
            strong: widget.view === "unset" || widget.view === "off"
            onClicked: widget.configureRequested()
        }
    }
}
