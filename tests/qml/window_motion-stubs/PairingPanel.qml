import QtQuick

// Only the native pairing backend is replaced; Windows routing stays real.
Item {
    required property var theme
    property bool capability: false
    property string outputName: ""
    property bool busy: false
    property int refreshes: 0
    function refresh() { refreshes += 1; }
}
