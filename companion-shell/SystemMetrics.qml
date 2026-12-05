// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Io
import "SystemMetrics.js" as Metrics

// CPU and memory use read straight from /proc while something shows them.
// It works the same under Plasma and in a standalone session, and starts no
// helper process.
Item {
    id: reader
    // False while nothing shows the numbers: no file is read at all.
    property bool active: true
    property int interval: 3000
    // {cpuPercent, memPercent, memUsedMb, memTotalMb}, or null before a reading.
    property var value: null
    property var previousCpu: null
    visible: false

    function sample() {
        cpuFile.reload();
        memoryFile.reload();
        const current = Metrics.parseCpu(cpuFile.text());
        const next = Metrics.reading(previousCpu, current, memoryFile.text());
        previousCpu = current;
        if (JSON.stringify(next) !== JSON.stringify(value)) value = next;
    }
    onActiveChanged: {
        // A stale baseline would average over the whole pause.
        previousCpu = null;
        if (active) sample();
    }
    Component.onCompleted: if (active) sample()

    FileView { id: cpuFile; path: "/proc/stat"; blockLoading: true; preload: false; printErrors: false }
    FileView { id: memoryFile; path: "/proc/meminfo"; blockLoading: true; preload: false; printErrors: false }
    // The first tick comes early so the CPU figure has its second sample soon.
    Timer {
        interval: reader.previousCpu !== null && reader.value !== null && reader.value.cpuPercent !== null ? reader.interval : 1000
        repeat: true
        running: reader.active
        onTriggered: reader.sample()
    }
}
