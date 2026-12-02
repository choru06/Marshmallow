import QtQml

QtObject {
    property string id: ""
    property string name: "Fixture"
    property string icon: "fixture-icon"
    property string startupClass: ""
    property bool runInTerminal: false
    property var command: []
    property string execString: ""
    property string workingDirectory: ""
    property int executions: 0
    function execute() { executions++; }
}
