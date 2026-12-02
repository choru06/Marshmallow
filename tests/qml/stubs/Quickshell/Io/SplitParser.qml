import QtQml

// Tests call read(line) for each line a process would print.
QtObject {
    property string splitMarker: "\n"
    signal read(string data)
}
