// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Layouts
import "ImeLookupLogic.js" as Lookup

// The actual candidate view, separately testable from the Wayland layer.
Flickable {
    id: viewport
    required property var theme
    required property var ime
    property string ownerOutput: ""
    property bool presentationActive: visible && enabled
    readonly property int activeIndex: ime && ime.state ? ime.state.cursor : -1
    readonly property real revision: ime && ime.state ? ime.state.revision : -1
    property bool followPending: false
    implicitHeight: body.implicitHeight
    contentHeight: body.implicitHeight
    contentWidth: width
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    function scheduleFollow() {
        if (!presentationActive) return;
        followPending = true;
        Qt.callLater(followCursor);
    }
    function followCursor() {
        if (!presentationActive) { followPending = false; return; }
        if (!followPending || moving || dragging) return;
        followPending = false;
        for (let i=0; i<rows.count; ++i) {
            const row = rows.itemAt(i);
            if (row && row.candidateIndex === activeIndex) {
                const top = row.mapToItem(body,0,0).y;
                contentY = Lookup.scrollOffset(contentY,top,row.height,height,contentHeight);
                return;
            }
        }
    }
    onActiveIndexChanged: scheduleFollow()
    onRevisionChanged: scheduleFollow()
    onHeightChanged: scheduleFollow()
    // Delegates get their positions during layout, after a revision update.
    onContentHeightChanged: scheduleFollow()
    onPresentationActiveChanged: if (presentationActive) scheduleFollow(); else followPending = false
    onMovementEnded: followCursor()
    component LookupButton: TouchButton {
        id: control
        property string lookupAction: ""
        property int candidateIndex: -1
        property var heldIntent: null
        property bool invalidated: false
        readonly property var liveIntent: ({
            provider: viewport.ime,
            session: viewport.ime ? viewport.ime.lookupSession : null,
            revision: viewport.revision,
            output: viewport.ownerOutput,
            action: lookupAction,
            index: candidateIndex,
            allowed: viewport.presentationActive && visible && enabled
                && !!viewport.ime && viewport.ime.lookupActionable
        })
        focusPolicy: Qt.NoFocus
        onLiveIntentChanged: if (heldIntent && !Lookup.sameIntent(heldIntent,liveIntent)) invalidated = true
        onPressed: { heldIntent = liveIntent; invalidated = !liveIntent.allowed; }
        onCanceled: { heldIntent = null; invalidated = false; }
        onClicked: {
            const intent = heldIntent || liveIntent;
            const valid = !invalidated && Lookup.sameIntent(intent,liveIntent);
            heldIntent = null;
            invalidated = false;
            if (valid) intent.provider.send(intent.action,intent.index,intent.revision,intent.session);
        }
    }
    ColumnLayout {
        id: body
        width: viewport.width
        spacing: 6
        ToolLabel {
            theme: viewport.theme
            heading: true
            visible: !!viewport.ime && viewport.ime.showStatus
            text: viewport.ime && viewport.ime.state ? viewport.ime.state.label : ""
        }
        ToolLabel {
            theme: viewport.theme
            visible: !!viewport.ime && !!viewport.ime.state && viewport.ime.state.preeditVisible
            text: viewport.ime && viewport.ime.state ? viewport.ime.state.preedit : ""
        }
        ToolLabel {
            theme: viewport.theme
            visible: !!viewport.ime && !!viewport.ime.state && viewport.ime.state.auxVisible
            text: viewport.ime && viewport.ime.state ? viewport.ime.state.aux : ""
        }
        Repeater {
            id: rows
            model: viewport.ime && viewport.ime.hasLookup ? viewport.ime.state.rows : []
            LookupButton {
                id: candidate
                required property var modelData
                objectName: "imeCandidate_" + candidateIndex
                theme: viewport.theme
                Layout.fillWidth: true
                rightPadding: width >= 64 ? 34 : 10
                text: (modelData.label ? modelData.label + "  " : "") + modelData.text
                label: text + (accent ? ", 현재 후보" : "")
                enabled: !!modelData.label && !!viewport.ime && viewport.ime.lookupActionable
                accent: viewport.activeIndex === modelData.index
                lookupAction: "select"
                candidateIndex: modelData.index
                // A fixed trailing slot: cursor changes never shift the text.
                Rectangle {
                    objectName: "imeCursorSeal"
                    anchors.right: parent.right
                    anchors.rightMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    width: 14; height: 14; radius: 7
                    visible: candidate.accent && candidate.width >= 64
                    color: viewport.theme.paper
                    border.width: viewport.theme.highContrast === true ? 2 : 1
                    border.color: viewport.theme.berry
                    Accessible.ignored: true
                    ControlTileMark {
                        anchors.centerIn: parent
                        color: "transparent"
                        markColor: viewport.theme.berry
                    }
                }
            }
        }
        GridLayout {
            Layout.fillWidth: true
            columns: viewport.width >= 102 ? 2 : 1
            columnSpacing: 6; rowSpacing: 6
            visible: !!viewport.ime && viewport.ime.hasLookup && (viewport.ime.state.previous || viewport.ime.state.following)
            LookupButton {
                objectName: "imePrevious"
                theme: viewport.theme
                text: "이전"
                Layout.fillWidth: true
                enabled: !!viewport.ime && viewport.ime.lookupActionable && viewport.ime.state.previous
                lookupAction: "prev"
            }
            LookupButton {
                objectName: "imeNext"
                theme: viewport.theme
                text: "다음"
                Layout.fillWidth: true
                enabled: !!viewport.ime && viewport.ime.lookupActionable && viewport.ime.state.following
                lookupAction: "next"
            }
        }
    }
}
