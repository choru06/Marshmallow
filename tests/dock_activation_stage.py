# SPDX-License-Identifier: MIT
"""Stage the real dock, window monitor and launch transport in a disposable login."""
from pathlib import Path
import shutil

import manual_activation_drawer


def prepare(home: Path, driver: str = "dock_activation.qml") -> Path:
    # Same installer-selected shell and relative resources as the drawer test.
    # Only the Quickshell entry point changes; never fill gaps from the checkout.
    shell = manual_activation_drawer.prepare(home).parent
    # Catch missing lazy dependencies before starting the session, rather than
    # waiting for the first click or the monitor's readiness timeout.
    for relative in ("DockState.qml", "DockScene.qml", "DockWindow.qml", "DockEntries.js",
                     "AppPointerActions.qml", "mallow-kit/SemanticKeys.js",
                     "standalone/StandaloneWindowMonitor.qml", "standalone/StandaloneLogic.js",
                     "app-launch/AppLauncher.qml", "AppLabTransport.qml", "../apps/lab/cli.py"):
        if not (shell / relative).is_file():
            raise FileNotFoundError(f"Missing installed dock dependency: {relative}")

    target = shell / driver
    shutil.copy2(Path(__file__).with_name(target.name), target)
    return target
