// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ThemeCatalog.js" as Catalog

// Lazy semantic color check: no extra material Canvas, screen pixels or writes.
ColumnLayout {
    id: audit
    required property var theme
    required property var values
    property bool staged: false
    property bool specimensOpen: false
    property string backdropSample: "opaque"
    readonly property var specimenModes: theme.darkPalettes ? ["light","dark"] : ["light"]
    readonly property var results: {
        const rows = [];
        const day = theme.lightPalettes[values.flavour] || theme.lightPalettes.Strawberry;
        rows.push({id:"light",name:"밝은 화면",report:Catalog.contrastReport(Catalog.resolvePalette(day,values,false),values)});
        if (theme.darkPalettes) {
            const night = theme.darkPalettes[values.flavour] || theme.darkPalettes.Strawberry;
            rows.push({id:"dark",name:"어두운 화면",report:Catalog.contrastReport(Catalog.resolvePalette(night,values,true),values)});
        }
        return rows;
    }
    function ratioText(value) {
        return Number.isFinite(value) && value >= 1 && value <= 21
            ? (Math.floor(value*10)/10).toFixed(1) + ":1" : "—";
    }
    spacing: 8
    Text {
        Layout.fillWidth: true
        text: (audit.staged ? "조합판의 값" : "현재 선택값") + " · 목표 " + (audit.values.highContrast ? "7:1" : "4.5:1")
        textFormat: Text.PlainText
        font.family: audit.theme.fontFamily
        font.pixelSize: audit.theme.typeScale.control
        color: audit.theme.ink
        wrapMode: Text.Wrap
    }
    TouchButton {
        objectName: "themeCompareSpecimens"
        theme: audit.theme
        Layout.fillWidth: true
        text: audit.specimensOpen ? "화면 비교 닫기" : "실제 재질 견본 비교"
        Accessible.checkable: true
        Accessible.checked: audit.specimensOpen
        onClicked: audit.specimensOpen = !audit.specimensOpen
    }
    Loader {
        objectName: "themeCompareSpecimensLoader"
        Layout.fillWidth: true
        active: audit.specimensOpen && audit.visible
        visible: active
        sourceComponent: ColumnLayout {
            spacing: 8
            Segmented {
                objectName: "themeCompareBackdrop"
                theme: audit.theme
                Layout.fillWidth: true
                label: "견본의 배경"
                options: [["opaque","불투명"],["black","검정"],["white","흰색"]]
                current: audit.backdropSample
                onChosen: value => audit.backdropSample = value
            }
            Text {
                Layout.fillWidth: true
                text: audit.values.reduceTransparency ? "투명도 감소 적용 중 · 표면은 불투명합니다."
                    : audit.backdropSample === "opaque" ? "블러를 사용할 수 없을 때의 불투명 표면입니다."
                    : "패널과 독의 투명도를 단색 배경 위에 합성합니다. 실제 블러나 배경 화면을 재현하지 않습니다."
                textFormat: Text.PlainText
                font.family: audit.theme.fontFamily
                font.pixelSize: audit.theme.typeScale.caption + 1
                color: audit.theme.secondary
                wrapMode: Text.Wrap
            }
            GridLayout {
                Layout.fillWidth: true
                columns: width >= 520 ? 2 : 1
                columnSpacing: 8
                rowSpacing: 8
                Repeater {
                    model: audit.specimenModes
                    ColumnLayout {
                        id: specimenFamily
                        required property string modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 1
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            text: specimenFamily.modelData === "dark" ? "어두운 화면" : "밝은 화면"
                            textFormat: Text.PlainText
                            font.family: audit.theme.fontFamily
                            font.pixelSize: audit.theme.typeScale.control
                            color: audit.theme.ink
                            Accessible.role: Accessible.Heading
                        }
                        ThemePreview {
                            objectName: "themeCompareSpecimen_" + specimenFamily.modelData
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: 172
                            theme: audit.theme
                            values: Object.assign({}, Catalog.previewContext(audit.values),
                                {appearanceMode: specimenFamily.modelData})
                            backdropSample: audit.backdropSample
                        }
                    }
                }
            }
        }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: width >= 520 ? 2 : 1
        columnSpacing: 8
        rowSpacing: 8
        Repeater {
            model: audit.results
            Rectangle {
                id: family
                required property var modelData
                objectName: "themeReadability_" + modelData.id
                readonly property var report: modelData.report
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: familyBody.implicitHeight + 20
                radius: Math.max(4,Math.min(16,audit.theme.radius))
                color: audit.theme.card
                border.width: 1
                border.color: audit.theme.stroke
                ColumnLayout {
                    id: familyBody
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 6
                    Text {
                        Layout.fillWidth: true
                        text: family.modelData.name
                        textFormat: Text.PlainText
                        font.family: audit.theme.fontFamily
                        font.weight: Font.Bold
                        font.variableAxes: audit.theme.fontAxes(Font.Bold)
                        font.pixelSize: audit.theme.typeScale.control
                        color: audit.theme.ink
                        Accessible.role: Accessible.Heading
                    }
                    Text {
                        Layout.fillWidth: true
                        text: (family.report.pass ? "기준 충족" : "기준 미달") + " · 최소 " + audit.ratioText(family.report.minimum)
                        textFormat: Text.PlainText
                        font.family: audit.theme.fontFamily
                        font.pixelSize: audit.theme.typeScale.caption + 1
                        color: family.report.pass ? audit.theme.ink : audit.theme.berry
                        wrapMode: Text.Wrap
                    }
                    Repeater {
                        model: family.report.rows
                        Text {
                            required property var modelData
                            Layout.fillWidth: true
                            text: modelData.label + " · " + audit.ratioText(modelData.ratio)
                                + (modelData.ratio >= family.report.target ? "" : " · 미달")
                            textFormat: Text.PlainText
                            font.family: audit.theme.fontFamily
                            font.pixelSize: audit.theme.typeScale.caption + 1
                            color: audit.theme.ink
                            wrapMode: Text.Wrap
                        }
                    }
                }
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: audit.results.length < 2
        text: "어두운 색 파일을 읽지 못해 밝은 화면만 점검했습니다."
        textFormat: Text.PlainText
        font.family: audit.theme.fontFamily
        font.pixelSize: audit.theme.typeScale.caption + 1
        color: audit.theme.secondary
        wrapMode: Text.Wrap
    }
    Text {
        Layout.fillWidth: true
        text: "기본 재질색과 선택·눌림 상태, 반투명 표면의 검정/흰 배경을 계산합니다. 실제 질감, 그림자, 글자 픽셀의 대비는 별도 검증이 필요합니다."
        textFormat: Text.PlainText
        font.family: audit.theme.fontFamily
        font.pixelSize: audit.theme.typeScale.caption + 1
        color: audit.theme.secondary
        wrapMode: Text.Wrap
    }
}
