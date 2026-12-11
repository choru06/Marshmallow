import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowCard {
    id: panel
    required property var host
    required property string family
    required property string sample
    required property int previewSize
    required property string label
    property bool previewEnabled: true
    property bool stylesReady: false
    property bool stylesDirty: true
    property var styles: []
    property string selectedStyle: ""
    property string styleFamily: ""
    signal choose()
    property bool choosing: false
    property var coverage: ({available:false})
    function clearCoverage() { if (coverage.available) coverage = ({available:false}) }
    onSampleChanged: clearCoverage()
    onSelectedStyleChanged: clearCoverage()
    implicitHeight: content.implicitHeight + 24

    function refreshStyles() {
        if (!stylesReady || !host || !previewEnabled || !stylesDirty) return
        styles = family ? host.fontStyles(family) : []
        if (styleFamily !== family || !styles.includes(selectedStyle)) {
            selectedStyle = styles.find(s => /^(regular|normal|book|roman)$/i.test(s)) || styles[0] || ""
        }
        styleFamily = family
        stylesDirty = false
    }
    function invalidateStyles() {
        clearCoverage()
        stylesDirty = true
        refreshStyles()
    }
    onFamilyChanged: invalidateStyles()
    onPreviewEnabledChanged: refreshStyles()
    Component.onCompleted: { stylesReady = true; refreshStyles() }
    Connections {
        target: panel.host
        function onFontsChanged() {
            panel.invalidateStyles()
        }
    }
    ColumnLayout {
        id: content
        anchors.fill: parent
        anchors.margins: 12
        spacing: 6
        MallowButton {
            theme: panel.theme
            Layout.fillWidth: true
            objectName: "fontChoose" + panel.label
            text: panel.label + (panel.choosing ? qsTr(" · 선택 중") : qsTr(" · 글꼴 선택"))
            primary: panel.choosing
            Accessible.name: text
            onClicked: panel.choose()
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            heading: true
            text: panel.family || qsTr("글꼴을 선택하세요")
            wrapMode: Text.WrapAnywhere
        }
        ComboBox {
            Layout.fillWidth: true
            Layout.minimumHeight: panel.theme.target
            enabled: panel.styles.length > 0
            model: panel.styles
            currentIndex: panel.styles.indexOf(panel.selectedStyle)
            objectName: "fontStyle" + panel.label
            Accessible.name: panel.label + qsTr(" 스타일")
            onActivated: index => panel.selectedStyle = panel.styles[index]
        }
        Rectangle {
            color: panel.theme.view
            radius: panel.theme.radius
            Layout.fillWidth: true
            Layout.preferredHeight: 184
            clip: true
            ScrollView {
                id: viewport
                anchors.fill: parent
                anchors.margins: 8
                contentWidth: availableWidth
                contentHeight: specimen.implicitHeight
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                Text {
                    id: specimen
                    objectName: panel.label === "A" ? "fontSpecimenA" : "fontSpecimenB"
                    width: viewport.availableWidth
                    // Keep the reusable control and its style selection,
                    // but do not reshape text for an undisplayed specimen.
                    text: panel.previewEnabled && panel.family ? panel.sample : ""
                    textFormat: Text.PlainText
                    font.family: panel.previewEnabled ? panel.family : ""
                    font.styleName: panel.previewEnabled ? panel.selectedStyle : ""
                    font.pixelSize: panel.previewEnabled ? panel.previewSize : 12
                    color: panel.theme.ink
                    wrapMode: Text.WrapAnywhere
                    Accessible.name: panel.label + qsTr(" 미리보기")
                }
            }
        }
        MallowButton {
            theme: panel.theme
            Layout.fillWidth: true
            objectName: "fontCoverageCheck" + panel.label
            text: qsTr("견본 글리프 확인")
            enabled: !!panel.family && !!panel.selectedStyle
            onClicked: panel.coverage = panel.host.fontCoverage(panel.family, panel.selectedStyle, panel.sample)
        }
        MallowLabel {
            theme: panel.theme
            Layout.fillWidth: true
            textFormat: Text.PlainText
            objectName: "fontCoverage" + panel.label
            text: panel.coverage.available ? qsTr("실제 선택된 글꼴: %1 · 고유 문자 %2개 중 미지원 %3개").arg(panel.coverage.resolved).arg(panel.coverage.total).arg(panel.coverage.missing) + (panel.coverage.missing ? " · " + panel.coverage.examples : "") : qsTr("일부 문자는 시스템 대체 글꼴로 표시될 수 있습니다.")
        }
    }
}
