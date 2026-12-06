pragma Singleton
import QtQml

QtObject {
    property var entries: ({})
    function source(entry, fallback, generic) { return ""; }
}
