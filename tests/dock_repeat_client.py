#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Delay window creation until all test inputs have reached the real dock."""
import os
from pathlib import Path
import sys
import time

from dock_activation_client import DISPLAY, TARGET_ID, Receipt, record, window


def main():
    if (os.environ.get("WAYLAND_DISPLAY") != DISPLAY
            or "DISPLAY" in os.environ or "WAYLAND_SOCKET" in os.environ):
        record(Receipt.INVALID_CLIENT)
        return 1

    # The driver opens the gate after the last input, even in the retry
    # case. Never depend on Qt import latency or a guessed launch delay.
    fired = Path.home() / "fired"
    deadline = time.monotonic() + 12
    while not fired.is_file():
        if time.monotonic() >= deadline:
            record(Receipt.INVALID_CLIENT)
            return 1
        time.sleep(.02)
    return window(TARGET_ID, "Mallow Dock Target", Receipt.WINDOW)


if __name__ == "__main__":
    try:
        status = main()
    except Exception:
        record(Receipt.INVALID_CLIENT)
        status = 1
    sys.exit(status)
