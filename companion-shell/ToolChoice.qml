// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "design.js" as Design

ComboBox {
    id: choice
    required property var theme
    property string label: ""
    property real popupWidth: width
    property real popupMaximumHeight: 280
    FontMetrics { id: textMetrics; font: committedText.font }
    readonly property real stampSize: Math.max(24, Math.ceil(textMetrics.height) + Design.spacing[0])
    readonly property real stampReserve: stampSize + 2 * Design.spacing[1]
    // Reserve a measured slot for every option, not only the selected one.
    // With large type or a tiny popup, move the seal below the reading band.
    function rowInset(width, fontSize, preferred) {
        const w = Number.isFinite(width) ? Math.max(0, width) : 0;
        const glyph = Number.isFinite(fontSize) ? Math.max(24, Math.ceil(fontSize)) : 24;
        const pad = Number.isFinite(preferred) ? Math.max(0, preferred) : 0;
        return Math.min(pad, Math.max(0, (w - glyph) / 2));
    }
    function stampLayout(available, nominal, fontSize, gap) {
        const w = Number.isFinite(available) ? Math.max(0, available) : 0;
        const size = Number.isFinite(nominal) ? Math.max(0, nominal) : 0;
        const text = Number.isFinite(fontSize) ? Math.max(24, Math.ceil(fontSize * 2)) : 24;
        const spacing = Number.isFinite(gap) ? Math.max(0, gap) : 0;
        if (size >= 16 && w >= size + 2 * spacing + text)
            return {mode: "inline", size: size, inlineReserve: size + 2 * spacing, bottomReserve: 0};
        const fitted = Math.min(size, w);
        if (fitted >= 16)
            return {mode: "stacked", size: fitted, inlineReserve: 0, bottomReserve: fitted + spacing};
        return {mode: "none", size: 0, inlineReserve: 0, bottomReserve: 0};
    }
    readonly property real optionHeight: Math.max(Design.touchTarget + Design.spacing[0],
        stampSize + 2 * Design.spacing[1], Math.ceil(textMetrics.height) + 2 * Design.spacing[2])
    readonly property bool presentationActive: visible && enabled
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    readonly property real popupMargin: Design.spacing[0]
    // Size from the control's option count, not the lazy popup delegate
    // model. A closed popup must have the same intrinsic size on open.
    function popupExtent(preferred, viewport, margin) {
        const extent = Number.isFinite(preferred) ? Math.max(0, preferred) : 0;
        const inset = Number.isFinite(margin) ? Math.max(0, margin) : 0;
        return Number.isFinite(viewport) ? Math.min(extent, Math.max(0, viewport - 2 * inset)) : extent;
    }
    function popupHeight(count, rowHeight, padding, maximum, viewport, margin) {
        const rows = Number.isFinite(count) ? Math.max(0, Math.floor(count)) : 0;
        const row = Number.isFinite(rowHeight) ? Math.max(0, rowHeight) : 0;
        const pad = Number.isFinite(padding) ? Math.max(0, padding) : 0;
        const cap = Number.isFinite(maximum) ? Math.max(0, maximum) : 0;
        return popupExtent(Math.min(rows * row + 2 * pad, cap), viewport, margin);
    }
    Layout.fillWidth: true
    implicitHeight: Math.max(optionHeight, Math.ceil(committedText.contentHeight) + 2 * Design.spacing[2])
    Layout.minimumHeight: implicitHeight
    implicitWidth: 160
    topPadding: Design.spacing[2]
    bottomPadding: Design.spacing[2]
    leftPadding: mirrored ? Design.spacing[5] + Design.spacing[0] : Design.spacing[2]
    rightPadding: mirrored ? Design.spacing[2] : Design.spacing[5] + Design.spacing[0]
    textRole: "label"
    valueRole: "id"
    Accessible.name: label
    Accessible.description: displayText
    // A popup is a view of one model, not permission to select the same row
    // number from a replacement. Retire it on replacement or loss of presentation.
    onModelChanged: if (motionReady && popup.visible) popup.close()
    onPresentationActiveChanged: if (motionReady && !presentationActive) {
        if (popup.visible) popup.close();
        syncDisclosure(true);
    }
    // The chevron follows the real popup state. Keep a single retargetable
    // animation, and settle it immediately when the accessibility policy changes.
    property bool motionReady: false
    property real disclosureAngle: 0
    readonly property real targetAngle: popup && popup.visible ? 180 : 0
    function syncDisclosure(immediate) {
        if (!motionReady) return;
        disclosureClock.stop();
        const duration = motion.times.press;
        if (immediate || !motion.spatial || !presentationActive || !duration) {
            disclosureAngle = targetAngle;
        } else if (disclosureAngle !== targetAngle) {
            disclosureClock.duration = duration;
            disclosureClock.to = targetAngle;
            disclosureClock.start();
        }
    }
    Component.onCompleted: { motionReady = true; syncDisclosure(true); }
    onTargetAngleChanged: syncDisclosure(false)
    onVisibleChanged: if (!visible) syncDisclosure(true)
    onEnabledChanged: if (!enabled) syncDisclosure(true)
    MotionStyle {
        id: motion
        theme: choice.theme
        channel: "controls"
        onSignatureChanged: choice.syncDisclosure(true)
    }
    NumberAnimation {
        id: disclosureClock
        target: choice; property: "disclosureAngle"
        easing.type: Easing.OutCubic
    }
    contentItem: Text {
        id: committedText
        objectName: "toolChoiceCommittedText"
        text: choice.displayText
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        // Long values remain readable instead of relying on a hover tooltip.
        elide: Text.ElideNone
        horizontalAlignment: choice.mirrored ? Text.AlignRight : Text.AlignLeft
        verticalAlignment: Text.AlignVCenter
        color: choice.theme.ink
        font.family: choice.theme.fontFamily
        font.variableAxes: choice.theme.fontAxes(Font.Normal)
        font.pixelSize: choice.theme.typeScale.control
    }
    indicator: Text {
        objectName: "toolChoiceChevron"
        x: choice.mirrored ? Design.spacing[2] : choice.width - width - Design.spacing[2]
        anchors.verticalCenter: parent.verticalCenter
        text: "⌄"
        rotation: choice.disclosureAngle
        color: choice.theme.berry
        font.family: choice.theme.fontFamily
        font.pixelSize: 22
        Accessible.ignored: true
    }
    background: ToolWell {
        theme: choice.theme
        focused: choice.activeFocus || choice.popup.visible
        available: choice.enabled
        pressed: choice.down
        recessed: false
    }
    delegate: ItemDelegate {
        id: option
        required property var modelData
        required property int index
        width: ListView.view ? ListView.view.width : choice.width
        height: Math.max(choice.optionHeight, Math.ceil(optionText.contentHeight) + topPadding + bottomPadding)
        leftPadding: choice.rowInset(width, choice.theme.typeScale.control, Design.spacing[2])
        rightPadding: leftPadding
        topPadding: Design.spacing[2]
        bottomPadding: Design.spacing[2] + sealPlan.bottomReserve
        readonly property var sealPlan: choice.stampLayout(availableWidth, choice.stampSize,
            choice.theme.typeScale.control, Design.spacing[1])
        highlighted: choice.highlightedIndex === index
        text: modelData.label
        Accessible.name: text
        Accessible.selected: choice.currentIndex === index
        contentItem: Text {
            id: optionText
            objectName: "toolChoiceOptionText"
            text: option.text
            textFormat: Text.PlainText
            color: choice.theme.ink
            wrapMode: Text.Wrap
            elide: Text.ElideNone
            // Layout is identical for checked and unchecked rows. Changing
            // the committed selection cannot change the measured reading area.
            leftPadding: choice.mirrored ? option.sealPlan.inlineReserve : 0
            rightPadding: !choice.mirrored ? option.sealPlan.inlineReserve : 0
            horizontalAlignment: choice.mirrored ? Text.AlignRight : Text.AlignLeft
            verticalAlignment: Text.AlignVCenter
            font.family: choice.theme.fontFamily
            font.variableAxes: choice.theme.fontAxes(Font.Normal)
            font.pixelSize: choice.theme.typeScale.control
        }
        Rectangle {
            objectName: "toolChoiceSelectionStamp"
            visible: choice.currentIndex === option.index && option.sealPlan.mode !== "none"
            x: option.sealPlan.mode === "stacked" ? (option.width - width) / 2
                : choice.mirrored ? option.leftPadding : option.width - option.rightPadding - width
            y: option.sealPlan.mode === "stacked" ? option.height - Design.spacing[2] - height
                : (option.height - height) / 2
            width: option.sealPlan.size
            height: width
            radius: width / 2
            color: "transparent"
            border.width: choice.theme.highContrast === true ? 2 : 1
            border.color: choice.theme.berry
            enabled: false
            Accessible.ignored: true
            ControlTileMark {
                anchors.centerIn: parent
                color: "transparent"
                markColor: choice.theme.berry
            }
        }
        background: Rectangle {
            radius: Math.min(12, height / 2, width / 2)
            color: option.highlighted ? choice.theme.tint : choice.theme.paper
            // Highlight is prospective; the separate stamp is the committed
            // value. Never interpolate semantic focus/contrast between rows.
            border.width: option.highlighted ? 2 : 0
            border.color: choice.theme.berry
        }
    }
    popup: Popup {
        id: optionsPopup
        y: choice.height + Design.spacing[0]
        x: choice.mirrored ? 0 : Math.min(0, choice.width - width)
        // Let Qt's overlay positioner fit the resulting rectangle within
        // the window, including callers inside scrolled or mirrored pages.
        margins: choice.popupMargin
        width: choice.popupExtent(choice.popupWidth,
            choice.Window.window ? choice.Window.window.width : NaN, margins)
        padding: Design.spacing[0]
        // Estimate the same seal reservation before lazy delegates exist.
        // Wrapped text can still scroll, but a short stacked row should not
        // be needlessly clipped by the old horizontal-only height estimate.
        readonly property real rowWidth: Math.max(0, width - 2 * padding)
        readonly property real rowPadding: choice.rowInset(rowWidth, choice.theme.typeScale.control, Design.spacing[2])
        readonly property var initialSeal: choice.stampLayout(Math.max(0, rowWidth - 2 * rowPadding),
            choice.stampSize, choice.theme.typeScale.control, Design.spacing[1])
        implicitHeight: choice.popupHeight(choice.count,
            Math.max(choice.optionHeight, choice.implicitHeight) + initialSeal.bottomReserve, padding,
            choice.popupMaximumHeight, choice.Window.window ? choice.Window.window.height : NaN, margins)
        onOpened: {
            // Lazy delegates do not exist while closed. Reveal the actual
            // selection after model/layout activation, without changing it.
            optionsList.forceLayout();
            if (choice.currentIndex >= 0 && choice.currentIndex < optionsList.count)
                optionsList.positionViewAtIndex(choice.currentIndex, ListView.Contain);
        }
        contentItem: ListView {
            id: optionsList
            clip: true
            implicitHeight: contentHeight
            model: choice.popup.visible ? choice.delegateModel : null
            currentIndex: choice.highlightedIndex
            // The complete highlighted row stays visible during keyboard
            // navigation, not just a sliver at the viewport boundary.
            highlightRangeMode: ListView.ApplyRange
            preferredHighlightBegin: 0
            preferredHighlightEnd: height
            highlightMoveDuration: 0
            boundsBehavior: Flickable.StopAtBounds
            ScrollIndicator.vertical: ScrollIndicator {}
        }
        background: Rectangle {
            radius: Math.max(0, Math.min(choice.theme.radius ?? Design.radius, width / 2, height / 2))
            color: choice.theme.paper
            border.width: choice.theme.highContrast === true ? 2 : 1
            border.color: choice.theme.highContrast === true ? choice.theme.berry : choice.theme.stroke
        }
    }
}
