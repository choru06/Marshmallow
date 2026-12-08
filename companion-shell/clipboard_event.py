# SPDX-License-Identifier: MIT
"""Minimal per-copy clipboard event worker; no palette or session dependencies."""
import json
import os
import sys

MAX_TEXT = 32768


def emit(value):
    print(json.dumps(value, ensure_ascii=True), flush=True)


def clipboard_event(emit=emit):
    # Fail closed for unknown, nil, clear and sensitive states. Not all apps
    # mark passwords as sensitive: the UI explicitly warns before recording.
    if os.environ.get("CLIPBOARD_STATE") != "data":
        return
    raw = sys.stdin.buffer.read(MAX_TEXT + 1)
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
