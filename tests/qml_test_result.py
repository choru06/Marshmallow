# SPDX-License-Identifier: MIT
"""Fail-closed Qt Quick Test result inspection, including interrupted suites."""
import re
import signal


CASE_PATTERN = re.compile(r"[A-Za-z_]\w*::test_[A-Za-z_]\w*", re.ASCII)

# The only Qt message tolerated after "QWARN  : <function>()". It is an
# ordering race inside Qt (qtbase QUnifiedTimer, qtdeclarative
# QQmlAnimationTimer; Qt 6.10.3 and 6.12.1), not a QML defect:
#   1. A top-level animation job starts and is cancelled before the queued
#      QQmlAnimationTimer::startAnimations runs, so startAnimationPending
#      stays true while animationsToStart is empty again.
#   2. The last running animation finishes. The queued
#      QQmlAnimationTimer::stopTimer sees no pending start, unregisters from
#      QUnifiedTimer and queues QUnifiedTimer::stopTimer.
#   3. Before that call, a pause-only job (a QML Timer or PauseAnimation)
#      starts and the pending startAnimations runs: restartAnimationTimer
#      calls QUnifiedTimer::pauseAnimationTimer, whose localRestart stops the
#      driver and arms the pause timer.
#   4. The queued QUnifiedTimer::stopTimer finds animationTimers empty (the
#      timer is still only in animationTimersToStart) and calls
#      stopAnimationDriver() on the stopped driver, which prints this. The
#      queued startTimers then re-arms the pause timer; the Timer still fires.
# tests/qml/tst_qt_animation_timer_race.qml reproduces it deterministically.
# Exact text only: every other QWARN, file: and qrc: line still fails.
TOLERATED_QT_WARNING = "QUnifiedTimer::stopAnimationDriver: driver is not running"
_TOLERATED_LINE = re.compile(r"QWARN  : [A-Za-z_]\w*(?:::[A-Za-z_]\w*)+\([^()\n]*\) "
                             + re.escape(TOLERATED_QT_WARNING), re.ASCII)


def tolerated_warning(line):
    """Whether a line is the known Qt-internal animation-timer warning."""
    return _TOLERATED_LINE.fullmatch(line) is not None


def valid_case(case):
    return CASE_PATTERN.fullmatch(case) is not None


def inspect_result(returncode, output, cases=()):
    """Return diagnostic failures; a targeted invocation must prove its own PASS."""
    failures = []
    lines = output.splitlines()
    if returncode:
        if returncode < 0:
            try:
                name = signal.Signals(-returncode).name
            except ValueError:
                name = f"signal {-returncode}"
            failures.append(f"Qt Quick Test terminated by {name} (exit {returncode}).")
        else:
            failures.append(f"Qt Quick Test returned exit {returncode}.")
    if any(line.startswith(("QWARN", "file:", "qrc:")) and not tolerated_warning(line) for line in lines):
        failures.append("QML warnings are regressions even when QtTest reports a pass.")
    if any(re.match(r"^FAIL!\s*:", line) for line in lines):
        failures.append("Qt Quick Test reported a failed test.")
    if not any(line.startswith("Totals:") for line in lines):
        if any(re.match(r"^(?:PASS\s*:|FAIL!\s*:|SKIP\s*:|QWARN\s*:)", line) for line in lines):
            failures.append("Qt Quick Test was interrupted before reporting suite totals.")
        else:
            failures.append("Qt Quick Test did not execute a suite.")
    for case in cases:
        pattern = re.compile(r"^PASS\s*:\s+(?:[^\s:]+::)?" + re.escape(case) + r"\(")
        if not any(pattern.match(line) for line in lines):
            failures.append(f"Requested test did not report PASS: {case}")
    return failures


def segfault_suites(output, allowed):
    """Identify suite-level native crashes from the runner's own verdicts."""
    current = None
    crashed = []
    for line in output.splitlines():
        heading = re.fullmatch(r"\[([A-Za-z0-9_]+)\]", line)
        if heading:
            current = heading.group(1)
        elif (line == "FAIL: Qt Quick Test terminated by SIGSEGV (exit -11)."
              and current in allowed and current not in crashed):
            crashed.append(current)
    return crashed


# Only these suites run in the Qt 6.10 compatibility lane. Do not infer a
# target from the last PASS, or pass arbitrary log text to the test runner.
CRASH_SUITES = {"accessibility": "ShellAccessibility", "controls": "ControlCenterActions"}
CRASH_SIGNAL = re.compile(r"^Received signal \d+ \(SIG(?:SEGV|ABRT|BUS|ILL|FPE)\)(?:,|$)", re.ASCII)
CRASH_FUNCTION = re.compile(r"\s*(\w+::test_\w+) function time: \d+ms, total time: \d+ms\s*", re.ASCII)


def crash_target(output):
    """Find a reported fatal-signal case in a known compatibility suite."""
    suite = None
    signal_seen = False
    for line in output.splitlines():
        if re.fullmatch(r"\[[a-z_]+\]", line):
            suite = line[1:-1]
            signal_seen = False
        elif signal_seen:
            match = CRASH_FUNCTION.fullmatch(line)
            if match:
                case = match.group(1)
                if valid_case(case) and case.split("::", 1)[0] == CRASH_SUITES.get(suite):
                    return suite, case
            signal_seen = False
        else:
            signal_seen = bool(CRASH_SIGNAL.match(line))
    return None


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="List allowed Qt suites that ended in SIGSEGV, or select one crashed case.")
    parser.add_argument("log", type=Path)
    parser.add_argument("suites", nargs="*")
    parser.add_argument("--target", action="store_true", help="print 'suite case' for the reported fatal-signal case")
    args = parser.parse_args()
    text = args.log.read_text(encoding="utf-8", errors="replace")
    if args.target:
        target = crash_target(text)
        if target:
            print(*target)
    else:
        if not args.suites:
            parser.error("suites are required unless --target is given")
        for suite in segfault_suites(text, args.suites):
            print(suite)
