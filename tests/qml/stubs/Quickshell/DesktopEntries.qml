pragma Singleton
import QtQml

// A replaceable catalog for launcher input tests; no desktop applications run.
QtObject {
    property var applications: ({values: []})
}
