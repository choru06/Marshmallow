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
    property string script: "all"
    property bool pairing: false
    property var rows: []
    readonly property bool filtersActive: search.text.trim().length > 0 || onlyFavorites || script !== "all"
    property int previewSize: 36
    readonly property string defaultSample: qsTr("다람쥐 헌 쳇바퀴에 타고파\nThe quick brown fox jumps over the lazy dog.\n0123456789")
    property string sample: defaultSample
    readonly property int pairingBreak: pairing ? sample.indexOf("\n") : -1
    function refresh() {
        delay.stop()
        rows = host.filterFontsByScript(search.text, onlyFavorites, script)
    }
    function selectFirstResult() {
        if (search.inputMethodComposing || !search.text.trim()) return
        // Return commits the current query, never the previous debounce result.
        if (delay.running) refresh()
        if (rows.length) {
            selectFamily(rows[0].family)
            list.positionViewAtBeginning()
        }
    }
    function stepResult(direction) {
        if (search.inputMethodComposing || (direction !== -1 && direction !== 1)) return false
        if (delay.running) refresh()
        if (!rows.length) return false
        const selected = target === "B" && compare ? familyB : familyA
        const index = rows.findIndex(row => row.family === selected)
        const next = index < 0 ? (direction > 0 ? 0 : rows.length - 1)
            : Math.max(0, Math.min(rows.length - 1, index + direction))
        selectFamily(rows[next].family)
        list.positionViewAtIndex(next, ListView.Contain)
        return true
    }
    function clearFilters() {
        if (search.inputMethodComposing) return
        search.clear()
        onlyFavorites = false
        script = "all"
        scriptFilter.currentIndex = 0
        refresh()
        search.forceActiveFocus()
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
        sequences: [StandardKey.Find]
        onActivated: search.forceActiveFocus()
    }
    Shortcut {
        sequence: "F5"
        onActivated: root.host.refreshFonts()
    }
    Flickable {
        id: page
        anchors.fill: parent
        anchors.margins: 10
        clip: true
        contentWidth: width
        contentHeight: pageLayout.height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}

        ColumnLayout {
            id: pageLayout
            width: page.width
            height: Math.max(page.height, Layout.minimumHeight)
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
                        if (!root.compare) { root.target = "A"; root.pairing = false }
                    }
                }
                MallowButton {
                    theme: root.theme
                    text: "↻"
                    Accessible.name: qsTr("설치 글꼴 다시 조회")
                    onClicked: root.host.refreshFonts()
                }
            }
            ScrollView {
                Layout.fillWidth: true
                Layout.minimumHeight: 82
                Layout.preferredHeight: 82
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                clip: true
                MallowTextArea {
                    id: sampleField
                    theme: root.theme
                    objectName: "fontSample"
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
            RowLayout {
                Layout.fillWidth: true
                ComboBox {
                    id: samplePreset
                    objectName: "fontPreset"
                    Layout.fillWidth: true
                    Layout.minimumHeight: root.theme.target
                    enabled: !sampleField.inputMethodComposing
                    textRole: "label"
                    model: [
                        {label:qsTr("견본 선택"), value:""},
                        {label:qsTr("한글"), value:"가나다라마바사 아자차카타파하\n다람쥐 헌 쳇바퀴에 타고파"},
                        {label:qsTr("영문"), value:"ABCDEFGHIJKLMNOPQRSTUVWXYZ\nabcdefghijklmnopqrstuvwxyz\nThe quick brown fox jumps over the lazy dog."},
                        {label:qsTr("숫자·기호"), value:"0123456789\n1,234,567.89 ₩ $ € ¥\n!? @ # % & * ( ) + − × ÷"},
                        {label:qsTr("제목·본문"), value:"마시멜로 디자인 스튜디오\n부드러운 형태와 선명한 정보. 작은 글자에서도 읽기 편한 글꼴을 비교합니다."}
                    ]
                    Accessible.name: qsTr("미리보기 견본")
                    onActivated: index => {
                        if (index > 0) sampleField.text = model[index].value
                        currentIndex = 0
                    }
                }
                MallowButton {
                    theme: root.theme
                    text: qsTr("조합")
                    objectName: "fontPair"
                    checkable: true
                    checked: root.pairing
                    onClicked: { root.pairing = checked; if (checked) root.compare = true }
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
                    Layout.preferredHeight: root.wide ? -1 : implicitHeight
                    RowLayout {
                        Layout.fillWidth: true
                        MallowField {
                            id: search
                            theme: root.theme
                            objectName: "fontSearch"
                            Layout.fillWidth: true
                            maximumLength: 120
                            placeholderText: qsTr("글꼴 이름·초성 검색")
                            Accessible.name: placeholderText
                            Accessible.description: qsTr("초성이나 여러 단어로 찾고 큰따옴표로 정확한 구절을 검색합니다. 위·아래 방향키로 결과를 선택하고 Enter로 첫 결과를 선택합니다.")
                            Keys.onUpPressed: event => { event.accepted = root.stepResult(-1) }
                            Keys.onDownPressed: event => { event.accepted = root.stepResult(1) }
                            onAccepted: root.selectFirstResult()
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
                    // Keep the destination beside the catalog, including in portrait.
                    RowLayout {
                        visible: root.compare
                        Layout.fillWidth: true
                        spacing: 4
                        MallowButton {
                            theme: root.theme
                            objectName: "fontTargetA"
                            Layout.fillWidth: true
                            text: qsTr("A에 적용")
                            primary: root.target === "A"
                            Accessible.description: primary ? qsTr("선택 중") : qsTr("비교 대상 A")
                            onClicked: root.target = "A"
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "fontTargetB"
                            Layout.fillWidth: true
                            text: qsTr("B에 적용")
                            primary: root.target === "B"
                            Accessible.description: primary ? qsTr("선택 중") : qsTr("비교 대상 B")
                            onClicked: root.target = "B"
                        }
                    }
                    ComboBox {
                        id: scriptFilter
                        objectName: "fontScript"
                        Layout.fillWidth: true
                        Layout.minimumHeight: root.theme.target
                        textRole: "label"
                        valueRole: "value"
                        model: [{label:qsTr("모든 문자 체계"), value:"all"}, {label:qsTr("한글"),value:"korean"},
                            {label:qsTr("라틴"),value:"latin"}, {label:qsTr("일본어"),value:"japanese"},
                            {label:qsTr("중국어 간체"),value:"simplified"}, {label:qsTr("중국어 번체"),value:"traditional"}]
                        Accessible.name: qsTr("문자 체계 필터")
                        onActivated: { root.script = currentValue; root.refresh() }
                    }
                    MallowLabel {
                        theme: root.theme
                        Layout.fillWidth: true
                        Layout.minimumHeight: implicitHeight
                        text: root.host.fontStatus || qsTr("글꼴 %1 / %2개").arg(root.rows.length).arg(root.host.fontFamilies.length)
                            + (root.host.fontsLimited ? qsTr(" · 일부만 표시") : "")
                            + (search.text.trim() && root.rows.length && !delay.running
                                ? qsTr(" · ↑↓ 결과 선택 · Enter 첫 결과") : "")
                    }
                    ColumnLayout {
                        id: emptyState
                        visible: root.rows.length === 0 && !delay.running
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 8
                        MallowLabel {
                            theme: root.theme
                            Layout.fillWidth: true
                            heading: true
                            text: root.filtersActive ? qsTr("일치하는 글꼴이 없습니다") : qsTr("표시할 글꼴이 없습니다")
                        }
                        MallowButton {
                            theme: root.theme
                            objectName: "fontClearFilters"
                            visible: root.filtersActive
                            enabled: !search.inputMethodComposing
                            Layout.fillWidth: true
                            text: qsTr("필터 초기화")
                            onClicked: root.clearFilters()
                        }
                        Item { Layout.fillHeight: true }
                    }
                    ListView {
                        id: list
                        visible: !emptyState.visible
                        objectName: "fontFamilyList"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: root.theme.target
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
                        columns: width >= 600 && root.compare && !root.pairing ? 2 : 1
                        columnSpacing: 8
                        rowSpacing: 6
                        FontPreview {
                            id: specimenA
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
                            id: specimenB
                            theme: root.theme
                            host: root.host
                            family: root.familyB
                            label: "B"
                            sample: root.sample
                            previewSize: root.previewSize
                            choosing: root.target === "B"
                            visible: root.compare
                            previewEnabled: root.compare
                            Layout.fillWidth: true
                            Layout.minimumWidth: 0
                            onChoose: root.target = "B"
                        }
                        MallowCard {
                            visible: root.pairing
                            theme: root.theme
                            Layout.fillWidth: true
                            Layout.columnSpan: previews.columns
                            implicitHeight: pairingContent.implicitHeight + 24
                            ColumnLayout {
                                id: pairingContent
                                anchors.fill: parent
                                anchors.margins: 12
                                spacing: 8
                                MallowLabel { theme: root.theme; heading: true; text: qsTr("제목 A · 본문 B 조합"); Layout.fillWidth: true }
                                Text {
                                    objectName: "fontPairTitle"
                                    Layout.fillWidth: true
                                    text: root.pairing ? (root.pairingBreak < 0 ? root.sample : root.sample.slice(0, root.pairingBreak)) : ""
                                    textFormat: Text.PlainText
                                    font.family: root.pairing ? root.familyA : ""
                                    font.styleName: root.pairing ? specimenA.selectedStyle : ""
                                    font.pixelSize: root.pairing ? root.previewSize : 12
                                    color: root.theme.ink
                                    wrapMode: Text.WrapAnywhere
                                }
                                Text {
                                    objectName: "fontPairBody"
                                    Layout.fillWidth: true
                                    text: root.pairing ? (root.pairingBreak >= 0 ? root.sample.slice(root.pairingBreak + 1) : qsTr("글꼴 조합을 실제 문장으로 비교합니다. 제목과 본문이 서로 잘 어울리는지 살펴보세요.")) : ""
                                    textFormat: Text.PlainText
                                    font.family: root.pairing ? root.familyB : ""
                                    font.styleName: root.pairing ? specimenB.selectedStyle : ""
                                    font.pixelSize: root.pairing ? Math.max(12, Math.round(root.previewSize * .48)) : 12
                                    color: root.theme.ink
                                    wrapMode: Text.WrapAnywhere
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
