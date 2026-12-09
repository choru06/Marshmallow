pragma Singleton
import QtQml

QtObject {
    property var entries: ({})
    property var exactEntries: ({})
    function source(entry, fallback, generic) { return ""; }
}
