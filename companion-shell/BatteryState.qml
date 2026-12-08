import QtQml
import Quickshell.Services.UPower

// Loaded on its own so a session without UPower still gets the rest of the shell.
QtObject {
    readonly property var device: UPower.displayDevice
    // A ready display device can outlive a removable battery. Hide unavailable
    // readings rather than displaying NaN as 0% and raising a false low alert.
    readonly property bool present: !!device && device.ready === true && device.isLaptopBattery === true
                                   && device.isPresent === true && Number.isFinite(device.percentage)
    // Optional provider telemetry uses the public Quickshell UPower contract.
    // Keep raw values until the shared policy validates state and direction.
    readonly property var deviceState: present ? device.state : undefined
    readonly property var timeToEmpty: present ? device.timeToEmpty : undefined
    readonly property var timeToFull: present ? device.timeToFull : undefined
    readonly property bool plugged: UPower.onBattery === false
    readonly property bool onBatteryPower: present && UPower.onBattery === true
    readonly property bool low: present && !plugged && percent <= 20
    readonly property int percent: {
        if (!present) return 0;
        const level = device.percentage;
        return Math.round(Math.max(0, Math.min(100, level <= 1 ? level * 100 : level)));
    }
}
