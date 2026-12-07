import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Marshmallow.Kit 1.0

MallowWindow {
    id: root
    title: qsTr("마시멜로 글꼴")
    width: 1060
    height: 760
    minimumHeight: 520
    readonly property bool wide: width >= 820
    property string familyA: ""
    property string familyB: ""
    property string target: "A"
    property bool compare: false
    property bool onlyFavorites: false
    property var rows: []
    property int previewSize: 36
    readonly property string defaultSample: qsTr("다람쥐 헌 쳇바퀴에 타고파\nThe quick brown fox jumps over the lazy dog.\n0123456789")
    property string sample: defaultSample
    function refresh() {
        delay.stop()
        rows = host.filterFonts(search.text, onlyFavorites)
    }
    function reconcile() {
        const names = host.fontFamilies
        if (!names.includes(familyA)) familyA = names.length ? names[0] : ""
        if (!names.includes(familyB)) familyB = names.length > 1 ? names[1] : familyA
        refresh()
    }
    function selectFamily(name) {
        if (target === "B" && compare) familyB = name
        else familyA = name
    }
    Component.onCompleted: reconcile()
    onActiveChanged: if (active) host.refreshFontFavorites()
    Connections {
        target: root.host
        function onFontsChanged() { root.reconcile() }
        function onFavoritesChanged() { root.refresh() }
    }
    Timer {
        id: delay
        interval: 120
        onTriggered: root.refresh()
    }
    Shortcut {
        sequence: StandardKey.Find
        onActivated: search.forceActiveFocus()
    }
    Shortcut {
        sequence: "F5"
        onActivated: root.host.refreshFonts()
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6
        RowLayout {
            Layout.fillWidth: true
            MallowLabel {
                theme: root.theme
                heading: true
                Layout.fillWidth: true
                text: qsTr("글꼴 보관함")
                Layout.minimumWidth: 0
                elide: Text.ElideRight
                wrapMode: Text.NoWrap
            }
            MallowButton {
                theme: root.theme
                objectName: "fontCompare"
                primary: root.compare
                text: qsTr("비교")
                onClicked: {
                    root.compare = !root.compare
                    if (!root.compare) root.target = "A"
                }
            }
            MallowButton {
                theme: root.theme
                text: "↻"
                Accessible.name: qsTr("설치 글꼴 다시 조회")
                onClicked: root.host.refreshFonts()
            }
        }
        MallowTextArea {
            id: sampleField
            theme: root.theme
            objectName: "fontSample"
            Layout.fillWidth: true
            Layout.preferredHeight: 82
            text: root.defaultSample
            Accessible.name: qsTr("사용자 지정 미리보기 문구 · 최대 512자")
            function commitSample() {
                if (inputMethodComposing) return
                if (length > 512) {
                    const last = text.charCodeAt(511)
                    const boundary = last >= 0xd800 && last <= 0xdbff ? 511 : 512
                    remove(boundary, length)
                }
                root.sample = text
            }
            onTextChanged: commitSample()
            onInputMethodComposingChanged: commitSample()
        }
        RowLayout {
            Layout.fillWidth: true
            MallowLabel { theme: root.theme; text: qsTr("크기 %1px").arg(root.previewSize) }
            Slider {
                objectName: "fontSize"
                Layout.fillWidth: true
                Layout.minimumHeight: root.theme.target
                from: 12
                to: 96
                stepSize: 1
                value: root.previewSize
                onMoved: root.previewSize = Math.round(value)
                Accessible.name: qsTr("미리보기 크기")
            }
            MallowButton {
                theme: root.theme
                text: qsTr("기본")
                enabled: !sampleField.inputMethodComposing
                onClicked: {
                    root.previewSize = 36
                    sampleField.text = root.defaultSample
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            columns: root.wide ? 2 : 1
            columnSpacing: 8
            rowSpacing: 6
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 320 : -1
                Layout.preferredHeight: root.wide ? -1 : 160
                Layout.minimumHeight: 132
                RowLayout {
                    Layout.fillWidth: true
                    MallowField {
                        id: search
                        theme: root.theme
                        objectName: "fontSearch"
                        Layout.fillWidth: true
                        maximumLength: 120
                        placeholderText: qsTr("패밀리 검색")
                        Accessible.name: placeholderText
                        onTextChanged: if (!inputMethodComposing) delay.restart()
                        onInputMethodComposingChanged: if (!inputMethodComposing) delay.restart()
                    }
                    MallowButton {
                        theme: root.theme
                        objectName: "fontFavoritesFilter"
                        primary: root.onlyFavorites
                        text: root.onlyFavorites ? qsTr("즐겨찾기") : qsTr("전체")
                        Accessible.name: qsTr("즐겨찾기만 표시 전환")
                        onClicked: { root.onlyFavorites = !root.onlyFavorites; root.refresh() }
                    }
                }
                MallowLabel {
                    theme: root.theme
                    Layout.fillWidth: true
                    text: root.host.fontStatus || qsTr("%1 / %2 패밀리").arg(root.rows.length).arg(root.host.fontFamilies.length)
                        + (root.host.fontsLimited ? qsTr(" · 일부만 표시") : "")
                }
                ListView {
                    id: list
                    objectName: "fontFamilyList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 4
                    model: root.rows
                    reuseItems: true
                    ScrollBar.vertical: ScrollBar {}
                    delegate: RowLayout {
                        id: row
                        required property var modelData
                        required property int index
                        width: list.width
                        height: implicitHeight
                        spacing: 4
                        MallowButton {
                            theme: root.theme
                            objectName: "fontFamily" + row.index
                            Layout.fillWidth: true
                            text: row.modelData.family
                            Accessible.name: qsTr("선택: %1").arg(text)
                            primary: row.modelData.family === (root.target === "B" && root.compare ? root.familyB : root.familyA)
                            onClicked: root.selectFamily(row.modelData.family)
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "fontFavorite" + row.index
                            text: row.modelData.favorite ? "★" : "☆"
                            enabled: root.host.favoritesAvailable
                            Accessible.name: (row.modelData.favorite ? qsTr("즐겨찾기 제거: %1") : qsTr("즐겨찾기 추가: %1")).arg(row.modelData.family)
                            onClicked: root.host.setFontFavorite(row.modelData.family, !row.modelData.favorite)
                        }
                    }
                }
            }
            ScrollView {
                id: previewScroll
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.preferredWidth: root.wide ? 650 : -1
                Layout.minimumHeight: 112
                contentWidth: availableWidth
                contentHeight: previews.implicitHeight
                clip: true
                GridLayout {
                    id: previews
                    width: previewScroll.availableWidth
                    columns: width >= 600 && root.compare ? 2 : 1
                    columnSpacing: 8
                    rowSpacing: 6
                    FontPreview {
                        theme: root.theme
                        host: root.host
                        family: root.familyA
                        label: "A"
                        sample: root.sample
                        previewSize: root.previewSize
                        choosing: root.target === "A"
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        onChoose: root.target = "A"
                    }
                    FontPreview {
                        theme: root.theme
                        host: root.host
                        family: root.familyB
                        label: "B"
                        sample: root.sample
                        previewSize: root.previewSize
                        choosing: root.target === "B"
                        visible: root.compare
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        onChoose: root.target = "B"
                    }
                }
            }
        }
    }
}
