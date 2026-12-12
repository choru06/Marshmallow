#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# The original compatibility failure remains authoritative.
set -eu
log=$1
python=$2
if ! test -f "$log" || ! test -x "$python"; then
    echo 'Qt compatibility log or interpreter unavailable.'
    exit 0
fi
# The section header belongs to shell_components.py, not arbitrary log text.
# Do not reduce a crash to its reported case: prior tests may be necessary.
suite=$(awk '
    /^\[(accessibility|controls)\]$/ { suite=substr($0,2,length($0)-2); next }
    /^\[[a-z_]+\]$/ { suite=""; next }
    /^Received signal [0-9]+ \(SIG(SEGV|ABRT|BUS|ILL|FPE)\)(,|$)/ ||
    /^FAIL: Qt Quick Test terminated by SIG(SEGV|ABRT|BUS|ILL|FPE) \(exit -[0-9]+\)\.$/ {
        if (suite != "") { print suite; exit }
    }
' "$log")
case "$suite" in
    accessibility|controls) ;;
    *) echo 'No recognized fatal signal in a compatibility suite.'; exit 0 ;;
esac
if ! command -v gdb >/dev/null; then
    sudo apt-get install --no-install-recommends -y gdb
fi
# Preserve the complete suite and its test order, even if the reported case
# passes in isolation. A passing diagnostic never clears the original failure.
status=0
"$python" -B tests/shell_components.py --require-runtime --suite "$suite" --native-backtrace || status=$?
echo "Full-suite native diagnostic result: $status"
