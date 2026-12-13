pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "ShortcutCatalog.js" as Catalog
import "ShortcutBinds.js" as Binds

// The built-in keyboard controls, grouped by where they work. Read-only:
// every row can take keyboard focus so a screen reader can walk the list.
// In the Marshmallow session the global keys are the ones the compositor
// matches right now (ShortcutLiveKeys.qml): a key the user changed is shown
// as it is, an action without a key says so, and a panel key that a global
// key takes first carries a warning.
Item {
    id: guide
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property bool mirroredLayout: LayoutMirroring.enabled
    readonly property var catalogGroups: Catalog.visibleGroups({
        standalone: stateModel.standaloneMode !== false,
        profileShortcuts: stateModel.profileShortcuts === true,
        profileKeymap: stateModel.profileKeymap,
        profileBackend: stateModel.profileBackend,
        taskManagerShortcut: stateModel.taskManagerShortcut === true,
        magnifierAvailable: stateModel.magnifierAvailable === true
    })
    // What the compositor answered, or null: then the built-in list stands.
    readonly property var liveKeys: liveSource.live
    readonly property var groups: liveKeys
        ? Binds.merge(Catalog.groups, catalogGroups, liveKeys, Catalog.spokenChord) : catalogGroups
    // Listed actions that have no key, or whose key a global key takes first.
    readonly property int issueCount: liveKeys ? Binds.issueCount(groups) : 0
    readonly property string liveStatus: liveKeys
        ? (issueCount > 0 ? "지금 실제로 동작하는 키예요. 키가 없거나 겹치는 동작이 " + issueCount + "개 있어요."
                          : "지금 실제로 동작하는 키예요.")
        : liveSource.phase === "unavailable" ? "지금 쓰는 키를 읽지 못해서 기본 단축키를 보여 줘요." : ""
    readonly property var shownGroups: Catalog.filterGroups(groups, search.text)
    readonly property int resultCount: shownGroups.reduce((count, group) => count + group.entries.length, 0)
    implicitHeight: Math.min(560, searchBar.implicitHeight + 8 + column.implicitHeight)

    // A shortcut is an instruction, not decoration: no modifier or key
    // name may be replaced by an ellipsis. Keep the + with its next key.
    function capGeometry(available, natural, plusWidth, gap) {
        const safe = n => Number.isFinite(n) ? Math.max(0, n) : 0;
        const limit = safe(available), face = safe(natural), sign = safe(plusWidth);
        const spacing = sign > 0 ? safe(gap) : 0;
        const stacked = sign > 0 && limit < sign + spacing + Math.min(face, 24);
        const width = Math.min(limit, face + sign + spacing);
        const prefix = Math.min(width, sign);
        return {width: width, stacked: stacked, plusWidth: prefix,
            faceWidth: stacked ? width : Math.max(0, width - prefix - spacing),
            faceX: stacked ? 0 : prefix + spacing};
    }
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
    // Navigate the live Repeater delegates instead of caching row objects or
    // indexes across search/profile changes. Tab keeps its ordinary focus chain.
    function focusBoundary(last) {
        const step = last ? -1 : 1;
        for (let i = last ? sections.count - 1 : 0;
                i >= 0 && i < sections.count; i += step) {
            const section = sections.itemAt(i);
            if (section && section.focusRow(last ? section.rowCount - 1 : 0))
                return true;
        }
        return false;
    }
    function moveRow(sectionIndex, rowIndex, step) {
        const current = sections.itemAt(sectionIndex);
        if (!current) return false;
        if (current.focusRow(rowIndex + step)) return true;
        for (let i = sectionIndex + step; i >= 0 && i < sections.count; i += step) {
            const section = sections.itemAt(i);
            if (section && section.focusRow(step < 0 ? section.rowCount - 1 : 0))
                return true;
        }
        if (step < 0) {
            search.forceActiveFocus(Qt.BacktabFocusReason);
            scroller.scrollToTop();
            return true;
        }
        // No wrapping or scrolling away from the final row.
        return false;
    }
    Keys.onEscapePressed: event => guide.handleEscape(event)

    ShortcutLiveKeys {
        id: liveSource
        objectName: "shortcutLiveKeys"
        backend: guide.stateModel.standaloneMode !== false ? String(guide.stateModel.profileBackend || "") : ""
        wanted: guide.visible
    }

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
                event.accepted = guide.focusBoundary(false);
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
            ToolLabel {
                objectName: "shortcutLiveStatus"
                theme: guide.theme
                visible: text.length > 0 && search.text.trim().length === 0
                Layout.fillWidth: true
                text: guide.liveStatus
            }
            Repeater {
                id: sections
                model: guide.shownGroups
                ColumnLayout {
                    id: section
                    required property var modelData
                    required property int index
                    readonly property int rowCount: shortcutRows.count
                    Layout.fillWidth: true
                    Layout.bottomMargin: 8
                    spacing: 8
                    function focusRow(index) {
                        if (index < 0 || index >= shortcutRows.count) return false;
                        const item = shortcutRows.itemAt(index);
                        if (!item || !item.visible || !item.enabled) return false;
                        item.forceActiveFocus(Qt.OtherFocusReason);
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
                                // A row with a note is taller by the note; the action and
                                // its keys keep their place in the part above it.
                                readonly property real noteSpace: note.visible ? note.height + 6 : 0
                                objectName: "shortcut_" + section.modelData.id + "_" + modelData.id
                                Layout.fillWidth: true
                                implicitHeight: Math.max(48, (stacked ? label.height + 8 + keys.height
                                                                      : Math.max(label.height, keys.height)) + 20) + noteSpace
                                activeFocusOnTab: true
                                Accessible.role: Accessible.StaticText
                                Accessible.name: Catalog.accessibleName(modelData)
                                Accessible.focusable: true
                                Keys.onPressed: event => {
                                    // Do not consume modified keys, Tab, or Escape.
                                    // Escape still bubbles to the guide's search handler.
                                    if ((event.modifiers & ~Qt.KeypadModifier) !== Qt.NoModifier) {
                                        event.accepted = false;
                                        return;
                                    }
                                    switch (event.key) {
                                    case Qt.Key_Up:
                                        guide.moveRow(section.index, row.index, -1);
                                        break;
                                    case Qt.Key_Down:
                                        guide.moveRow(section.index, row.index, 1);
                                        break;
                                    case Qt.Key_Home:
                                        guide.focusBoundary(false);
                                        break;
                                    case Qt.Key_End:
                                        guide.focusBoundary(true);
                                        break;
                                    default:
                                        event.accepted = false;
                                        return;
                                    }
                                    event.accepted = true;
                                }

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
                                    y: row.stacked ? 10 : (row.height - row.noteSpace - height) / 2
                                    width: row.stacked ? row.inner : Math.max(0, row.inner - keys.width - 16)
                                    text: row.modelData.label
                                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                    color: guide.theme.ink
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.control
                                    Accessible.ignored: true
                                }
                                // Why the row has no key, or which global key takes its key.
                                Text {
                                    id: note
                                    objectName: "shortcutNote"
                                    visible: text.length > 0
                                    x: 16
                                    y: row.height - 10 - height
                                    width: row.inner
                                    text: typeof row.modelData.note === "string" ? row.modelData.note : ""
                                    textFormat: Text.PlainText
                                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                    color: guide.theme.secondary
                                    font.family: guide.theme.fontFamily
                                    font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                    font.pixelSize: guide.theme.typeScale.caption
                                    Accessible.ignored: true
                                }
                                Flow {
                                    id: keys
                                    objectName: "shortcutKeys"
                                    x: row.stacked || guide.mirroredLayout ? 16 : 16 + row.inner - width
                                    y: row.stacked ? label.y + label.height + 8 : (row.height - row.noteSpace - height) / 2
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
                                                width: Math.min(implicitWidth, chord.width)
                                                wrapMode: Text.WrapAnywhere
                                                color: guide.theme.secondary
                                                font.family: guide.theme.fontFamily
                                                font.variableAxes: guide.theme.fontAxes(Font.Normal)
                                                font.pixelSize: guide.theme.typeScale.caption
                                            }
                                            Repeater {
                                                id: caps
                                                model: chord.modelData
                                                Item {
                                                    id: cap
                                                    required property string modelData
                                                    required property int index
                                                    readonly property real spacing: 4
                                                    TextMetrics { id: keyMetrics; text: cap.modelData; font: capText.font }
                                                    FontMetrics { id: keyFont; font: capText.font }
                                                    readonly property real faceNatural: Math.max(keyFont.height + 10, Math.ceil(keyMetrics.advanceWidth) + 16)
                                                    readonly property real signNatural: cap.index > 0 ? plus.implicitWidth : 0
                                                    readonly property real naturalWidth: faceNatural + (cap.index > 0 ? signNatural + spacing : 0)
                                                    readonly property var pose: guide.capGeometry(chord.width, faceNatural, signNatural, spacing)
                                                    width: pose.width
                                                    implicitHeight: pose.stacked ? plus.height + spacing + keyFace.height
                                                        : Math.max(keyFace.height, plus.visible ? plus.height : 0)
                                                    Text {
                                                        id: plus
                                                        visible: cap.index > 0
                                                        width: cap.pose.plusWidth
                                                        x: cap.pose.stacked ? (cap.width - width) / 2 : 0
                                                        y: cap.pose.stacked ? 0 : (cap.height - height) / 2
                                                        wrapMode: Text.WrapAnywhere
                                                        horizontalAlignment: Text.AlignHCenter
                                                        text: "+"
                                                        color: guide.theme.secondary
                                                        font.family: guide.theme.fontFamily
                                                        font.pixelSize: guide.theme.typeScale.caption
                                                    }
                                                    // A key cap: the stroke shows below the face like a key's edge.
                                                    Rectangle {
                                                        id: keyFace
                                                        objectName: "shortcutKeyCap"
                                                        x: cap.pose.faceX
                                                        y: cap.pose.stacked ? plus.height + cap.spacing : (cap.height - height) / 2
                                                        width: cap.pose.faceWidth
                                                        height: capText.contentHeight + 10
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
                                                            objectName: "shortcutKeyText"
                                                            text: cap.modelData
                                                            width: Math.max(0, keyFace.width - Math.min(8, keyFace.width / 4))
                                                            horizontalAlignment: Text.AlignHCenter
                                                            wrapMode: Text.WrapAnywhere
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
