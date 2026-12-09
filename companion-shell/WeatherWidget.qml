// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import QtQuick.Shapes
import "weather/WeatherLogic.js" as WeatherLogic
import "design.js" as Design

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
    // Readout and actions get their full intrinsic space before the
    // decorative glyph. A narrow card reflows instead of hiding a digit.
    function readingColumns(available, textWidth, gap) {
        const size = v => Number.isFinite(v) ? Math.max(0, v) : 0;
        const width = size(available), spacing = size(gap);
        const pair = 52 + 48 + spacing;
        return width >= pair + spacing + Math.max(80, Math.ceil(size(textWidth)) + 2) ? 3
            : width >= pair ? 2 : 1;
    }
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

    GridLayout {
        id: readingRow
        objectName: "weatherReadingRow"
        // Without a location there is nothing to show: no "—" placeholder.
        visible: !!widget.reading || widget.configured
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        columns: widget.readingColumns(width, temperatureMetrics.advanceWidth, columnSpacing)
        columnSpacing: 12
        rowSpacing: 6
        TextMetrics { id: temperatureMetrics; text: temperatureReadout.text; font: temperatureReadout.font }
        Item {
            Layout.row: 0
            Layout.column: 0
            Layout.minimumWidth: 0
            Layout.preferredWidth: Math.min(52, readingRow.width)
            implicitHeight: 48
            id: sceneGlyph
            objectName: "weatherObservationGlyph"
            readonly property string text: WeatherLogic.observationGlyph(widget.reading)
            readonly property var art: WeatherLogic.observationArt(widget.reading)
            readonly property bool simple: (widget.theme.effectiveGraphicsQuality || widget.theme.graphicsQuality) === "simple"
            readonly property bool rich: !simple && widget.theme.highContrast !== true
                && widget.theme.reduceTransparency !== true
            readonly property real gloss: Number.isFinite(widget.theme.glossStrength)
                ? Math.max(0, Math.min(100, widget.theme.glossStrength)) / 100 : 0.6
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
            Accessible.ignored: true
            // Economy keeps the original glyph. Rich and high-contrast
            // modes use the same fixed vector geometry; only glaze differs.
            Text {
                objectName: "weatherGlyphFallback"
                anchors.centerIn: parent
                visible: sceneGlyph.simple
                text: sceneGlyph.text
                color: widget.theme.highContrast === true ? widget.theme.ink : widget.theme.berry
                font.family: widget.theme.fontFamily
                font.pixelSize: 40
                Accessible.ignored: true
            }
            Loader {
                objectName: "weatherArtLoader"
                anchors.centerIn: parent
                width: 48; height: 48
                scale: Math.min(1, Math.max(0, sceneGlyph.width / width),
                    Math.max(0, sceneGlyph.height / height))
                active: !sceneGlyph.simple && sceneGlyph.art !== null && sceneGlyph.canAnimate
                visible: active
                Accessible.ignored: true
                sourceComponent: Shape {
                    id: artShape
                    objectName: "weatherSugarArt"
                    preferredRendererType: Shape.CurveRenderer
                    readonly property var art: sceneGlyph.art
                    readonly property color outline: widget.theme.highContrast === true
                        ? widget.theme.ink : widget.theme.berry
                    readonly property bool glazed: !!art && art.highlight !== ""
                        && sceneGlyph.rich && sceneGlyph.gloss > 0
                    ShapePath {
                        strokeWidth: artShape.art && artShape.art.body ? (widget.theme.highContrast === true ? 2 : 1.5) : -1
                        strokeColor: artShape.outline
                        fillColor: artShape.art && artShape.art.body
                            ? widget.theme.highContrast === true ? widget.theme.paper : widget.theme.tint : "transparent"
                        capStyle: ShapePath.RoundCap
                        joinStyle: ShapePath.RoundJoin
                        PathSvg { path: artShape.art && artShape.art.body ? artShape.art.body : "M 0 0" }
                    }
                    ShapePath {
                        strokeWidth: artShape.art && artShape.art.marks ? (widget.theme.highContrast === true ? 2.5 : 2) : -1
                        strokeColor: artShape.outline
                        fillColor: "transparent"
                        capStyle: ShapePath.RoundCap
                        joinStyle: ShapePath.RoundJoin
                        PathSvg { path: artShape.art && artShape.art.marks ? artShape.art.marks : "M 0 0" }
                    }
                    ShapePath {
                        strokeWidth: artShape.glazed ? 2 : -1
                        strokeColor: {
                            const light = widget.theme.isDark ? widget.theme.ink : widget.theme.paper;
                            return Qt.rgba(light.r, light.g, light.b, sceneGlyph.gloss * 0.8);
                        }
                        fillColor: "transparent"
                        capStyle: ShapePath.RoundCap
                        joinStyle: ShapePath.RoundJoin
                        PathSvg { path: artShape.glazed ? artShape.art.highlight : "M 0 0" }
                    }
                }
            }
        }
        ColumnLayout {
            Layout.row: readingRow.columns === 3 ? 0 : 1
            Layout.column: readingRow.columns === 3 ? 1 : 0
            Layout.columnSpan: readingRow.columns === 2 ? 2 : 1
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
                id: temperatureReadout
                objectName: "weatherTemperature"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: widget.reading ? WeatherLogic.temperatureText(widget.reading.temperature, widget.unit) : "—"
                textFormat: Text.PlainText
                // Never replace the actual observation with an ellipsis.
                wrapMode: Text.WrapAnywhere
                font.features: ({"tnum": 1})
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.variableAxes: widget.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: Math.round((widget.compact ? 30 : 36)
                    * (widget.theme.typeScale.section ?? Design.typeScale.section) / Design.typeScale.section)
                Accessible.role: Accessible.StaticText
                // One sentence: "서울, 맑음, 3도, 체감 영하 1도".
                Accessible.name: WeatherLogic.observationSummary(widget.placeName, widget.reading, widget.unit, widget.staleReading)
            }
        }
        TouchButton {
            id: refreshButton
            objectName: "weatherRefresh"
            theme: widget.theme
            Layout.row: readingRow.columns === 1 ? 2 : 0
            Layout.column: readingRow.columns - 1
            Layout.alignment: Qt.AlignTrailing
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
        columns: width >= Math.max(260, 14 * (widget.theme.typeScale.caption + 1) + columnSpacing) ? 2 : 1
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
                Layout.minimumWidth: 0
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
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
    GridLayout {
        id: actionRow
        objectName: "weatherActionRow"
        Layout.fillWidth: true
        Layout.minimumWidth: 0
        columnSpacing: 8
        rowSpacing: 6
        readonly property real requiredWidth: Math.ceil(attributionMetrics.advanceWidth) + columnSpacing
            + configureButton.implicitWidth + (retryButton.visible ? retryButton.implicitWidth + columnSpacing : 0)
        columns: width >= requiredWidth ? (retryButton.visible ? 3 : 2) : 1
        TextMetrics { id: attributionMetrics; text: attribution.text; font: attribution.font }
        Text {
            id: attribution
            objectName: "weatherAttribution"
            Layout.row: 0
            Layout.column: 0
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            text: widget.reading ? "Open-Meteo" : ""
            wrapMode: Text.WrapAnywhere
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption
        }
        TouchButton {
            id: retryButton
            objectName: "weatherRetry"
            theme: widget.theme
            Layout.row: actionRow.columns === 1 ? 1 : 0
            Layout.column: actionRow.columns === 1 ? 0 : 1
            Layout.fillWidth: actionRow.columns === 1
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
            id: configureButton
            objectName: "weatherConfigure"
            theme: widget.theme
            Layout.row: actionRow.columns === 1 ? (retryButton.visible ? 2 : 1) : 0
            Layout.column: actionRow.columns - 1
            Layout.fillWidth: actionRow.columns === 1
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
