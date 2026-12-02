pragma Singleton
import QtQml
QtObject {
    readonly property int low: 0
    readonly property int normal: 1
    readonly property int critical: 2
    enum Urgency { Low, Normal, Critical }
}
