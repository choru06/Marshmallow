# SPDX-License-Identifier: MIT
"""Fail-closed Qt Quick Test result inspection, including interrupted suites."""
import re
import signal


CASE_PATTERN = re.compile(r"[A-Za-z_]\w*::test_[A-Za-z_]\w*", re.ASCII)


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
    if any(line.startswith(("QWARN", "file:", "qrc:")) for line in lines):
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


# shell_components prints its suite header immediately before the Qt output.
_SUITE = re.compile(r"\[([a-z][a-z0-9_]*)\]", re.ASCII)
_CRASH = re.compile(r"^Received signal [0-9]+ \((?:SIGSEGV|SIGBUS|SIGABRT|SIGILL|SIGFPE)\)(?:,|$)")
_CRASH_CASE = re.compile(r"\s+(\S+) function time: [0-9]+ms, total time: [0-9]+ms\s*")


def crash_target(output):
    """Return the last identified (suite, case) from a native Qt crash.

    Never infer the current case from an earlier PASS. The case must be on
    the crash handler's next line, within a known Qt 6.10 compatibility suite.
    """
    suite = None
    pending = False
    target = None
    for line in output.splitlines():
        header = _SUITE.fullmatch(line)
        if header:
            suite = header[1]
            pending = False
            continue
        if pending:
            match = _CRASH_CASE.fullmatch(line)
            if suite in ("accessibility", "controls") and match and valid_case(match[1]):
                target = suite, match[1]
        pending = _CRASH.match(line) is not None
    return target


if __name__ == "__main__":
    from pathlib import Path
    import sys

    if len(sys.argv) != 2:
        raise SystemExit("usage: qml_test_result.py QT_LOG")
    target = crash_target(Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace"))
    if target:
        print(*target)
