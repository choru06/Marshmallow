import QtQml
import Quickshell.Services.UPower

// Loaded on its own so a session without UPower still gets the rest of the shell.
QtObject {
    readonly property var device: UPower.displayDevice
    readonly property bool present: !!device && device.ready === true && device.isLaptopBattery === true
    readonly property bool plugged: UPower.onBattery === false
    readonly property bool low: present && !plugged && percent <= 20
    readonly property int percent: {
        if (!present) return 0;
        const level = device.percentage;
        return Math.round(Math.max(0, Math.min(100, level <= 1 ? level * 100 : level)));
    }
}
