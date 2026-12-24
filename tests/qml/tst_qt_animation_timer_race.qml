// SPDX-License-Identifier: MIT
// Plain QtQuick reproduction of the Qt-internal animation timer race that
// tests/qml_test_result.py tolerates by its exact text. Each case prints
// "QUnifiedTimer::stopAnimationDriver: driver is not running" on Qt 6.10.3
// and 6.12.1, so the tolerated message is checked end to end through
// shell_components.py. The Timer must still fire: the warning is benign.
import QtQuick
import QtTest

TestCase {
    id: root
    QtWarningPolicy { id: warningPolicy }
    name: "QtAnimationTimerRace"
    property real value: 0
    property int fired: 0
    property var onAnimationEnd: null

    Timer { id: pauseTimer; interval: 40; onTriggered: root.fired += 1 }
    Timer { id: otherTimer; interval: 500 }
    NumberAnimation { id: other; target: root; property: "value"; to: 2; duration: 1000 }
    NumberAnimation {
        id: animation
        target: root; property: "value"; from: 0; to: 1; duration: 30
        onFinished: if (root.onAnimationEnd) root.onAnimationEnd()
    }

    function init() {
        failOnWarning(warningPolicy.unexpected)
        fired = 0
        wait(150)
    }

    function cleanup() {
        onAnimationEnd = null
        for (const item of [animation, other, pauseTimer, otherTimer])
            item.stop()
        wait(150)
    }

    // When the last running animation finishes, queue a pause-only start
    // first, then start and cancel another top-level job. Its queued
    // startAnimations then runs between QQmlAnimationTimer::stopTimer and
    // the QUnifiedTimer::stopTimer that call queues.
    function finishThenStartPauseOnly(cancelled) {
        onAnimationEnd = () => {
            Qt.callLater(() => pauseTimer.start())
            cancelled.start()
            cancelled.stop()
        }
        animation.start()
        tryCompare(root, "fired", 1, 3000)
        wait(150)
        compare(fired, 1)
    }

    function test_only_exact_driver_warning_reaches_runner() {
        const message = "QUnifiedTimer::stopAnimationDriver: driver is not running"
        verify(!warningPolicy.unexpected.test(message))
        for (const warning of ["Binding loop detected", "qml: " + message, message + "!", message + "\n"])
            verify(warningPolicy.unexpected.test(warning), warning)
    }

    function test_cancelled_pending_timer() { finishThenStartPauseOnly(otherTimer) }
    function test_cancelled_pending_animation() { finishThenStartPauseOnly(other) }
}
