import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

// A named amount inside a Group, set with a thin slider instead of plus and minus buttons.
Item {
    id: row
    required property var theme
    required property string title
    required property string keyName
    required property real value
    required property real minimum
    required property real maximum
    required property real increment
    property string unit: ""
    // Optional: shows the value another way (a time of day); the slider stays numeric.
    property var formatValue: null
    function valueLabel(amount) {
        return typeof formatValue === "function" ? String(formatValue(amount)) : Number(amount.toFixed(2)) + unit;
    }
    property bool divider: true
    signal settled(real amount)

    Layout.fillWidth: true
    readonly property bool stacked: width < 360 || titleText.implicitWidth > 78 || valueText.implicitWidth > 46
    // Stacked, the title sits above the slider with room from the card edge
    // or the hairline of the row above.
    readonly property int stackedTopPadding: 12
    implicitHeight: stacked ? Math.max(82, stackedTopPadding + Math.ceil(titleText.implicitHeight) + 48 + 4) : 60
    opacity: enabled ? 1 : 0.48
    property bool syncingValue: false
    onValueChanged: reconcile()
    Component.onCompleted: reconcile()
    onVisibleChanged: slider.cancelPointer()
    onEnabledChanged: slider.cancelPointer()
    function reconcile() {
        if (slider.pressed || slider.releasePending) return;
        syncingValue = true;
        slider.value = value;
        syncingValue = false;
    }

    Rectangle {
        visible: row.divider
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        height: 1
        color: row.theme.tint
    }
    GridLayout {
        columns: row.stacked ? 2 : 3
        rowSpacing: 0
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        anchors.topMargin: row.stacked ? row.stackedTopPadding : 0
        anchors.bottomMargin: row.stacked ? 4 : 0
        columnSpacing: 14
        Text {
            id: titleText
            objectName: row.keyName + "Title"
            Layout.row: 0
            Layout.column: 0
            Layout.fillWidth: row.stacked
            Layout.preferredWidth: row.stacked ? -1 : 78
            text: row.title
            textFormat: Text.PlainText
            elide: Text.ElideRight
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.body
            color: row.theme.ink
        }
        Slider {
            id: slider
            objectName: row.keyName + "Slider"
            Layout.row: row.stacked ? 1 : 0
            Layout.column: row.stacked ? 0 : 1
            Layout.columnSpan: row.stacked ? 2 : 1
            Layout.fillWidth: true
            Layout.minimumHeight: 48
            implicitHeight: 48
            from: row.minimum
            to: row.maximum
            stepSize: row.increment
            snapMode: Slider.SnapAlways
            focusPolicy: Qt.StrongFocus
            Accessible.name: row.title
            Accessible.description: row.valueLabel(value)
            // A visibility or enabled change can cancel the press while its
            // binding is still evaluating. Defer pointer release processing;
            // keyboard moves remain synchronous.
            property bool pointerArmed: false
            property bool releasePending: false
            function cancelPointer() {
                if (!pointerArmed && !releasePending) return;
                pointerArmed = false;
                releasePending = false;
                Qt.callLater(row.reconcile);
            }
            function finishRelease() {
                if (!releasePending) return;
                releasePending = false;
                if (!pressed && !pointerArmed) commit();
            }
            function commit() {
                if (row.syncingValue) return;
                if (!row.enabled || !row.visible) {
                    Qt.callLater(row.reconcile);
                    return;
                }
                if (Math.abs(value - row.value) <= 0.0001) return;
                row.settled(value);
                // An accepted change has already moved row.value (the pending
                // value). A refused one has not: put the thumb back on what is in effect.
                Qt.callLater(row.reconcile);
            }
            onPressedChanged: {
                if (pressed) {
                    pointerArmed = true;
                    releasePending = false;
                } else if (pointerArmed) {
                    pointerArmed = false;
                    releasePending = true;
                    Qt.callLater(finishRelease);
                }
            }
            onMoved: if (!pressed && !pointerArmed && !releasePending) commit()
            PointerPull { control: slider; theme: row.theme; pressed: slider.pressed; follows: false }
            background: Item {
                Rectangle {
                    anchors.fill: parent
                    radius: 12
                    color: "transparent"
                    border.width: slider.visualFocus ? 2 : 0
                    border.color: row.theme.berry
                }
                Rectangle {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width
                    height: 6
                    radius: 3
                    color: row.theme.tint
                    Rectangle {
                        width: slider.visualPosition * parent.width
                        height: parent.height
                        radius: 3
                        color: row.theme.berry
                    }
                }
            }
            handle: Rectangle {
                x: slider.visualPosition * (slider.availableWidth - width)
                y: (slider.height - height) / 2
                width: slider.pressed || slider.visualFocus ? 26 : 22
                height: width
                radius: width / 2
                color: row.theme.berry
                border.width: 4
                border.color: row.theme.card
            }
        }
        Text {
            id: valueText
            Layout.row: 0
            Layout.column: row.stacked ? 1 : 2
            Layout.preferredWidth: row.stacked ? implicitWidth : 46
            horizontalAlignment: Text.AlignRight
            text: row.valueLabel(slider.value)
            textFormat: Text.PlainText
            font.family: row.theme.fontFamily
            font.variableAxes: row.theme.fontAxes(Font.Normal)
            font.pixelSize: row.theme.typeScale.caption + 1
            color: row.theme.secondary
        }
    }
}
