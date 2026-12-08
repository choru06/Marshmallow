pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ShortcutCatalog.js" as Catalog

// The built-in keyboard controls, grouped by where they work. Read-only:
// every row can take keyboard focus so a screen reader can walk the list.
Item {
    id: guide
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property bool mirroredLayout: LayoutMirroring.enabled
    readonly property var groups: Catalog.visibleGroups({
        standalone: stateModel.standaloneMode !== false,
        profileShortcuts: stateModel.profileShortcuts === true,
        profileKeymap: stateModel.profileKeymap
    })
    readonly property var shownGroups: Catalog.filterGroups(groups, search.text)
    readonly property int resultCount: shownGroups.reduce((count, group) => count + group.entries.length, 0)
    implicitHeight: Math.min(560, searchBar.implicitHeight + 8 + column.implicitHeight)

    function clearSearch() {
        if (search.inputMethodComposing) Qt.inputMethod.reset();
        search.forceActiveFocus(Qt.TabFocusReason);
        search.clear();
    }
    function handleEscape(event) {
        if (search.inputMethodComposing) { event.accepted = false; return; }
        if (!search.text.length) { event.accepted = false; return; }
        event.accepted = true;
        clearSearch();
    }
    Keys.onEscapePressed: event => guide.handleEscape(event)

    RowLayout {
        id: searchBar
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: 8
        ToolField {
            id: search
            objectName: "shortcutSearch"
            theme: guide.theme
            label: "단축키 검색"
            placeholderText: "동작 또는 키 검색"
            maximumLength: 120
            Layout.minimumWidth: 48
            onTextChanged: if (scroller) scroller.scrollToTop()
            Keys.onEscapePressed: event => guide.handleEscape(event)
            Keys.onDownPressed: event => {
                if (inputMethodComposing || (event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                    event.accepted = false;
                    return;
                }
                const first = sections.itemAt(0);
                event.accepted = !!first && first.focusFirst();
            }
        }
        TouchButton {
            objectName: "shortcutClearSearch"
            theme: guide.theme
            symbol: "dismiss"
            label: "검색어 지우기"
            Layout.preferredWidth: 48
            enabled: search.text.length > 0
            onClicked: guide.clearSearch()
        }
    }

    FocusScrollView {
        id: scroller
        objectName: "shortcutGuideScroll"
        anchors.top: searchBar.bottom
        anchors.topMargin: 8
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        ColumnLayout {
            id: column
            width: scroller.availableWidth
            spacing: 8
            ToolLabel {
                objectName: "shortcutSearchResult"
                theme: guide.theme
                visible: search.text.trim().length > 0
                Layout.fillWidth: true
                text: guide.resultCount ? "단축키 " + guide.resultCount + "개"
                    : "검색 결과가 없어요. 다른 동작이나 키로 찾아 보세요."
            }
            Repeater {
                id: sections
                model: guide.shownGroups
                ColumnLayout {
                    id: section
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.bottomMargin: 8
                    spacing: 8
                    function focusFirst() {
                        const first = shortcutRows.itemAt(0);
                        if (!first) return false;
                        first.forceActiveFocus(Qt.TabFocusReason);
                        return true;
                    }
                    Text {
                        objectName: "shortcutGroupTitle_" + section.modelData.id
                        Layout.fillWidth: true
                        Layout.leftMargin: 4
                        text: section.modelData.title
                        color: guide.theme.ink
                        wrapMode: Text.Wrap
                        font.family: guide.theme.fontFamily
                        font.variableAxes: guide.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: guide.theme.typeScale.control
                        Accessible.role: Accessible.Heading
                        Accessible.name: text
                    }
                    Group {
                        objectName: "shortcutGroup_" + section.modelData.id
                        theme: guide.theme
                        Repeater {
                            id: shortcutRows
                            model: section.modelData.entries
                            Item {
                                id: row
                                required property var modelData
                                required property int index
                                readonly property real inner: Math.max(0, width - 32)
                                // Natural width of the key caps on one line.
                                readonly property real keysNatural: {
                                    let total = 0;
                                    for (let i = 0; i < chords.count; i++) {
                                        const chord = chords.itemAt(i);
                                        if (chord) total += chord.naturalWidth + (i > 0 ? keys.spacing : 0);
                                    }
                                    return total;
                                }
                                // Narrow screens and large text put the keys under the action.
                                readonly property bool stacked: label.implicitWidth + 16 + keysNatural > inner
                                objectName: "shortcut_" + section.modelData.id + "_" + modelData.id
                                Layout.fillWidth: true
                                implicitHeight: Math.max(48, (stacked ? label.height + 8 + keys.height
                                                                      : Math.max(label.height, keys.height)) + 20)
                                activeFocusOnTab: true
                                Accessible.role: Accessible.StaticText
                                Accessible.name: Catalog.accessibleName(modelData)
                                Accessible.focusable: true

                                Rectangle {
                                    objectName: "shortcutFocusRing"
                                    anchors.fill: parent
                                    anchors.margins: 3
                                    radius: Math.max(0, Math.min(guide.theme.radius, height / 2) - 3)
                                    color: "transparent"
                                    border.width: 2
                                    border.color: guide.theme.berry
                                    visible: row.activeFocus
                                }
                                Rectangle {
                                    visible: row.index < section.modelData.entries.length - 1
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 16
                                    height: 1
                                    color: guide.theme.tint
                                }
                                Text {
                                    id: label
                                    x: !row.stacked && guide.mirroredLayout ? 16 + keys.width + 16 : 16
                                    y: row.stacked ? 10 : (row.height - height) / 2
                                    width: row.stacked ? row.inner : Math.max(0, row.inner - keys.width - 16)
                                    text: row.modelData.label
                                    wrapMode: Text.Wrap
                                    color: guide.theme.ink
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.control
                                    Accessible.ignored: true
                                }
                                Flow {
                                    id: keys
                                    objectName: "shortcutKeys"
                                    x: row.stacked || guide.mirroredLayout ? 16 : 16 + row.inner - width
                                    y: row.stacked ? label.y + label.height + 8 : (row.height - height) / 2
                                    width: Math.min(row.inner, row.keysNatural)
                                    spacing: 6
                                    layoutDirection: guide.mirroredLayout ? Qt.RightToLeft : Qt.LeftToRight
                                    Accessible.ignored: true
                                    Repeater {
                                        id: chords
                                        model: row.modelData.keys
                                        Flow {
                                            id: chord
                                            objectName: "shortcutChord"
                                            width: Math.min(row.inner, naturalWidth)
                                            readonly property real naturalWidth: {
                                                let total = alternative.visible ? alternative.implicitWidth + spacing : 0;
                                                for (let i = 0; i < caps.count; i++) {
                                                    const item = caps.itemAt(i);
                                                    if (item) total += item.naturalWidth + (i > 0 ? spacing : 0);
                                                }
                                                return total;
                                            }
                                            required property var modelData
                                            required property int index
                                            spacing: 4
                                            Text {
                                                id: alternative
                                                visible: chord.index > 0
                                                text: "또는"
                                                color: guide.theme.secondary
                                                font.family: guide.theme.fontFamily
                                                font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                                font.pixelSize: guide.theme.typeScale.caption
                                            }
                                            Repeater {
                                                id: caps
                                                model: chord.modelData
                                                Row {
                                                    id: cap
                                                    required property string modelData
                                                    required property int index
                                                    spacing: 4
                                                    readonly property real naturalWidth: Math.max(keyFace.height, capText.implicitWidth + 16) + (plus.visible ? plus.implicitWidth + spacing : 0)
                                                    Text {
                                                        id: plus
                                                        visible: cap.index > 0
                                                        anchors.verticalCenter: parent.verticalCenter
                                                        text: "+"
                                                        color: guide.theme.secondary
                                                        font.family: guide.theme.fontFamily
                                                        font.pixelSize: guide.theme.typeScale.caption
                                                    }
                                                    // A key cap: the stroke shows below the face like a key's edge.
                                                    Rectangle {
                                                        id: keyFace
                                                        objectName: "shortcutKeyCap"
                                                        width: Math.max(0, Math.min(Math.max(height, capText.implicitWidth + 16), chord.width - (plus.visible ? plus.implicitWidth + cap.spacing : 0)))
                                                        height: capText.implicitHeight + 10
                                                        radius: Math.min(8, width / 2, height / 2)
                                                        color: guide.theme.stroke
                                                        Rectangle {
                                                            anchors.fill: parent
                                                            anchors.bottomMargin: 2
                                                            radius: parent.radius
                                                            color: guide.theme.tint
                                                            gradient: guide.theme.highContrast === true || guide.theme.reduceTransparency === true || (guide.theme.effectiveGraphicsQuality || guide.theme.graphicsQuality) === "simple" ? null : sugarFinish
                                                            Gradient {
                                                                id: sugarFinish
                                                                GradientStop { position: 0; color: Qt.tint(guide.theme.tint, Qt.rgba(1,1,1,0.10)) }
                                                                GradientStop { position: 1; color: guide.theme.tint }
                                                            }
                                                        }
                                                        Text {
                                                            id: capText
                                                            anchors.centerIn: parent
                                                            anchors.verticalCenterOffset: -1
                                                            text: cap.modelData
                                                            width: Math.max(0, keyFace.width - 8)
                                                            horizontalAlignment: Text.AlignHCenter
                                                            elide: Text.ElideRight
                                                            color: guide.theme.ink
                                                            font.family: guide.theme.fontFamily
                                                            font.variableAxes: guide.theme.fontAxes(Font.Bold)
                                                            font.weight: Font.Bold
                                                            font.pixelSize: guide.theme.typeScale.caption
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
