import QtQml

QtObject {
    enum Precision { Hours, Minutes, Seconds }
    property int precision: SystemClock.Hours
    property date date: new Date(2026, 0, 1, 12, 0, 0)
}
