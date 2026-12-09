// SPDX-License-Identifier: MIT
import QtQuick
import QtTest
import "shell" as Shell

Item {
    id: root
    width: 480
    height: 320
    EverydayTheme { id: theme }
    Shell.SystemWidget {
        id: widget
        width: 400
        theme: theme
        metrics: ({cpuPercent: 9, memPercent: 10})
        battery: null
    }
    TestCase {
        name: "SystemTrendLayout"
        when: windowShown
        function init() {
            widget.width = 400;
            widget.metrics = {cpuPercent: 9, memPercent: 10};
            widget.resetHistory();
            wait(0);
        }
        function test_observation_does_not_reflow_the_other_metric() {
            const cpu = findChild(widget, "systemMetric_cpu");
            const memory = findChild(widget, "systemMetric_memory");
            const spark = findChild(widget, "systemSparkline_cpu");
            verify(cpu && memory && spark);
            verify(!spark.visible);
            const width = cpu.width;
            const x = memory.x, y = memory.y;
            widget.recordSample({cpuPercent: 9, memPercent: 10}, 1000);
            widget.recordSample({cpuPercent: 100, memPercent: 10}, 4000);
            widget.metrics = {cpuPercent: 100, memPercent: 10};
            tryVerify(() => spark.visible);
            compare(cpu.width, width);
            compare(memory.x, x);
            compare(memory.y, y);
            widget.resetHistory();
            tryVerify(() => !spark.visible);
            compare(cpu.width, width);
            compare(memory.x, x);
        }
        function test_live_font_scale_remeasures_the_reserved_slot() {
            const cpu = findChild(widget, "systemMetric_cpu");
            const before = cpu.reservedLabelWidth;
            const original = theme.typeScale;
            try {
                theme.typeScale = Object.assign({}, original, {control: original.control + 8});
                tryVerify(() => cpu.reservedLabelWidth > before);
            } finally {
                theme.typeScale = original;
                tryCompare(cpu, "reservedLabelWidth", before);
            }
        }
        function test_narrow_widget_prioritizes_the_number() {
            const cpu = findChild(widget, "systemMetric_cpu");
            const spark = findChild(widget, "systemSparkline_cpu");
            const readout = findChild(widget, "systemMetricReadout_cpu");
            widget.metrics = {cpuPercent: 100, memPercent: 100};
            widget.recordSample({cpuPercent: 100, memPercent: 100}, 1000);
            widget.recordSample({cpuPercent: 90, memPercent: 90}, 4000);
            widget.width = 80;
            tryCompare(spark, "visible", false);
            verify(cpu.width <= widget.availableWidth + 0.01);
            verify(readout.width <= cpu.width + 0.01);
            compare(readout.text, "CPU 100%");
            verify(!readout.truncated);
            widget.width = 400;
            tryCompare(spark, "visible", true);
        }
    }
}
