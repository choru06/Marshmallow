// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import Quickshell.Io
import "shell" as Shell

// SystemMetrics reads /proc only while shown. The FileView stand-in serves
// in-memory text, so no host file is read.
Item {
    id: root
    width: 200
    height: 200

    Component { id: metricsComponent; Shell.SystemMetrics {} }
    SignalSpy { id: valueSpy; signalName: "valueChanged" }

    TestCase {
        name: "SystemMetrics"
        when: windowShown

        function cpu(busy, idle) { return "cpu  " + busy + " 0 0 " + idle + " 0 0 0 0 0 0\ncpu0 1 0 0 1 0 0 0 0 0 0\n"; }
        function memory(totalKb, availableKb) {
            return "MemTotal:       " + totalKb + " kB\nMemFree:          1000 kB\nMemAvailable:   " + availableKb + " kB\n";
        }
        function setFiles(cpuText, memoryText) {
            const next = {};
            if (cpuText !== undefined) next["/proc/stat"] = cpuText;
            if (memoryText !== undefined) next["/proc/meminfo"] = memoryText;
            TestFileStore.files = next;
        }
        function create(active) {
            const reader = createTemporaryObject(metricsComponent, root, {active: active});
            verify(reader !== null);
            valueSpy.target = reader;
            valueSpy.clear();
            return reader;
        }

        function init() { TestFileStore.reset(); }
        function cleanup() { valueSpy.target = null; TestFileStore.reset(); }

        function test_inactive_reader_reads_nothing() {
            setFiles(cpu(100, 900), memory(8 * 1024 * 1024, 4 * 1024 * 1024));
            const reader = create(false);
            compare(reader.value, null);
            compare(reader.previousCpu, null);
            verify(!reader.visible, "the reader paints nothing");
        }

        function test_first_sample_has_memory_but_no_cpu_figure() {
            setFiles(cpu(100, 900), memory(8 * 1024 * 1024, 6 * 1024 * 1024));
            const reader = create(true);
            compare(reader.value.cpuPercent, null, "one CPU sample cannot give a percentage");
            compare(reader.value.memPercent, 25);
            compare(reader.value.memUsedMb, 2048);
            compare(reader.value.memTotalMb, 8192);
            verify(reader.previousCpu !== null);
        }

        function test_second_sample_reports_cpu_between_samples() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            setFiles(cpu(130, 970), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, 30);
            compare(reader.value.memPercent, 50);
        }

        function test_identical_reading_does_not_notify_again() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            setFiles(cpu(150, 950), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, 50);
            valueSpy.clear();
            setFiles(cpu(200, 1000), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, 50);
            compare(valueSpy.count, 0, "an unchanged reading must not rebind every consumer");
        }

        function test_counter_going_backwards_hides_cpu_once() {
            setFiles(cpu(500, 500), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            setFiles(cpu(400, 700), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, null);
            setFiles(cpu(410, 790), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, 10, "the backwards sample becomes the new baseline");
        }

        function test_sampling_gap_keeps_ram_and_recovers_cpu() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            const firstAt = reader.previousSampleAt;
            setFiles(cpu(150, 950), memory(1024 * 1024, 256 * 1024));
            reader.sample(firstAt + 60000);
            compare(reader.value.cpuPercent, null);
            compare(reader.value.memPercent, 75);
            setFiles(cpu(160, 1040), memory(1024 * 1024, 256 * 1024));
            reader.sample(firstAt + 61000);
            compare(reader.value.cpuPercent, 10);
            reader.sample(firstAt);
            compare(reader.value.cpuPercent, null);
            compare(reader.value.memPercent, 75);
        }

        function test_pause_drops_the_stale_baseline() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            reader.active = false;
            compare(reader.previousCpu, null);
            // Busy while hidden: the paused interval must not be averaged in.
            setFiles(cpu(10100, 900), memory(1024 * 1024, 256 * 1024));
            reader.active = true;
            compare(reader.value.cpuPercent, null);
            compare(reader.value.memPercent, 75);
            verify(reader.previousCpu !== null);
        }

        function test_missing_or_garbled_files_give_null_data() {
            return [
                {tag: "missing", cpu: undefined, memory: undefined},
                {tag: "empty", cpu: "", memory: ""},
                {tag: "garbled", cpu: "cpu x y z w\n", memory: "MemTotal: lots kB\n"},
                {tag: "zeroTotal", cpu: "cpu  0 0 0 0\n", memory: memory(0, 0)},
                {tag: "availableOverTotal", cpu: "intr 1 2 3\n", memory: memory(1024, 2048)}
            ];
        }
        function test_missing_or_garbled_files_give_null(data) {
            setFiles(data.cpu, data.memory);
            const reader = create(true);
            compare(reader.value, null);
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value, null);
            compare(valueSpy.count, 0);
        }

        function test_memory_disappearing_keeps_cpu() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            setFiles(cpu(120, 980), undefined);
            reader.sample(reader.previousSampleAt + 1000);
            compare(reader.value.cpuPercent, 20);
            compare(reader.value.memPercent, null);
            compare(reader.value.memTotalMb, null);
        }

        function test_early_first_tick_then_configured_interval() {
            setFiles(cpu(100, 900), memory(1024 * 1024, 512 * 1024));
            const reader = create(true);
            let ticker = null;
            for (let index = 0; index < reader.data.length; index++)
                if (String(reader.data[index]).startsWith("QQmlTimer")) ticker = reader.data[index];
            verify(ticker !== null);
            verify(ticker.running);
            compare(ticker.interval, 1000, "the second CPU sample comes early");
            setFiles(cpu(110, 990), memory(1024 * 1024, 512 * 1024));
            reader.sample(reader.previousSampleAt + 1000);
            compare(ticker.interval, 3000);
            reader.active = false;
            verify(!ticker.running);
        }
    }
}
