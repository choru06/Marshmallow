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


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(description="List allowed Qt suites that ended in SIGSEGV.")
    parser.add_argument("log", type=Path)
    parser.add_argument("suites", nargs="+")
    args = parser.parse_args()
    for suite in segfault_suites(args.log.read_text(encoding="utf-8", errors="replace"), args.suites):
        print(suite)
