// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "CivilDate.js" as CivilDate
import "DdayText.js" as DdayText

TouchButton {
    id: widget
    required property date today
    signal configureRequested()

    readonly property var target: CivilDate.parseIso(theme.ddayDate)
    readonly property var days: CivilDate.difference(CivilDate.fromLocalDate(today), target)
    readonly property string dayLabel: days === null ? "" : days > 0 ? "D-" + days : days < 0 ? "D+" + (-days) : "D-Day"
    readonly property string title: theme.ddayTitle.trim() || "목표일"
    // Do not trade away digits to keep an arbitrarily fixed two-column card.
    readonly property bool stacked: dayLabel !== "" && availableWidth < Math.ceil(readoutMetrics.advanceWidth)
        + Math.max(80, theme.typeScale.control * 5) + 10
    TextMetrics { id: readoutMetrics; text: widget.dayLabel; font: readout.font }

    objectName: "widgetDdayConfigure"
    // The day itself borrows the selected tint; the readout keeps its berry ink.
    accent: days === 0
    implicitWidth: 48
    implicitHeight: Math.max(48, implicitContentHeight + topPadding + bottomPadding)
    baseHeight: 48
    plain: days === null
    readonly property string detailText: {
        const hint = DdayText.weekHint(days);
        return DdayText.fullDate(target) + (hint ? " · " + hint : "");
    }
    label: days === null ? "디데이 날짜 정하기" : DdayText.sentence(title, days) + ", " + DdayText.fullDate(target) + ", 디데이 설정"
    onClicked: configureRequested()

    contentItem: GridLayout {
        columns: widget.stacked ? 1 : 2
        columnSpacing: 10
        rowSpacing: 4
        transform: Translate { x: widget.background.contentOffsetX; y: widget.background.contentOffset }
        ColumnLayout {
            id: description
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            spacing: 2
            Text {
                objectName: "widgetDdayTitle"
                Accessible.ignored: true
                Layout.minimumWidth: 0
                Layout.fillWidth: true
                text: widget.days === null ? "날짜를 정해 보세요" : widget.title
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
                color: widget.theme.ink
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.control
            }
            Text {
                objectName: "widgetDdayDetail"
                Accessible.ignored: true
                Layout.minimumWidth: 0
                visible: widget.days !== null
                Layout.fillWidth: true
                text: widget.detailText
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
                color: widget.theme.secondary
                font.family: widget.theme.fontFamily
                font.pixelSize: widget.theme.typeScale.caption
                font.features: ({"tnum": 1})
            }
        }
        Text {
            id: readout
            objectName: "widgetDdayReadout"
            Accessible.ignored: true
            visible: text !== ""
            Layout.minimumWidth: 0
            Layout.fillWidth: widget.stacked
            Layout.preferredWidth: Math.min(widget.availableWidth, Math.ceil(readoutMetrics.advanceWidth) + 2)
            text: widget.dayLabel
            textFormat: Text.PlainText
            // At an extreme width wrap rather than hide a significant digit.
            wrapMode: Text.WrapAnywhere
            horizontalAlignment: widget.stacked ? Text.AlignLeft : Text.AlignRight
            color: widget.theme.berry
            font.family: widget.theme.fontFamily
            font.pixelSize: widget.theme.typeScale.section
            font.weight: Font.Bold
            font.variableAxes: widget.theme.fontAxes(Font.Bold)
            font.features: ({"tnum": 1})
        }
    }
}
