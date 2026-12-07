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
    property double previousSampleAt: -1
    // Emit every actual observation, including unchanged values. The display
    // property stays deduplicated for consumers that only need the latest value.
    signal sampled(var reading, double timestamp)
    visible: false

    function sample(now) {
        if (!active) return;
        cpuFile.reload();
        memoryFile.reload();
        const current = Metrics.parseCpu(cpuFile.text());
        const at = typeof now === "number" ? now : Date.now();
        const baseline = Metrics.continuousCpuBaseline(previousCpu, previousSampleAt, at, interval);
        const next = Metrics.reading(baseline, current, memoryFile.text());
        previousCpu = current;
        previousSampleAt = at;
        if (JSON.stringify(next) !== JSON.stringify(value)) value = next;
        sampled(next, at);
    }
    onActiveChanged: {
        // A stale baseline would average over the whole pause.
        previousCpu = null;
        previousSampleAt = -1;
        if (active) sample();
        else value = null;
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
