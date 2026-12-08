# SPDX-License-Identifier: MIT
"""Minimal per-copy clipboard event worker; no palette or session dependencies."""
import json
import os
import select
import sys
import time

MAX_TEXT = 32768
TRANSFER_TIMEOUT = 2.0


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def read_transfer(fd):
    # The sender can stop before EOF, even after writing valid UTF-8. Do not
    # retain a worker or publish a prefix of that clipboard selection.
    deadline = time.clock_gettime(time.CLOCK_BOOTTIME) + TRANSFER_TIMEOUT
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    raw = bytearray()
    while len(raw) <= MAX_TEXT:
        remaining = deadline - time.clock_gettime(time.CLOCK_BOOTTIME)
        if remaining <= 0:
            return None
        # Relative poll waits may pause in suspend. Recheck the absolute
        # elapsed deadline at least every 250ms while input is stalled.
        events = poller.poll(min(250, int(remaining * 1000) + 1))
        if time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
            return None
        if not events:
            continue
        if events[0][1] & (select.POLLERR | select.POLLNVAL):
            return None
        chunk = os.read(fd, MAX_TEXT + 1 - len(raw))
        if time.clock_gettime(time.CLOCK_BOOTTIME) >= deadline:
            return None
        if not chunk:
            return raw
        raw.extend(chunk)
    return None


def clipboard_event(emit=emit):
    # Fail closed for unknown, nil, clear and sensitive states. Not all apps
    # mark passwords as sensitive: the UI explicitly warns before recording.
    if os.environ.get("CLIPBOARD_STATE") != "data":
        return
    raw = read_transfer(sys.stdin.fileno())
    if not raw or len(raw) > MAX_TEXT or b"\x00" in raw:
        return
    try:
        value = raw.decode("utf-8")
    except UnicodeDecodeError:
        return
    if value.strip():
        emit({"text": value})


if __name__ == "__main__":
    try:
        clipboard_event()
    except Exception:
        # Never echo clipboard content or exception details.
        emit({"ok": False, "error": "unavailable"})
        sys.exit(1)
