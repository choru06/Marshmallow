#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Live D-Bus target and independent foreground window for the dock regression."""
from enum import Enum
import json
import os
from pathlib import Path
import subprocess
import sys


TARGET_ID = "org.example.MallowDock"
DISPLAY = "wayland-dock"
ABSENT_FROM_SERVICE = ("DISPLAY", "WAYLAND_SOCKET", "XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID",
                       "MARSHMALLOW_PRIVATE_STARTUP_BUS", "MARSHMALLOW_SESSION_CONTROL")


class Receipt(Enum):
    ACTIVATE = "Activate"
    WINDOW = "Window"
    DECOY = "Decoy"
    INVALID_ACTIVATION = "InvalidActivation"
    INVALID_WINDOW = "InvalidWindow"
    INVALID_CLIENT = "InvalidClient"


def record(receipt: Receipt):
    # Shared append-only log. Serialize only fixture-owned enum literals,
    # never values, arguments, or details from the session or libraries.
    with (Path.home() / "events").open("a") as log:
        log.write(json.dumps(receipt.value) + "\n")


def window(app_id, title, receipt):
    from PySide6.QtCore import QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLabel

    app = QApplication([])
    app.setDesktopFileName(app_id)
    app.setApplicationDisplayName(title)
    label = QLabel(title)
    label.setWindowTitle(title)
    label.show()
    exposed = QTest.qWaitForWindowExposed(label.windowHandle(), 3000)
    if app.platformName() != "wayland" or not exposed:
        record(Receipt.INVALID_WINDOW)
        return 1
    record(receipt)
    # Both windows must outlive the second click. Bound their lifetime even
    # if the disposable session fails to tear down its Wayland connection.
    QTimer.singleShot(30000, app.quit)
    return app.exec()


def service():
    from gi.repository import Gio, GLib

    target = None

    def activate(app):
        nonlocal target
        if (app.get_application_id() != TARGET_ID
                or os.environ.get("WAYLAND_DISPLAY") != DISPLAY
                or any(key in os.environ for key in ABSENT_FROM_SERVICE)):
            record(Receipt.INVALID_ACTIVATION)
            app.quit()
            return
        record(Receipt.ACTIVATE)
        if target is not None:
            return
        # Inherit the bus service's environment, not Quickshell's. Do not
        # block GIO: a second Activate must be observable while the window lives.
        target = subprocess.Popen([sys.executable, "-B", __file__, "--target"])
        app.hold()

        def watch():
            if target.poll() is None:
                return True
            app.release()
            return False

        GLib.timeout_add(100, watch)

    app = Gio.Application(application_id=TARGET_ID)
    app.connect("activate", activate)
    return app.run(["dock-activation-client", "--gapplication-service"])


def main(args):
    if args == ["--service"]:
        return service()
    if args == ["--target"]:
        return window(TARGET_ID, "Mallow Dock Target", Receipt.WINDOW)
    if args == ["--decoy"]:
        return window("org.example.MallowDecoy", "Mallow Dock Decoy", Receipt.DECOY)
    record(Receipt.INVALID_CLIENT)
    return 1


if __name__ == "__main__":
    # Native diagnostics could contain session values; keep them out of the
    # shared report even if Gio or Qt fails before producing a receipt.
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    try:
        status = main(sys.argv[1:])
    except Exception:
        record(Receipt.INVALID_CLIENT)
        status = 1
    sys.exit(status)
