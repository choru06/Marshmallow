// SPDX-License-Identifier: MIT
import QtQuick
import QtQuick.Layouts
import ".."
import "../design.js" as Design
import "../EmptyStateLogic.js" as Empty

// A whole screen to start from: a compact header (back, a short title, a save
// status), a scrolling body, an empty state that takes the body's place, and
// a footer pinned at the bottom whose destructive action is confirmed in
// place. Esc leaves one layer at a time: the confirmation, then the page.
//
//     ScreenPageTemplate {
//         id: page
//         theme: stateModel.theme
//         title: "메모"
//         showBack: true
//         status: saveState
//         empty: model.count === 0
//         emptyMessage: "아직 메모가 없어요"
//         emptyActionText: "새 메모"
//         onEmptyAction: newMemo()
//         onBackRequested: stateModel.openPage("controls")
//
//         MarshmallowSection { theme: page.theme; title: "오늘"; ... }
//         DisclosureSection { theme: page.theme; title: "자세히"; ... }
//
//         confirmMessage: "메모를 모두 지웁니다. 되돌릴 수 없습니다."
//         confirmText: "모두 지우기"
//         onConfirmed: clearAll()
//         footer: TouchButton { theme: page.theme; text: "모두 지우기"; onClicked: page.askConfirm(this) }
//     }
FocusScope {
    id: page
    required property var theme
    // 1-3 words. Leave empty inside a sheet that already shows the title.
    property string title: ""
    property bool showBack: false
    property string backLabel: "뒤로"
    // StatusChip state: "", "saving", "applied" or "failed".
    property string status: ""
    property string statusText: ""
    // true swaps the body for the empty state.
    property bool empty: false
    property string emptyMessage: ""
    property string emptyActionText: ""
    property string emptyActionSymbol: ""
    property string emptyMood: "calm"
    property string confirmMessage: ""
    property string confirmText: "확인"
    property int confirmTimeoutMs: 0
    property int spacing: Design.spacing[2]
    // Body sections, top to bottom.
    default property alias content: bodyColumn.data
    // Replaces the built-in empty state with the screen's own.
    property alias emptyState: emptySlot.data
    // The pinned action row.
    property alias footer: confirmArea.actions
    readonly property alias confirming: confirmArea.confirming
    readonly property alias confirmBar: confirmArea
    readonly property alias statusChip: chip
    readonly property bool hasHeader: title !== "" || showBack || status !== ""
    readonly property bool customEmptyState: emptySlot.children.length > 0
    signal backRequested()
    signal emptyAction()
    signal confirmed()
    signal canceled()

    function askConfirm(from) { confirmArea.ask(from); }
    function cancelConfirm() { confirmArea.cancelConfirmation(); }
    function scrollToTop() { scroll.scrollToTop(); }

    property bool snappingMotion: false
    readonly property bool paintActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    function settleEmptyPose() {
        if (!footerArea) return;
        snappingMotion = true;
        emptyReveal = Qt.binding(() => page.empty ? 1 : 0);
        effectProgress = Qt.binding(() => page.empty ? 1 : 0);
        snappingMotion = false;
    }
    onPaintActiveChanged: if (!paintActive) settleEmptyPose()
    // A hidden body keeps its data, not its accessibility/input ownership.
    // 0 = the body is shown, 1 = the empty state is.
    property real emptyReveal: empty ? 1 : 0
    // Effects are independently monotone; a spatial spring may reverse.
    property real effectProgress: empty ? 1 : 0
    readonly property real emptyShown: Math.max(0, Math.min(1, emptyReveal))
    readonly property real swapScale: 0.96
    readonly property real swapTravel: Math.min(Design.travel, motion.travel)

    implicitWidth: layout.implicitWidth
    implicitHeight: header.implicitHeight * (header.visible ? 1 : 0)
        + Math.max(bodyColumn.implicitHeight, page.empty ? emptyArea.implicitHeight : 0)
        + (footerArea.visible ? footerArea.implicitHeight : 0)
        + page.spacing * ((header.visible ? 1 : 0) + (footerArea.visible ? 1 : 0))

    Keys.onEscapePressed: event => {
        if (confirmArea.confirming) confirmArea.cancelConfirmation();
        else if (showBack) backRequested();
        else event.accepted = false;
    }
    Keys.onBackPressed: event => {
        if (confirmArea.confirming) confirmArea.cancelConfirmation();
        else if (showBack) backRequested();
        else event.accepted = false;
    }

    MotionStyle {
        id: motion
        theme: page.theme
        channel: "controls"
        onSignatureChanged: page.settleEmptyPose()
    }
    Behavior on effectProgress {
        enabled: page.paintActive && !page.snappingMotion && motion.fade && motion.duration("fade") > 0
        NumberAnimation {
            duration: motion.duration("fade")
            easing.bezierCurve: motion.fadeCurve(page.empty)
        }
    }
    Behavior on emptyReveal {
        enabled: page.paintActive && !page.snappingMotion && motion.spatial && motion.duration("enter") > 0
        NumberAnimation {
            duration: motion.duration("enter")
            easing.type: motion.easing("enter")
            easing.bezierCurve: motion.bezierCurve("enter")
        }
    }

    ColumnLayout {
        id: layout
        anchors.fill: parent
        spacing: page.spacing

        RowLayout {
            id: header
            objectName: "pageHeader"
            visible: page.hasHeader
            Layout.fillWidth: true
            spacing: Design.spacing[1]
            TouchButton {
                objectName: "pageBack"
                theme: page.theme
                visible: page.showBack
                Layout.preferredWidth: Design.touchTarget
                Layout.leftMargin: -Design.spacing[1]
                curve: Design.touchTarget / 2
                plain: true
                symbol: "go-previous"
                label: page.backLabel
                onClicked: page.backRequested()
            }
            Text {
                objectName: "pageTitle"
                Layout.fillWidth: true
                Layout.minimumHeight: Design.touchTarget
                verticalAlignment: Text.AlignVCenter
                text: page.title
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: page.theme.ink
                font.family: page.theme.fontFamily
                font.variableAxes: page.theme.fontAxes(Font.Bold)
                font.pixelSize: page.theme.typeScale.section
                font.weight: Font.Bold
                Accessible.role: Accessible.Heading
                Accessible.name: page.title
            }
            StatusChip {
                id: chip
                objectName: "pageStatus"
                theme: page.theme
                status: page.status
                text: page.statusText
                Layout.alignment: Qt.AlignVCenter
            }
        }

        Item {
            id: bodyArea
            Layout.fillWidth: true
            Layout.fillHeight: true
            implicitHeight: Math.max(bodyColumn.implicitHeight, page.empty ? emptyArea.implicitHeight : 0)

            FocusScrollView {
                id: scroll
                objectName: "pageScroll"
                anchors.fill: parent
                contentHeight: bodyColumn.implicitHeight
                // Only the current logical page owns input and is painted.
                // Do not translate a live editor, scroll view or its hit plane.
                visible: !page.empty
                enabled: !page.empty
                Accessible.ignored: page.empty
                ColumnLayout {
                    id: bodyColumn
                    objectName: "pageBody"
                    width: scroll.availableWidth
                    spacing: page.spacing
                }
            }
            FocusScrollView {
                id: emptyArea
                objectName: "pageEmpty"
                anchors.fill: parent
                readonly property real readingHeight: page.customEmptyState ? emptySlot.implicitHeight : builtInEmpty.implicitHeight
                readonly property var reading: Empty.readingExtent(availableHeight, readingHeight)
                implicitHeight: readingHeight
                contentHeight: reading.height
                visible: page.empty
                enabled: page.empty
                Accessible.ignored: !page.empty
                Item {
                    width: emptyArea.availableWidth
                    height: emptyArea.reading.height
                    ColumnLayout {
                        id: emptySlot
                        anchors.left: parent.left
                        anchors.right: parent.right
                        y: emptyArea.reading.top
                        visible: page.customEmptyState
                        spacing: page.spacing
                    }
                    EmptyStateCard {
                        id: builtInEmpty
                        objectName: "pageEmptyCard"
                        anchors.left: parent.left
                        anchors.right: parent.right
                        y: emptyArea.reading.top
                        visible: !page.customEmptyState
                        theme: page.theme
                        framed: false
                        animateEntry: false
                        externalPose: true
                        externalReveal: page.emptyReveal
                        externalEffect: page.effectProgress
                        message: page.emptyMessage
                        actionText: page.emptyActionText
                        actionSymbol: page.emptyActionSymbol
                        mood: page.emptyMood
                        onAction: page.emptyAction()
                    }
                }
            }
        }

        ColumnLayout {
            id: footerArea
            objectName: "pageFooter"
            visible: confirmArea.hasActions || confirmArea.confirming
            Layout.fillWidth: true
            spacing: Design.spacing[1]
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: 1
                color: page.theme.stroke !== undefined ? page.theme.stroke : page.theme.tint
                opacity: motion.fade ? 1 - Math.max(0, Math.min(1, confirmArea.effectProgress)) : (confirmArea.confirming ? 0 : 1)
            }
            InlineConfirmBar {
                id: confirmArea
                objectName: "pageConfirm"
                theme: page.theme
                Layout.fillWidth: true
                message: page.confirmMessage
                confirmText: page.confirmText
                timeoutMs: page.confirmTimeoutMs
                onConfirmed: page.confirmed()
                onCanceled: page.canceled()
            }
        }
    }
}
