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
    readonly property string scene: reading ? WeatherLogic.sceneForCode(reading.code) : "cloudy"
    readonly property bool configured: !!weather && weather.enabled && weather.locationValid
    signal configureRequested()
    spacing: compact ? 8 : 12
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
            text: widget.scene === "clear" ? widget.reading && !widget.reading.isDay ? "☾" : "☀"
                : widget.scene === "rain" ? "☂" : widget.scene === "snow" ? "❄"
                : widget.scene === "storm" ? "ϟ" : widget.scene === "fog" ? "≋" : "☁"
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
                Layout.fillWidth: true
                text: widget.weather && widget.weather.locationName ? widget.weather.locationName : "날씨"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: widget.theme.secondary
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption + 1
            }
            Text {
                objectName: "weatherTemperature"
                Layout.fillWidth: true
                text: widget.reading ? WeatherLogic.temperatureText(widget.reading.temperature, widget.unit) : "—"
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.variableAxes: widget.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: widget.compact ? 30 : 36
                Accessible.name: widget.reading ? "기온 " + text : "날씨 정보 없음"
            }
        }
        TouchButton {
            objectName: "weatherRefresh"
            theme: widget.theme
            Layout.preferredWidth: 48
            baseHeight: 48
            plain: true
            symbol: "restart"
            label: "날씨 새로 고침"
            enabled: !!widget.weather && widget.weather.enabled && widget.weather.locationValid && !widget.weather.loading
            onClicked: widget.weather.refresh()
        }
    }
    Text {
        Layout.fillWidth: true
        objectName: "weatherCondition"
        text: widget.reading ? WeatherLogic.conditionLabel(widget.reading.code)
            : widget.weather && widget.weather.loading ? "날씨를 받는 중…"
            : widget.configured ? "아직 날씨를 받지 못했습니다." : "지역을 고르면 날씨가 나옵니다."
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: widget.theme.ink
        font.family: widget.theme.fontFamily
        font.pixelSize: widget.theme.typeScale.control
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
        text: widget.weather && widget.weather.loading && widget.reading ? "날씨를 새로 받는 중…"
            : widget.weather && widget.weather.error ? (widget.reading ? "이전 날씨 · " : "") + widget.weather.error
            : widget.weather && widget.weather.stale ? "이전 날씨입니다. 새로 고쳐 주세요."
            // Device time with its zone: a city elsewhere must not read as local time there.
            : widget.reading ? "예보 기준 " + Qt.formatDateTime(new Date(widget.reading.updatedAt), "M/d HH:mm t") + " (이 기기 시각)" : ""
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
            text: widget.reading ? "Open-Meteo" : ""
            color: widget.theme.secondary
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.caption
        }
        TouchButton {
            objectName: "weatherConfigure"
            theme: widget.theme
            baseHeight: 48
            text: widget.configured ? "지역" : "지역 고르기"
            label: "날씨 지역 설정"
            // The one thing to do when no location is set.
            plain: widget.configured
            strong: !widget.configured
            onClicked: widget.configureRequested()
        }
    }
}
