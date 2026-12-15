# SPDX-License-Identifier: MIT
"""Stage the production drawer and its real App Lab transport in a disposable bundle."""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import touch_session


def prepare(home: Path) -> Path:
    bundle = home / "menu-test"
    payload = touch_session.standalone_shell_sources(ROOT / "companion-shell")
    # Use the installer's layout. AppLabTransport runs ../apps/lab/cli.py, and
    # Config loads theme resources relative to the Quickshell entry point.
    payload.update({name: ROOT / name for name in touch_session.BUNDLE_FILES
                    if name.startswith(("apps/", "typography/", "source/"))})
    touch_session.copy_payload(payload, bundle)
    target = bundle / "companion-shell/manual_activation.qml"
    shutil.copy2(Path(__file__).with_name("manual_activation.qml"), target)
    return target
