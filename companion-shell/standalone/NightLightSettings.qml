// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import ".." as Shell
import "NightLightLogic.js" as Logic

// 야간 모드: on/off, warmth with a live swatch, and when it should turn on.
// Controls show the requested values (editingOptions); NightLightState
// applies the saved ones through the compositor's helper.
ColumnLayout {
    id: settings
    required property var theme
    property var nightLight: null
    signal openWeatherSettings()
    readonly property var options: theme.editingOptions || ({})
    readonly property var current: Logic.settingsFrom(options)
    readonly property bool supported: !!nightLight && nightLight.supported === true
    readonly property bool failed: !!nightLight && nightLight.phase === "failed"
    readonly property string helperMessage: !nightLight ? "이 세션에서는 야간 모드를 쓸 수 없습니다."
        : nightLight.detailText || ""
    // Today's sun times at the weather location, for the schedule caption.
    readonly property var sun: {
        if (!current.location) return null;
        const today = new Date();
        today.setHours(12, 0, 0, 0);
        return Logic.sunTimes(today.getTime(), current.location.latitude, current.location.longitude);
    }
    spacing: 16

    function set(key, value) {
        if (typeof theme.setOption === "function") theme.setOption(key, value);
    }
    function clockOf(ms) { return Logic.clockOf(ms); }

    component Caption: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: settings.theme.secondary
        font.family: settings.theme.fontFamily
        font.pixelSize: settings.theme.typeScale.caption + 1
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

    // Missing helper or a helper that gave up: say which, offer one retry.
    Shell.Group {
        objectName: "nightLightNotice"
        theme: settings.theme
        visible: !settings.supported || settings.failed
        ColumnLayout {
            Layout.fillWidth: true
            Layout.margins: 16
            spacing: 10
            Text {
                objectName: "nightLightNoticeText"
                Layout.fillWidth: true
                text: settings.helperMessage
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: settings.theme.ink
                font.family: settings.theme.fontFamily
                font.pixelSize: settings.theme.typeScale.body
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
            Shell.TouchButton {
                objectName: "nightLightRetry"
                theme: settings.theme
                visible: !!settings.nightLight && !settings.nightLight.hidden
                enabled: !!settings.nightLight && settings.nightLight.choice && settings.nightLight.choice.pending !== true
                symbol: "restart"
                text: settings.failed ? "다시 시도" : "다시 확인"
                label: settings.failed ? "야간 모드 도우미 다시 시도" : "야간 모드 도우미 설치 여부 다시 확인"
                onClicked: settings.nightLight.retry()
            }
        }
    }

    Shell.Group {
        theme: settings.theme
        Shell.ListRow {
            objectName: "nightLightEnabledToggle"
            theme: settings.theme
            text: "야간 모드 사용"
            note: settings.nightLight && settings.supported ? settings.nightLight.statusText : "화면의 푸른빛을 줄여 따뜻하게 보여 줍니다"
            toggle: true
            current: settings.current.enabled
            divider: false
            onClicked: settings.theme.toggleOption("nightLightEnabled")
        }
    }

    Heading { text: "따뜻함" }
    RowLayout {
        Layout.fillWidth: true
        spacing: 12
        // A swatch of the white point, not a filter over the page: the page
        // itself is what the helper will tint.
        Rectangle {
            objectName: "nightLightSwatch"
            Layout.preferredWidth: 48
            Layout.preferredHeight: 48
            radius: 24
            color: Logic.kelvinColor(settings.current.temperature)
            border.width: 1
            border.color: settings.theme.stroke
            Accessible.ignored: true
        }
        Caption {
            objectName: "nightLightWarmthLabel"
            Layout.alignment: Qt.AlignVCenter
            text: settings.current.temperature + "K · " + Logic.warmthLabel(settings.current.temperature)
            color: settings.theme.ink
            Accessible.role: Accessible.StaticText
            Accessible.name: "색 온도 " + text
        }
    }
    Shell.Group {
        theme: settings.theme
        Shell.AdjustRow {
            theme: settings.theme
            title: "색 온도"
            keyName: "nightLightTemperature"
            value: settings.current.temperature
            minimum: Logic.minimumTemperature
            maximum: Logic.maximumTemperature
            increment: 100
            unit: "K"
            divider: false
            onSettled: amount => settings.set("nightLightTemperature", Math.round(amount))
        }
    }
    Caption { text: "낮을수록 더 따뜻한(노란) 빛입니다. 6500K는 원래 색입니다." }

    Heading { text: "일정" }
    Shell.Segmented {
        objectName: "nightLightScheduleChooser"
        Layout.fillWidth: true
        theme: settings.theme
        label: "야간 모드 일정"
        options: [["off", "일정 없음"], ["custom", "직접 시간 지정"], ["sun", "해질녘~해뜰녘"]]
        current: settings.current.schedule
        onChosen: value => settings.set("nightLightSchedule", value)
    }
    Shell.Group {
        objectName: "nightLightCustomTimes"
        theme: settings.theme
        visible: settings.current.schedule === "custom"
        Shell.AdjustRow {
            theme: settings.theme
            title: "켜는 시간"
            keyName: "nightLightStart"
            value: settings.current.startMinute
            minimum: 0
            maximum: 1439
            increment: 1
            formatValue: amount => Logic.clockLabel(Math.round(amount))
            onSettled: amount => settings.set("nightLightStartMinute", Math.round(amount))
        }
        Shell.AdjustRow {
            theme: settings.theme
            title: "끄는 시간"
            keyName: "nightLightEnd"
            value: settings.current.endMinute
            minimum: 0
            maximum: 1439
            increment: 1
            divider: false
            formatValue: amount => Logic.clockLabel(Math.round(amount))
            onSettled: amount => settings.set("nightLightEndMinute", Math.round(amount))
        }
    }
    ColumnLayout {
        id: preciseTimes
        objectName: "nightLightPreciseTimes"
        Layout.fillWidth: true
        visible: settings.current.schedule === "custom"
        spacing: 8
        readonly property bool editing: startText.text.trim() !== "" || endText.text.trim() !== ""
        readonly property var patch: Logic.scheduleTimePatch(startText.text, endText.text, settings.current)
        function clearDraft() { startText.clear(); endText.clear(); }
        onVisibleChanged: if (!visible && startText && endText) clearDraft()
        Caption { text: "시각 직접 입력 · 비운 칸은 그대로 유지합니다." }
        GridLayout {
            Layout.fillWidth: true
            columns: width >= 360 && settings.theme.typeScale.control <= 18 ? 2 : 1
            columnSpacing: 8
            rowSpacing: 8
            Shell.ToolField {
                id: startText
                objectName: "nightLightStartText"
                theme: settings.theme
                Layout.minimumWidth: 48
                label: "켜는 시간 직접 입력"
                placeholderText: "켜기 · " + Logic.clockLabel(settings.current.startMinute)
                maximumLength: 8
                inputMethodHints: Qt.ImhPreferNumbers
                Accessible.description: "24시간제, 예: 22:07"
            }
            Shell.ToolField {
                id: endText
                objectName: "nightLightEndText"
                theme: settings.theme
                Layout.minimumWidth: 48
                label: "끄는 시간 직접 입력"
                placeholderText: "끄기 · " + Logic.clockLabel(settings.current.endMinute)
                maximumLength: 8
                inputMethodHints: Qt.ImhPreferNumbers
                Accessible.description: "24시간제, 예: 06:43"
            }
        }
        Caption {
            objectName: "nightLightTimeInputError"
            visible: preciseTimes.editing && !preciseTimes.patch && !startText.inputMethodComposing && !endText.inputMethodComposing
            text: "00:00~23:59 사이의 시각을 입력하세요."
            color: settings.theme.berry
            Accessible.role: Accessible.AlertMessage
        }
        Shell.TouchButton {
            objectName: "nightLightApplyTimes"
            theme: settings.theme
            Layout.fillWidth: true
            text: "입력한 시각 적용"
            enabled: !!preciseTimes.patch && !startText.inputMethodComposing && !endText.inputMethodComposing
                && typeof settings.theme.setOptions === "function"
            onClicked: {
                if (!enabled || !preciseTimes.visible) return;
                if (settings.theme.setOptions(preciseTimes.patch)) preciseTimes.clearDraft();
            }
        }
    }
    Caption {
        objectName: "nightLightScheduleSummary"
        text: {
            const s = settings.current;
            if (s.schedule === "off") return "켜 두는 동안 계속 적용됩니다.";
            if (s.schedule === "custom") {
                if (s.startMinute === s.endMinute) return "켜는 시간과 끄는 시간이 같아 적용되지 않습니다.";
                return Logic.clockLabel(s.startMinute) + "부터 " + (s.endMinute < s.startMinute ? "다음 날 " : "")
                    + Logic.clockLabel(s.endMinute) + "까지 적용됩니다.";
            }
            if (!s.location) return "해질녘 일정에는 날씨 설정의 지역이 필요합니다. 위치는 이 기기 안에서만 계산에 쓰입니다.";
            const sun = settings.sun;
            if (!sun) return s.location.name + " 기준";
            if (sun.polar === "day") return s.location.name + " 기준 · 오늘은 해가 지지 않습니다.";
            if (sun.polar === "night") return s.location.name + " 기준 · 오늘은 해가 뜨지 않아 종일 적용됩니다.";
            return s.location.name + " 기준 · 오늘 해질녘 " + settings.clockOf(sun.sunset) + ", 해뜰녘 " + settings.clockOf(sun.sunrise);
        }
        color: settings.current.schedule === "sun" && !settings.current.location ? settings.theme.berry : settings.theme.secondary
    }
    Shell.TouchButton {
        objectName: "nightLightChooseLocation"
        theme: settings.theme
        visible: settings.current.schedule === "sun" && !settings.current.location
        symbol: "weather"
        text: "날씨 지역 고르기"
        onClicked: settings.openWeatherSettings()
    }
    Caption {
        objectName: "nightLightRampNote"
        text: settings.nightLight && settings.nightLight.backend
            ? (settings.nightLight.liveAdjust
               ? "일정이 시작하고 끝날 때 약 " + Math.round(settings.nightLight.rampMinutes) + "분에 걸쳐 천천히 바뀝니다. "
               : "이 도우미는 값을 바꿀 때 다시 시작하므로 일정 경계에서 한 번에 바뀝니다. ")
              + settings.nightLight.backend + "으로 적용합니다."
            : ""
        visible: text !== ""
    }
}
